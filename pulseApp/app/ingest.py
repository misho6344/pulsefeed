"""Normalizer + დედუპლიკაცია + snapshot-ების ჩაწერა. კოლექტორები მხოლოდ RawItem-ებს აწვდიან."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .config import Config
from .db import DB, to_signed64, to_unsigned64
from .dedupe import SimhashIndex, simhash
from .genres import GENRES
from .metrics import Metrics
from .models import RawItem, guess_lang, safe_url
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
        if not url or not it.external_id or it.published_at <= 0:
            res.skipped += 1
            return
        itype = it.type if it.type in VALID_TYPES else "post"
        published = min(int(it.published_at), now)
        is_civilge = it.venue == "Civil.ge RSS" or it.external_id.startswith("civilge:")
        title = _clip(it.title, 500)
        body = _clip(it.body, 12000 if is_civilge else 2000)
        author = _clip(it.author, 100)
        genre = it.genre if it.genre in GENRES else None
        lang = it.lang or guess_lang(f"{title or ''} {body or ''}")

        preserve_metrics = False
        row = conn.execute(
            "SELECT id, platform, external_id FROM items WHERE platform=? AND external_id=?", (it.platform, it.external_id)
        ).fetchone()
        # X post and Civil.ge article become one feed item when their canonical article URL matches.
        if row is None and it.canonical_url:
            row = conn.execute(
                "SELECT id, platform, external_id FROM items WHERE canonical_url=? ORDER BY CASE platform WHEN 'civilge' THEN 0 ELSE 1 END LIMIT 1",
                (safe_url(it.canonical_url),),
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
                    "lang=COALESCE(?,lang), venue=COALESCE(?,venue) WHERE id=?",
                    (safe_url(it.canonical_url), safe_url(it.thumb_url), safe_url(it.embed_url),
                     safe_url(it.hls_url), int(it.is_nsfw), genre, lang, _clip(it.venue, 100), item_id),
                )
            if is_civilge:
                has_metrics = conn.execute(
                    "SELECT 1 FROM snapshots WHERE item_id=? AND "
                    "(views IS NOT NULL OR likes IS NOT NULL OR comments IS NOT NULL OR shares IS NOT NULL) LIMIT 1",
                    (item_id,),
                ).fetchone()
                preserve_metrics = bool(has_metrics)
            res.updated += 1
        else:
            h = simhash(f"{title or ''} {body or ''}")
            dup_of = self.index.find(h) if h is not None else None
            cur = conn.execute(
                "INSERT INTO items (platform, external_id, url, canonical_url, author, author_url, venue, type, title, body, lang, genre,"
                " thumb_url, embed_url, hls_url, published_at, first_seen_at, content_hash, dup_of, is_nsfw)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    it.platform, it.external_id, url, safe_url(it.canonical_url), author, safe_url(it.author_url), _clip(it.venue, 100),
                    itype, title, body, lang, genre or "other", safe_url(it.thumb_url), safe_url(it.embed_url), safe_url(it.hls_url), published, now,
                    to_signed64(h) if h is not None else None, dup_of, int(it.is_nsfw),
                ),
            )
            item_id = cur.lastrowid
            if dup_of is not None:
                res.duplicates += 1
            elif h is not None:
                self.index.add(item_id, h, now)
            res.new += 1

        if not preserve_metrics:
            self._snapshot(conn, item_id, it, now, res)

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
