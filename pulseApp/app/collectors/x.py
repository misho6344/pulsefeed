"""X (Twitter): პროფილის ტაიმლაინი syndication-ის საჯარო გვერდიდან (__NEXT_DATA__), გასაღების გარეშე.

ბრიფიდან: Nitter, Basic Display API და უფასო X API არ გამოიყენება (მკვდარია ან გასაღებს საჭიროებს)."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time

from ..http import RATE, FetchError, fetch_with_policy
from ..models import RawItem, guess_lang, safe_url
from .base import BaseCollector
from .social import clean_caption, extract_balanced, make_raw, parse_x_date, passes_filters, title_from

log = logging.getLogger("pulsefeed.x")

BASE = "https://syndication.twitter.com/srv/timeline-profile/screen-name"
RATE_KEY = "x"
MIN_INTERVAL_S = 3.0
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)


def parse_timeline_html(html: str, username: str, blocked: tuple[str, ...] = (),
                        max_age_days: int = 30, now: int | None = None) -> list[RawItem]:
    # VERIFY: props.pageProps.timeline.entries — სტრუქტურა შეიძლება შეიცვალოს.
    m = NEXT_DATA.search(html)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return []
    entries = (((data or {}).get("props") or {}).get("pageProps") or {}).get("timeline", {}).get("entries") or []
    out: list[RawItem] = []
    now = int(time.time()) if now is None else int(now)
    cutoff = now - max(1, max_age_days) * 86400
    future_limit = now + 5 * 60
    for e in entries:
        tweet = ((e or {}).get("content") or {}).get("tweet") or {}
        tid = tweet.get("id_str")
        if not tid:
            continue
        caption = clean_caption(tweet.get("full_text") or tweet.get("text") or "")
        user = tweet.get("user") or {}
        screen = user.get("screen_name") or username
        media = (tweet.get("mediaDetails") or [None])[0] or {}
        thumb = safe_url(media.get("media_url_https"))
        published = parse_x_date(tweet.get("created_at"))
        # Reject stale, undated, and implausibly future-dated posts.
        if published is None or published < cutoff or published > future_limit:
            continue
        if not passes_filters(title_from(caption), caption, thumb, blocked):
            continue
        out.append(make_raw(
            platform="x",
            external_id=tid,
            url=f"https://x.com/{screen}/status/{tid}",
            type="video" if media.get("type") == "video" else "photo",
            published_at=published,
            title=title_from(caption),
            body=caption or None,
            author=user.get("name") or screen,
            author_url=f"https://x.com/{screen}",
            thumb_url=thumb,
            lang=guess_lang(caption),
            views=None,                       # syndication არ აბრუნებს ნახვებს
            likes=tweet.get("favorite_count"),
        ))
    return out


class XCollector(BaseCollector):
    platform = "x"
    tick_s = 5.0

    def __init__(self, svc) -> None:
        super().__init__(svc)
        RATE.configure(RATE_KEY, MIN_INTERVAL_S)

    def available(self) -> bool:
        if not self.svc.cfg.x_accounts:
            self.status.note = "X_ACCOUNTS არ არის დაყენებული"
            return False
        return True

    async def cycle(self) -> int:
        db = self.svc.db
        cfg = self.svc.cfg
        due = await asyncio.to_thread(
            db.query,
            "SELECT id, external_id FROM sources WHERE platform='x' AND active=1 "
            "AND last_polled + poll_interval_s <= ? ORDER BY last_polled ASC",
            (int(time.time()),),
        )
        total = 0
        for src in due:
            try:
                resp = await fetch_with_policy(
                    self.svc.client, f"{BASE}/{src['external_id']}",
                    headers={"Accept": "text/html"}, rate_key=RATE_KEY, retries=1, timeout=8.0,
                    on_attempt=self.count_request,
                )
                items = parse_timeline_html(resp.text, src["external_id"], cfg.social_blocked_words,
                                             max_age_days=cfg.x_max_age_days)
                self.mark(True)
                if items:
                    res = await asyncio.to_thread(self.svc.ingestor.ingest, items)
                    self.status.items_total += res.new
                    total += len(items)
            except FetchError as exc:
                self.mark(False, str(exc))
                if exc.status in (403, 429):
                    self.status.note = f"X შეზღუდა მოთხოვნა (HTTP {exc.status}) — შემდეგ ციკლზე ხელახლა ვცდით"
            finally:
                await asyncio.to_thread(self._touch, src["id"])
        return total

    def _touch(self, source_id: int) -> None:
        self.svc.db.execute("UPDATE sources SET last_polled=? WHERE id=?", (int(time.time()), source_id))
