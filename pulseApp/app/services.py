"""Services: ყველა საერთო ობიექტი ერთ ადგილას + ფონური ციკლები (ranker, მოვლა, კოლექტორები)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path

import httpx

from .collectors.base import PlatformStatus
from .collectors.youtube import Quota
from .config import Config, ROOT
from .db import DB
from .dedupe import SimhashIndex
from .hub import Hub
from .ingest import DEDUPE_LOOKBACK_S, Ingestor
from .metrics import Metrics
from .perf import heartbeat, loop_lag_monitor, timed_call
from .ranker import Ranker

log = logging.getLogger("pulsefeed")


def db_size_report(path: str, warn_mb: int) -> dict:
    """Database file size including its WAL. Report only: nothing is deleted here."""
    total = 0
    for candidate in (path, f"{path}-wal"):
        try:
            total += os.path.getsize(candidate)
        except OSError:
            continue
    mb = round(total / (1024 * 1024), 1)
    return {"db_mb": mb, "db_warn_mb": warn_mb, "db_over_limit": warn_mb > 0 and mb >= warn_mb}


class Services:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        log.info("Startup stage: opening database")
        self.db = DB(cfg.db_path)
        log.info("Startup stage: database opened; preparing services")
        self.metrics = Metrics()
        self.index = SimhashIndex()
        self.ingestor = Ingestor(self.db, cfg, self.index, self.metrics)
        self.ranker = Ranker(self.db, cfg, self.metrics)
        self.hub = Hub()
        self.quota = Quota(self.db, cfg.yt_daily_budget)
        self.status: dict[str, PlatformStatus] = {}
        self.client: httpx.AsyncClient | None = None
        self.tasks: list[asyncio.Task] = []
        self.collectors = []
        log.info("Startup stage: seeding source registry")
        self.seed_sources()
        log.info("Startup stage: loading deduplication index")
        self.ingestor.load_index()
        log.info("Startup stage: Services constructor completed")

    # ------------------------------------------------------------------
    def seed_sources(self) -> None:
        cfg = self.cfg
        wanted: set[tuple[str, str]] = set()
        # Turso remote writes must share one transaction; per-row autocommits
        # make startup needlessly slow on a network-backed database.
        with self.db.tx():
            for ext in cfg.reddit_sources:
                wanted.add(("reddit", ext))
                self.db.execute(
                    "INSERT INTO sources (platform, external_id, kind, poll_interval_s, interval_s) VALUES ('reddit', ?, 'subreddit', ?, ?) "
                    "ON CONFLICT(platform, external_id) DO UPDATE SET poll_interval_s=excluded.poll_interval_s, "
                    "interval_s=excluded.interval_s, active=1",
                    (ext, cfg.reddit_poll_s, cfg.reddit_poll_s),
                )
            for region in cfg.yt_regions:
                wanted.add(("youtube", region))
                self.db.execute(
                    "INSERT INTO sources (platform, external_id, kind, poll_interval_s, interval_s) VALUES ('youtube', ?, 'region', ?, ?) "
                    "ON CONFLICT(platform, external_id) DO UPDATE SET poll_interval_s=excluded.poll_interval_s, "
                    "interval_s=excluded.interval_s, active=1",
                    (region, cfg.yt_discover_s, cfg.yt_discover_s),
                )
            for platform, accounts in (('instagram', cfg.instagram_accounts), ('x', cfg.x_accounts)):
                poll = cfg.instagram_poll_s if platform == 'instagram' else cfg.x_poll_s
                for user in accounts:
                    wanted.add((platform, user))
                    self.db.execute(
                        "INSERT INTO sources (platform, external_id, kind, poll_interval_s, interval_s) VALUES (?, ?, 'account', ?, ?) "
                        "ON CONFLICT(platform, external_id) DO UPDATE SET poll_interval_s=excluded.poll_interval_s, "
                        "interval_s=excluded.interval_s, active=1",
                        (platform, user, poll, poll),
                    )
            for row in self.db.query("SELECT id, platform, external_id FROM sources WHERE active=1 AND platform!='rss'"):
                if (row["platform"], row["external_id"]) not in wanted:
                    self.db.execute("UPDATE sources SET active=0, enabled=0 WHERE id=?", (row["id"],))

    def load_source_registry(self) -> None:
        registry_path = ROOT / "config" / "sources.json"
        registry = json.loads(registry_path.read_text(encoding="utf-8")) if registry_path.is_file() else []
        enabled_slugs = set()
        # Batch all RSS registry upserts/deactivations into one remote transaction.
        with self.db.tx():
            for source in registry:
                slug = source["slug"]
                interval = max(60, int(source.get("interval_s", 900)))
                enabled = int(bool(source.get("enabled", True)))
                if enabled:
                    enabled_slugs.add(slug)
                self.db.execute(
                    "INSERT INTO sources (platform, external_id, kind, poll_interval_s, interval_s, slug, name, feed_url, lang, "
                    "reliability, rights, enabled, active) VALUES ('rss', ?, 'feed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(platform, external_id) DO UPDATE SET poll_interval_s=excluded.poll_interval_s, "
                    "interval_s=excluded.interval_s, slug=excluded.slug, name=excluded.name, feed_url=excluded.feed_url, lang=excluded.lang, "
                    "reliability=excluded.reliability, rights=excluded.rights, enabled=excluded.enabled, active=excluded.active",
                    (slug, interval, interval, slug, source["name"], source["feed_url"], source["lang"],
                     float(source.get("reliability", 0.7)), source.get("rights", "excerpt"), enabled, enabled),
                )
            for row in self.db.query("SELECT id, external_id FROM sources WHERE platform='rss' AND active=1"):
                if row["external_id"] not in enabled_slugs:
                    self.db.execute("UPDATE sources SET active=0, enabled=0 WHERE id=?", (row["id"],))

    # ------------------------------------------------------------------
    async def rank_and_publish(self) -> None:
        boards = await asyncio.to_thread(self.ranker.run_multilingual_once)
        self.hub.publish(boards.hot, boards.day, boards.provisional, boards.latest)

    async def ranker_loop(self) -> None:
        while True:
            try:
                await self.rank_and_publish()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("ranker ციკლი ჩავარდა")
            await asyncio.sleep(self.cfg.rank_interval_s)

    def maintenance_sync(self, now: int | None = None) -> dict:
        now = now or int(time.time())
        cfg = self.cfg
        cut_snap = now - cfg.snapshot_retention_days * 86400
        cut_item = now - 7 * 86400
        cut_x = now - cfg.x_max_age_days * 86400
        cut_rss = now - 7 * 86400
        cut_history = now - 30 * 86400
        expired = (
            "(source_id IS NOT NULL AND published_at < ?) OR "
            "(source_id IS NULL AND ((platform IN ('x','civilge') AND first_seen_at < ?) OR "
            "(platform NOT IN ('x','civilge') AND first_seen_at < ?)))"
        )
        params = (cut_rss, cut_x, cut_item)
        expired_live = (
            "(i.source_id IS NOT NULL AND i.published_at < ?) OR "
            "(i.source_id IS NULL AND ((i.platform IN ('x','civilge') AND i.first_seen_at < ?) OR "
            "(i.platform NOT IN ('x','civilge') AND i.first_seen_at < ?)))"
        )
        # Keep cluster snapshots and source links current before pruning their short-lived items.
        cluster_ids = [r["cluster_id"] for r in self.db.query(
            f"SELECT DISTINCT cluster_id FROM items WHERE cluster_id IS NOT NULL AND {expired}", params
        )]
        for cluster_id in cluster_ids:
            live = self.db.query(
                f"SELECT i.id,i.title,i.body,i.canonical_url,i.url,i.lang_detected,i.lang,i.genre,i.thumb_url,"
                f"i.published_at,i.source_id,i.platform,i.venue,i.author,s.name AS source_name,s.lang AS source_lang,"
                f"s.rights AS source_rights FROM items i LEFT JOIN sources s ON s.id=i.source_id "
                f"WHERE i.cluster_id=? AND NOT ({expired_live}) ORDER BY i.published_at DESC,i.id DESC",
                (cluster_id, *params),
            )
            if live:
                sources = []
                seen = set()
                for item in live:
                    key = f"source:{item['source_id']}" if item["source_id"] is not None else f"{item['platform']}:{item['venue'] or item['author'] or item['id']}"
                    if key in seen:
                        continue
                    seen.add(key)
                    sources.append({
                        "name": item["source_name"] or item["venue"] or item["platform"],
                        "lang": item["lang_detected"] or item["source_lang"] or item["lang"],
                        "url": item["url"], "rights": item["source_rights"] or "full_ok",
                    })
                best = live[0]
                self.db.execute(
                    "UPDATE clusters SET primary_item_id=?,source_count=?,sources_json=?,"
                    "title=COALESCE(?,title),summary=COALESCE(?,summary),"
                    "canonical_url=COALESCE(?,canonical_url),lang=COALESCE(?,lang),"
                    "genre=COALESCE(?,genre),image_url=COALESCE(?,image_url) WHERE id=?",
                    (best["id"], len(sources), json.dumps(sources, ensure_ascii=False), best["title"], best["body"],
                     best["canonical_url"] or best["url"], best["lang_detected"] or best["source_lang"] or best["lang"],
                     best["genre"], best["thumb_url"], cluster_id),
                )
            else:
                self.db.execute("UPDATE clusters SET primary_item_id=NULL WHERE id=?", (cluster_id,))
        with self.db.tx() as c:
            s = c.execute("DELETE FROM snapshots WHERE taken_at < ?", (cut_snap,)).rowcount
            c.execute(f"DELETE FROM snapshots WHERE item_id IN (SELECT id FROM items WHERE {expired})", params)
            c.execute(f"DELETE FROM scores WHERE item_id IN (SELECT id FROM items WHERE {expired})", params)
            c.execute(f"UPDATE items SET dup_of=NULL WHERE dup_of IN (SELECT id FROM items WHERE {expired})", params)
            i = c.execute(f"DELETE FROM items WHERE {expired}", params).rowcount
            f = c.execute("DELETE FROM fetch_log WHERE started_at < ?", (cut_history,)).rowcount
            k = c.execute(
                "DELETE FROM clusters WHERE updated_at < ? AND NOT EXISTS "
                "(SELECT 1 FROM items WHERE items.cluster_id=clusters.id)", (cut_history,)
            ).rowcount
        pruned = self.index.prune(now - DEDUPE_LOOKBACK_S)
        self.hub.cleanup()
        self.db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        return {"snapshots_deleted": s, "items_deleted": i, "fetch_logs_deleted": f,
                "clusters_deleted": k, "index_pruned": pruned}

    @timed_call("garbage_collect", warn_wall=2.0)
    def garbage_collect_sync(self, now: int | None = None) -> dict:
        """Prune orphaned auxiliary rows and old quota ledgers after normal retention cleanup."""
        now = now or int(time.time())
        info = self.maintenance_sync(now)
        quota_cutoff = time.strftime("%Y-%m-%d", time.gmtime(now - 30 * 86400))
        with self.db.tx() as c:
            orphan_snapshots = c.execute(
                "DELETE FROM snapshots WHERE NOT EXISTS (SELECT 1 FROM items WHERE items.id=snapshots.item_id)"
            ).rowcount
            orphan_scores = c.execute(
                "DELETE FROM scores WHERE NOT EXISTS (SELECT 1 FROM items WHERE items.id=scores.item_id)"
            ).rowcount
            orphan_embedding_queue = c.execute(
                "DELETE FROM embedding_queue WHERE NOT EXISTS (SELECT 1 FROM items WHERE items.id=embedding_queue.item_id)"
            ).rowcount
            orphan_embeddings = c.execute(
                "DELETE FROM item_embeddings WHERE NOT EXISTS (SELECT 1 FROM items WHERE items.id=item_embeddings.item_id)"
            ).rowcount
            old_quota_rows = c.execute(
                "DELETE FROM quota_usage WHERE usage_date < ?", (quota_cutoff,)
            ).rowcount
        self.db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        size = db_size_report(self.cfg.db_path, self.cfg.db_warn_mb)
        if size["db_over_limit"]:
            log.warning("database is %.1f MB (warn at %d MB); consider lowering retention_days", size["db_mb"], size["db_warn_mb"])
        info.update(size)
        info.update({
            "orphan_snapshots_deleted": orphan_snapshots,
            "orphan_scores_deleted": orphan_scores,
            "orphan_embedding_queue_deleted": orphan_embedding_queue,
            "orphan_embeddings_deleted": orphan_embeddings,
            "old_quota_rows_deleted": old_quota_rows,
        })
        return info

    async def maintenance_loop(self) -> None:
        while True:
            await asyncio.sleep(3600)
            try:
                info = await asyncio.to_thread(self.garbage_collect_sync)
                log.info("Garbage Collector: %s", info)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Garbage Collector failed")

    async def backup_loop(self) -> None:
        """Persist SQLite snapshots outside Render's ephemeral filesystem."""
        while True:
            await asyncio.sleep(self.db.backup_interval_s)
            try:
                size = await asyncio.to_thread(self.db.backup_remote)
                if size:
                    log.info("R2 SQLite backup completed (%s bytes)", size)
            except asyncio.CancelledError:
                raise
            except Exception:
                # Keep the application available; retry on the next interval.
                log.exception("R2 SQLite backup failed; the previous remote snapshot is unchanged")

    # ------------------------------------------------------------------
    async def start(self, with_collectors: bool = True) -> None:
        from .collectors.rss import RSSCollector
        from .collectors.demo import DemoCollector
        from .collectors.instagram import InstagramCollector
        from .collectors.reddit import RedditCollector
        from .collectors.x import XCollector
        from .collectors.youtube import YouTubeCollector

        log.info("Startup stage: creating HTTP client")
        self.client = httpx.AsyncClient(follow_redirects=True, headers={"Accept-Encoding": "gzip"})
        log.info("Startup stage: loading RSS source registry")
        await asyncio.to_thread(self.load_source_registry)
        if self.db.backup_enabled:
            try:
                size = await asyncio.to_thread(self.db.backup_remote)
                log.info("Initial R2 SQLite backup completed (%s bytes)", size)
            except Exception:
                log.exception("Initial R2 SQLite backup failed; periodic retries remain enabled")
        # Do not block HTTP readiness on a full multilingual ranking pass.
        # The ranker loop runs its first pass immediately in the background.
        log.info("Startup stage: scheduling initial ranking in background")
        self.tasks = [
            asyncio.create_task(self.ranker_loop(), name="ranker"),
            asyncio.create_task(self.maintenance_loop(), name="maintenance"),
            asyncio.create_task(loop_lag_monitor(), name="loop-lag-monitor"),
            asyncio.create_task(heartbeat(), name="perf-heartbeat"),
        ]
        if self.db.backup_enabled:
            self.tasks.append(asyncio.create_task(self.backup_loop(), name="sqlite-r2-backup"))
        if with_collectors:
            if self.cfg.demo:
                collectors = [DemoCollector(self)]
            else:
                collectors = [YouTubeCollector(self), RedditCollector(self)]
                rss_rows = await asyncio.to_thread(self.db.query, "SELECT * FROM sources WHERE platform='rss' AND active=1 AND enabled=1 ORDER BY slug")
                for source in rss_rows:
                    collectors.append(RSSCollector(self, source))
                if self.cfg.instagram_accounts:
                    collectors.append(InstagramCollector(self))
                if self.cfg.x_accounts:
                    collectors.append(XCollector(self))
            self.collectors = collectors
            for col in collectors:
                self.tasks.append(asyncio.create_task(col.run_forever(), name=f"collector-{col.platform}"))

    async def refresh_once(self) -> dict:
        """Run only RSS cycles on the external schedule; social collectors keep their existing cadence."""
        if self.client is None:
            self.client = httpx.AsyncClient(follow_redirects=True, headers={"Accept-Encoding": "gzip"})
        rss_collectors = [col for col in self.collectors if col.platform.startswith("rss:")]
        async def run(col):
            lock = getattr(col, "_cycle_lock", None)
            if lock is None:
                return await col.cycle()
            async with lock:
                return await col.cycle()
        results = await asyncio.gather(*(run(col) for col in rss_collectors), return_exceptions=True)
        await self.rank_and_publish()
        return {
            "collectors": len(results),
            "succeeded": sum(1 for value in results if not isinstance(value, Exception)),
            "failed": sum(1 for value in results if isinstance(value, Exception)),
        }

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks = []
        if self.db.backup_enabled:
            try:
                size = await asyncio.to_thread(self.db.backup_remote)
                log.info("Final R2 SQLite backup completed (%s bytes)", size)
            except Exception:
                log.exception("Final R2 SQLite backup failed")
        if self.client is not None:
            await self.client.aclose()
            self.client = None
        self.db.close()
