"""Normalizer + დედუპლიკაცია + snapshot-ების ჩაწერა. კოლექტორები მხოლოდ RawItem-ებს აწვდიან."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

from .perf import timed_call
from .config import Config
from .db import DB, to_signed64, to_unsigned64
from .dedupe import SimhashIndex, simhash
from .genres import GENRES
from .metrics import Metrics
from .models import RawItem, canonicalize_url, guess_content_lang, guess_lang, safe_url
from .ranking import engagement

log = logging.getLogger("pulsefeed.ingest")

SNAPSHOT_MIN_GAP_S = 300        # უცვლელი სტატისტიკისთვისაც ვწერთ კადრს ამ ინტერვალით
DEDUPE_LOOKBACK_S = 72 * 3600   # დუბლიკატად ითვლება მხოლოდ ბოლო 72 საათის ელემენტი
VALID_TYPES = {"video", "photo", "post", "text"}


@dataclass
class IngestResult:
    new: int = 0
    updated: int = 0
    duplicates: int = 0
    skipped: int = 0
    snapshots: int = 0


def _clip(s: str | None, n: int) -> str | None:
    if s is None:
        return None
    s = str(s).replace("\x00", "").strip()
    return s[:n] if s else None


def _count(v) -> int | None:
    if v is None:
        return None
    try:
        return max(int(v), 0)
    except (TypeError, ValueError):
        return None


class Ingestor:
    def __init__(self, db: DB, cfg: Config, index: SimhashIndex, metrics: Metrics):
        self.db = db
        self.cfg = cfg
        self.index = index
        self.metrics = metrics

    def load_index(self, now: int | None = None) -> int:
        now = now or int(time.time())
        rows = self.db.query(
            "SELECT id, content_hash, first_seen_at FROM items "
            "WHERE dup_of IS NULL AND content_hash IS NOT NULL AND first_seen_at >= ?",
            (now - DEDUPE_LOOKBACK_S,),
        )
        for r in rows:
            self.index.add(r["id"], to_unsigned64(r["content_hash"]), r["first_seen_at"])
        return len(rows)

    @timed_call("ingest", warn_wall=1.0)
    def ingest(self, items: list[RawItem], now: int | None = None) -> IngestResult:
        now = now or int(time.time())
        res = IngestResult()
        with self.db.tx() as conn:
            for it in items:
                try:
                    self._ingest_one(conn, it, now, res)
                except Exception:
                    res.skipped += 1
                    log.exception("ელემენტი გამოტოვებულია: %s/%s", it.platform, it.external_id)
        self.metrics.inc("items_ingested_total", res.new, platform=items[0].platform if items else "none")
        if res.duplicates:
            self.metrics.inc("dedupe_hits_total", res.duplicates)
        return res

    # ------------------------------------------------------------------
    def _ingest_one(self, conn, it: RawItem, now: int, res: IngestResult) -> None:
        url = safe_url(it.url)
        canonical = canonicalize_url(it.canonical_url or url)
        if not url or not canonical or not it.external_id or it.published_at <= 0:
            res.skipped += 1
            return
        itype = it.type if it.type in VALID_TYPES else "post"
        published = min(int(it.published_at), now)
        is_civilge = it.venue == "Civil.ge RSS" or it.external_id.startswith("civilge:")
        source = conn.execute("SELECT lang, rights FROM sources WHERE id=?", (it.source_id,)).fetchone() if it.source_id else None
        rights = source["rights"] if source else ("excerpt" if is_civilge else "full_ok")
        title = _clip(it.title, 500)
        body_limit = 600 if rights == "excerpt" else 280 if rights == "summary_only" else 12000 if it.source_id else 2000
        body = _clip(it.body, body_limit)
        author = _clip(it.author, 100)
        genre = it.genre if it.genre in GENRES else None
        source_lang = it.source_lang or (source["lang"] if source else None)
        if it.platform == "youtube":
            title_lang = guess_lang(title)
            audio_lang = (it.lang or "").split("-", 1)[0].lower()
            if title_lang == "ka":
                lang_detected = "ka"
            elif audio_lang in {"ka", "ru", "en"}:
                lang_detected = audio_lang
            elif title_lang in {"ka", "ru", "en"}:
                lang_detected = title_lang
            else:
                lang_detected = guess_lang(body)
        else:
            lang_detected = guess_content_lang(title, body)
        if it.source_id and lang_detected not in {"ka", "ru", "en"}:
            lang_detected = None
        lang = lang_detected or source_lang or it.lang

        preserve_metrics = False
        row = conn.execute(
            "SELECT id, platform, external_id, source_id, cluster_id FROM items WHERE platform=? AND external_id=?",
            (it.platform, it.external_id),
        ).fetchone()
        canonical_match = None
        cluster_match = None
        if row is None:
            canonical_match = conn.execute(
                "SELECT id, platform, external_id, source_id, cluster_id FROM items "
                "WHERE canonical_url=? OR (canonical_url IS NULL AND url=?) ORDER BY id LIMIT 1",
                (canonical, canonical),
            ).fetchone()
            same_canonical_source = False
            if canonical_match:
                same_canonical_source = (
                    canonical_match["source_id"] == it.source_id
                    if it.source_id is not None
                    else canonical_match["source_id"] is None and canonical_match["platform"] == it.platform
                )
            # Same-source URL matches update an item; cross-source matches become one story cluster.
            if canonical_match and not same_canonical_source:
                row = None
            else:
                row = canonical_match
            if canonical_match is None:
                cluster_match = conn.execute(
                    "SELECT id FROM clusters WHERE canonical_url=? AND updated_at>=? ORDER BY updated_at DESC LIMIT 1",
                    (canonical, now - 30 * 86400),
                ).fetchone()
        if row:
            item_id = row["id"]
            if is_civilge:
                # Civil.ge enriches the X item but never creates a second platform entry.
                # If an X status already owns the row, preserve its tweet ID and URL.
                keep_x_identity = row["platform"] == "x" and not row["external_id"].startswith("civilge:")
                conn.execute(
                    "UPDATE items SET platform='x', "
                    "external_id=CASE WHEN ? THEN external_id ELSE ? END, "
                    "url=CASE WHEN ? THEN url ELSE ? END, author=?, author_url=?, "
                    "title=COALESCE(?,title), body=COALESCE(?,body), canonical_url=COALESCE(?,canonical_url), "
                    "type=CASE WHEN type='video' THEN type ELSE ? END, "
                    "thumb_url=COALESCE(?,thumb_url), embed_url=COALESCE(?,embed_url), "
                    "hls_url=COALESCE(?,hls_url), is_nsfw=?, genre=COALESCE(?,genre), "
                    "lang=COALESCE(?,lang), venue=COALESCE(?,venue) WHERE id=?",
                    (int(keep_x_identity), it.external_id, int(keep_x_identity), url,
                     author, safe_url(it.author_url), title, body, safe_url(it.canonical_url),
                     itype, safe_url(it.thumb_url), safe_url(it.embed_url), safe_url(it.hls_url), int(it.is_nsfw),
                     genre, lang, _clip(it.venue, 100), item_id),
                )
            else:
                conn.execute(
                    "UPDATE items SET canonical_url=COALESCE(?,canonical_url), "
                    "thumb_url=COALESCE(?,thumb_url), embed_url=COALESCE(?,embed_url), "
                    "hls_url=COALESCE(?,hls_url), is_nsfw=?, genre=COALESCE(?,genre), "
                    "lang=COALESCE(?,lang), lang_detected=COALESCE(?,lang_detected), "
                    "source_id=COALESCE(source_id,?), fetched_at=?, venue=COALESCE(?,venue) WHERE id=?",
                    (canonical, safe_url(it.thumb_url), safe_url(it.embed_url),
                     safe_url(it.hls_url), int(it.is_nsfw), genre, lang, lang_detected,
                     it.source_id, now, _clip(it.venue, 100), item_id),
                )
            if row["cluster_id"] is not None:
                self._refresh_cluster(conn, int(row["cluster_id"]), now)
            if it.source_id:
                conn.execute(
                    "INSERT OR IGNORE INTO embedding_queue(item_id,status,created_at,updated_at) "
                    "VALUES(?,'pending',?,?)", (item_id, now, now)
                )
            if is_civilge:
                has_metrics = conn.execute(
                    "SELECT 1 FROM snapshots WHERE item_id=? AND "
                    "(views IS NOT NULL OR likes IS NOT NULL OR comments IS NOT NULL OR shares IS NOT NULL) LIMIT 1",
                    (item_id,),
                ).fetchone()
                preserve_metrics = bool(has_metrics)
            res.updated += 1
            # Refresh the item's last-seen snapshot. Without this, items that are only
            # updated (never new) stop appearing on the board after the hot window.
            if not (is_civilge and preserve_metrics):
                self._snapshot(conn, item_id, it, now, res)
        else:
            h = simhash(f"{title or ''} {body or ''}")
            match_id = self.index.find(h) if h is not None else None
            dup_of = None
            cluster_id = None
            cluster_required = bool(it.source_id)
            if canonical_match and not same_canonical_source:
                cluster_id = self._ensure_cluster(conn, canonical_match["id"], now)
                cluster_required = True
            elif cluster_match:
                cluster_id = int(cluster_match["id"])
                cluster_required = True
            elif match_id is not None:
                matched = conn.execute(
                    "SELECT id, source_id, platform, lang_detected, lang, cluster_id FROM items WHERE id=?", (match_id,)
                ).fetchone()
                same_source = bool(
                    matched and (
                        matched["source_id"] == it.source_id
                        if it.source_id is not None
                        else matched["source_id"] is None and matched["platform"] == it.platform
                    )
                )
                same_language = bool(matched and (matched["lang_detected"] or matched["lang"]) == lang)
                if same_source:
                    dup_of = match_id
                    cluster_id = matched["cluster_id"]
                elif matched and same_language:
                    cluster_id = self._ensure_cluster(conn, match_id, now)
                    cluster_required = True
            if cluster_required and cluster_id is None and dup_of is None:
                cur_cluster = conn.execute(
                    "INSERT INTO clusters(created_at,updated_at,title,summary,canonical_url,lang,genre,image_url,last_seen_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (now, now, title, body, canonical, lang, genre or "other", safe_url(it.thumb_url), published),
                )
                cluster_id = cur_cluster.lastrowid
            cur = conn.execute(
                "INSERT INTO items (source_id, lang_detected, fetched_at, cluster_id, platform, external_id, url, canonical_url, "
                "author, author_url, venue, type, title, body, lang, genre, thumb_url, embed_url, hls_url, "
                "published_at, first_seen_at, content_hash, simhash, dup_of, is_nsfw) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    it.source_id, lang_detected, now, cluster_id, it.platform, it.external_id, url, canonical,
                    author, safe_url(it.author_url), _clip(it.venue, 100), itype, title, body, lang, genre or "other",
                    safe_url(it.thumb_url), safe_url(it.embed_url), safe_url(it.hls_url), published, now,
                    to_signed64(h) if h is not None else None, to_signed64(h) if h is not None else None,
                    dup_of, int(it.is_nsfw),
                ),
            )
            item_id = cur.lastrowid
            if dup_of is not None:
                res.duplicates += 1
            elif h is not None:
                self.index.add(item_id, h, now)
            if cluster_id is not None:
                self._refresh_cluster(conn, int(cluster_id), now)
            if it.source_id:
                conn.execute(
                    "INSERT OR IGNORE INTO embedding_queue(item_id,status,created_at,updated_at) "
                    "VALUES(?,'pending',?,?)", (item_id, now, now)
                )
            res.new += 1

        if not preserve_metrics:
            self._snapshot(conn, item_id, it, now, res)

    @staticmethod
    def _ensure_cluster(conn, item_id: int, now: int) -> int:
        row = conn.execute("SELECT cluster_id FROM items WHERE id=?", (item_id,)).fetchone()
        if row and row["cluster_id"] is not None:
            return int(row["cluster_id"])
        item = conn.execute(
            "SELECT title,body,canonical_url,url,lang_detected,lang,genre,thumb_url,published_at "
            "FROM items WHERE id=?", (item_id,)
        ).fetchone()
        cur = conn.execute(
            "INSERT INTO clusters(created_at,updated_at,title,summary,canonical_url,lang,genre,image_url,last_seen_at,primary_item_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (now, now, item["title"], item["body"], item["canonical_url"] or item["url"],
             item["lang_detected"] or item["lang"], item["genre"], item["thumb_url"],
             item["published_at"], item_id),
        )
        cluster_id = int(cur.lastrowid)
        conn.execute("UPDATE items SET cluster_id=? WHERE id=?", (cluster_id, item_id))
        Ingestor._refresh_cluster(conn, cluster_id, now)
        return cluster_id

    @staticmethod
    def _refresh_cluster(conn, cluster_id: int, now: int) -> None:
        members = conn.execute(
            "SELECT i.id,i.title,i.body,i.canonical_url,i.url,i.lang_detected,i.lang,i.genre,i.thumb_url,"
            "i.published_at,i.source_id,i.platform,i.venue,i.author,s.name AS source_name,s.lang AS source_lang,"
            "s.rights AS source_rights FROM items i LEFT JOIN sources s ON s.id=i.source_id "
            "WHERE i.cluster_id=? ORDER BY i.published_at DESC,i.id DESC",
            (cluster_id,),
        ).fetchall()
        if not members:
            return
        best = members[0]
        sources = []
        seen = set()
        for item in members:
            key = f"source:{item['source_id']}" if item["source_id"] is not None else f"{item['platform']}:{item['venue'] or item['author'] or item['id']}"
            if key in seen:
                continue
            seen.add(key)
            sources.append({
                "name": item["source_name"] or item["venue"] or item["platform"],
                "lang": item["lang_detected"] or item["source_lang"] or item["lang"],
                "url": item["url"],
                "rights": item["source_rights"] or "full_ok",
            })
        conn.execute(
            "UPDATE clusters SET title=COALESCE(?,title), summary=COALESCE(?,summary), "
            "canonical_url=COALESCE(?,canonical_url), lang=COALESCE(?,lang), genre=COALESCE(?,genre), "
            "image_url=COALESCE(?,image_url), last_seen_at=?, primary_item_id=?, source_count=?, "
            "sources_json=?, updated_at=? WHERE id=?",
            (best["title"], best["body"], best["canonical_url"] or best["url"],
             best["lang_detected"] or best["source_lang"] or best["lang"], best["genre"], best["thumb_url"],
             max(item["published_at"] for item in members), best["id"], len(sources),
             json.dumps(sources, ensure_ascii=False), now, cluster_id),
        )

    def _snapshot(self, conn, item_id: int, it: RawItem, now: int, res: IngestResult) -> None:
        views, likes, comments, shares = _count(it.views), _count(it.likes), _count(it.comments), _count(it.shares)
        last = conn.execute(
            "SELECT taken_at, views, likes, comments, shares FROM snapshots WHERE item_id=? "
            "ORDER BY taken_at DESC LIMIT 1",
            (item_id,),
        ).fetchone()
        if last is not None:
            same = (last["views"], last["likes"], last["comments"], last["shares"]) == (views, likes, comments, shares)
            if same and now - last["taken_at"] < SNAPSHOT_MIN_GAP_S:
                return
        e = engagement(views, likes, comments, shares)
        cur = conn.execute(
            "INSERT OR IGNORE INTO snapshots (item_id, taken_at, views, likes, comments, shares, e) VALUES (?,?,?,?,?,?,?)",
            (item_id, now, views, likes, comments, shares, e),
        )
        res.snapshots += cur.rowcount
