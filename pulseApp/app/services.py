"""Services: ყველა საერთო ობიექტი ერთ ადგილას + ფონური ციკლები (ranker, მოვლა, კოლექტორები)."""
from __future__ import annotations

import asyncio
import logging
import time

import httpx

from .collectors.base import PlatformStatus
from .collectors.youtube import Quota
from .config import Config
from .db import DB
from .dedupe import SimhashIndex
from .hub import Hub
from .ingest import DEDUPE_LOOKBACK_S, Ingestor
from .metrics import Metrics
from .ranker import Ranker

log = logging.getLogger("pulsefeed")


class Services:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.db = DB(cfg.db_path)
        self.metrics = Metrics()
        self.index = SimhashIndex()
        self.ingestor = Ingestor(self.db, cfg, self.index, self.metrics)
        self.ranker = Ranker(self.db, cfg, self.metrics)
        self.hub = Hub()
        self.quota = Quota(self.db, cfg.yt_daily_budget)
        self.status: dict[str, PlatformStatus] = {}
        self.client: httpx.AsyncClient | None = None
        self.tasks: list[asyncio.Task] = []
        self.seed_sources()
        self.ingestor.load_index()

    # ------------------------------------------------------------------
    def seed_sources(self) -> None:
        cfg = self.cfg
        wanted: set[tuple[str, str]] = set()
        for ext in cfg.reddit_sources:
            wanted.add(("reddit", ext))
            self.db.execute(
                "INSERT INTO sources (platform, external_id, kind, poll_interval_s) VALUES ('reddit', ?, 'subreddit', ?) "
                "ON CONFLICT(platform, external_id) DO UPDATE SET poll_interval_s=excluded.poll_interval_s, active=1",
                (ext, cfg.reddit_poll_s),
            )
        for region in cfg.yt_regions:
            wanted.add(("youtube", region))
            self.db.execute(
                "INSERT INTO sources (platform, external_id, kind, poll_interval_s) VALUES ('youtube', ?, 'region', ?) "
                "ON CONFLICT(platform, external_id) DO UPDATE SET poll_interval_s=excluded.poll_interval_s, active=1",
                (region, cfg.yt_discover_s),
            )
        for platform, accounts in (('instagram', cfg.instagram_accounts), ('x', cfg.x_accounts)):
            poll = cfg.instagram_poll_s if platform == 'instagram' else cfg.x_poll_s
            for user in accounts:
                wanted.add((platform, user))
                self.db.execute(
                    "INSERT INTO sources (platform, external_id, kind, poll_interval_s) VALUES (?, ?, 'account', ?) "
                    "ON CONFLICT(platform, external_id) DO UPDATE SET poll_interval_s=excluded.poll_interval_s, active=1",
                    (platform, user, poll),
                )
        for r in self.db.query("SELECT id, platform, external_id FROM sources WHERE active=1"):
            if (r["platform"], r["external_id"]) not in wanted:
                self.db.execute("UPDATE sources SET active=0 WHERE id=?", (r["id"],))

    # ------------------------------------------------------------------
    async def rank_and_publish(self) -> None:
        boards = await asyncio.to_thread(self.ranker.run_once)
        self.hub.publish(boards.hot, boards.day, boards.provisional)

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
        cut_item = now - cfg.retention_days * 86400
        cut_x = now - cfg.x_max_age_days * 86400
        expired = "(platform IN ('x','civilge') AND first_seen_at < ?) OR (platform NOT IN ('x','civilge') AND first_seen_at < ?)"
        with self.db.tx() as c:
            s = c.execute("DELETE FROM snapshots WHERE taken_at < ?", (cut_snap,)).rowcount
            c.execute(f"DELETE FROM snapshots WHERE item_id IN (SELECT id FROM items WHERE {expired})", (cut_x, cut_item))
            c.execute(f"DELETE FROM scores WHERE item_id IN (SELECT id FROM items WHERE {expired})", (cut_x, cut_item))
            c.execute(f"UPDATE items SET dup_of=NULL WHERE dup_of IN (SELECT id FROM items WHERE {expired})", (cut_x, cut_item))
            i = c.execute(f"DELETE FROM items WHERE {expired}", (cut_x, cut_item)).rowcount
            # body 30 დღის შემდეგ აღარ გვჭირდება (დედუპი უკვე გაკეთებულია)
        pruned = self.index.prune(now - DEDUPE_LOOKBACK_S)
        self.hub.cleanup()
        self.db.execute("PRAGMA wal_checkpoint(PASSIVE)")
        return {"snapshots_deleted": s, "items_deleted": i, "index_pruned": pruned}

    async def maintenance_loop(self) -> None:
        while True:
            await asyncio.sleep(3600)
            try:
                info = await asyncio.to_thread(self.maintenance_sync)
                log.info("მოვლა: %s", info)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("მოვლა ჩავარდა")

    # ------------------------------------------------------------------
    async def start(self, with_collectors: bool = True) -> None:
        from .collectors.civilge import CivilGeCollector
        from .collectors.demo import DemoCollector
        from .collectors.instagram import InstagramCollector
        from .collectors.reddit import RedditCollector
        from .collectors.x import XCollector
        from .collectors.youtube import YouTubeCollector

        self.client = httpx.AsyncClient(follow_redirects=True, headers={"Accept-Encoding": "gzip"})
        await self.rank_and_publish()      # რესტარტის შემდეგ დაფა მაშინვე ივსება ბაზიდან
        self.tasks = [
            asyncio.create_task(self.ranker_loop(), name="ranker"),
            asyncio.create_task(self.maintenance_loop(), name="maintenance"),
        ]
        if with_collectors:
            if self.cfg.demo:
                collectors = [DemoCollector(self)]
            else:
                collectors = [YouTubeCollector(self), RedditCollector(self), CivilGeCollector(self)]
                if self.cfg.instagram_accounts:
                    collectors.append(InstagramCollector(self))
                if self.cfg.x_accounts:
                    collectors.append(XCollector(self))
            for col in collectors:
                self.tasks.append(asyncio.create_task(col.run_forever(), name=f"collector-{col.platform}"))

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks = []
        if self.client is not None:
            await self.client.aclose()
            self.client = None
        self.db.close()
