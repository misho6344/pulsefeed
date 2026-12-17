"""YouTube Data API v3.
ბიუჯეტი: videos.list = 1 ერთეული 50 ვიდეოზე (chart=mostPopular ან id=...). search.list (100 ერთეული) არ გამოიყენება.
ყოველდღიური ლიმიტი ბრუნდება წყნარი ოკეანის დროით შუაღამისას — quota მენეჯერი ამას ითვალისწინებს."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from ..http import RATE, FetchError, fetch_with_policy
from ..genres import genre_for_youtube
from ..models import RawItem
from .base import BaseCollector

log = logging.getLogger("pulsefeed.youtube")

API = "https://www.googleapis.com/youtube/v3/videos"
RATE_KEY = "youtube"


def _pt_date(now: float | None = None) -> str:
    """მიმდინარე თარიღი America/Los_Angeles-ში; tzdata-ს გარეშე — UTC-8."""
    ts = now if now is not None else time.time()
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(ts, ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")
    except Exception:
        return datetime.fromtimestamp(ts, timezone(timedelta(hours=-8))).strftime("%Y-%m-%d")


class Quota:
    """დღიური ერთეულების მეთვალყურე; მდგომარეობა ბაზაშია, რესტარტი მას არ ანულებს."""

    def __init__(self, db, budget: int):
        self.db = db
        self.budget = budget

    def _load(self, today: str) -> int:
        if self.db.get_meta("yt_quota_date") != today:
            self.db.set_meta("yt_quota_date", today)
            self.db.set_meta("yt_quota_used", "0")
            return 0
        return int(self.db.get_meta("yt_quota_used", "0") or 0)

    def used(self, now: float | None = None) -> int:
        return self._load(_pt_date(now))

    def spend(self, units: int, now: float | None = None) -> bool:
        used = self._load(_pt_date(now))
        if used + units > self.budget:
            return False
        self.db.set_meta("yt_quota_used", str(used + units))
        return True

    def exhaust(self, now: float | None = None) -> None:
        self._load(_pt_date(now))
        self.db.set_meta("yt_quota_used", str(self.budget))


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _parse_ts(s: str | None) -> int:
    if not s:
        return 0
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def parse_videos(payload: dict) -> list[RawItem]:
    out: list[RawItem] = []
    for it in payload.get("items") or []:
        vid = it.get("id")
        if not isinstance(vid, str) or not vid:
            continue
        sn = it.get("snippet") or {}
        st = it.get("statistics") or {}
        published = _parse_ts(sn.get("publishedAt"))
        if not published:
            continue
        thumbs = sn.get("thumbnails") or {}
        thumb = (thumbs.get("medium") or thumbs.get("high") or thumbs.get("default") or {}).get("url")
        channel_id = sn.get("channelId")
        out.append(RawItem(
            platform="youtube",
            external_id=vid,
            url=f"https://www.youtube.com/watch?v={vid}",
            type="video",
            published_at=published,
            title=sn.get("title"),
            body=sn.get("description"),
            author=sn.get("channelTitle"),
            author_url=f"https://www.youtube.com/channel/{channel_id}" if channel_id else None,
            lang=(sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "").split("-")[0] or None,
            genre=genre_for_youtube(sn.get("categoryId")),
            thumb_url=thumb,
            embed_url=f"https://www.youtube-nocookie.com/embed/{vid}",
            views=_int(st.get("viewCount")),
            likes=_int(st.get("likeCount")),        # შეიძლება დამალული იყოს → None
            comments=_int(st.get("commentCount")),
        ))
    return out


class YouTubeCollector(BaseCollector):
    platform = "youtube"
    tick_s = 10.0

    def __init__(self, svc) -> None:
        super().__init__(svc)
        self.quota: Quota = svc.quota
        self._next_discover = 0.0
        self._next_refresh = time.time() + 45      # პირველი discovery ჯერ ივსება
        self._next_category = time.time() + 20
        self._unsupported: dict[tuple[str, str], float] = {}   # (კატეგორია, რეგიონი) → სანამ არ ვცდით ხელახლა
        RATE.configure(RATE_KEY, 0.25)

    def available(self) -> bool:
        if not self.svc.cfg.yt_api_key:
            self.status.note = "YT_API_KEY არ არის მითითებული (.env)"
            return False
        return True

    # ------------------------------------------------------------------
    async def _call(self, params: dict, soft_key: tuple[str, str] | None = None) -> list[RawItem] | None:
        """1 ერთეული. None = ბიუჯეტი ამოწურულია ან მოთხოვნა ჩავარდა.
        soft_key: კატეგორიის მოთხოვნაზე 400/404 ნიშნავს „ამ რეგიონში ეს ჩარტი არ არსებობს", არა შეცდომას."""
        if not self.quota.spend(1):
            self.status.note = "დღიური ბიუჯეტი ამოწურულია"
            return None
        self.status.note = ""
        try:
            resp = await fetch_with_policy(
                self.svc.client, API,
                params={**params, "part": "snippet,statistics", "key": self.svc.cfg.yt_api_key},
                rate_key=RATE_KEY, on_attempt=self.count_request,
            )
            return parse_videos(resp.json())
        except FetchError as exc:
            if soft_key and exc.status in (400, 404):
                self._unsupported[soft_key] = time.time() + 86400
                log.info("youtube: ჩარტი %s/%s ხელმიუწვდომელია, 24 სთ-ით ვტოვებთ", *soft_key)
                return None
            if exc.status == 403:
                # quotaExceeded ან გასაღები შეზღუდულია
                self.quota.exhaust()
                self.status.note = "403 — კვოტა ამოწურულია ან გასაღები უარყოფილია"
            elif exc.status == 400:
                self.status.note = "400 — გასაღები არასწორია?"
            self.mark(False, str(exc))
            return None
        except ValueError as exc:   # JSON
            self.mark(False, f"bad json: {exc}")
            return None

    async def _ingest(self, items: list[RawItem]) -> None:
        if not items:
            return
        res = await asyncio.to_thread(self.svc.ingestor.ingest, items)
        self.status.items_total += res.new

    def _discovery_allowed(self) -> bool:
        """ბიუჯეტის 80%-ის მერე ახალ ვიდეოებს აღარ ვეძებთ — დარჩენილი განახლებას (refresh) ეყოფა."""
        return self.quota.used() < 0.8 * self.quota.budget

    async def cycle(self) -> int:
        now = time.time()
        total = 0
        if now >= self._next_discover and not self._discovery_allowed():
            self._next_discover = now + self.svc.cfg.yt_discover_s
        if now >= self._next_category and not self._discovery_allowed():
            self._next_category = now + self.svc.cfg.yt_category_s
        if now >= self._next_discover:
            self._next_discover = now + self.svc.cfg.yt_discover_s
            for region in self.svc.cfg.yt_regions:
                items = await self._call({"chart": "mostPopular", "regionCode": region, "maxResults": 50})
                if items is None:
                    continue
                self.mark(True)
                total += len(items)
                await self._ingest(items)
        if now >= self._next_category:
            cfg = self.svc.cfg
            self._next_category = now + cfg.yt_category_s
            for region in cfg.yt_category_regions:
                for cat in cfg.yt_categories:
                    key = (cat, region)
                    if self._unsupported.get(key, 0) > now:
                        continue
                    items = await self._call(
                        {"chart": "mostPopular", "regionCode": region, "videoCategoryId": cat, "maxResults": 50},
                        soft_key=key)
                    if items is None:
                        continue
                    self.mark(True)
                    total += len(items)
                    await self._ingest(items)
        if now >= self._next_refresh:
            self._next_refresh = now + self.svc.cfg.yt_refresh_s
            ids = await asyncio.to_thread(self._tracked_ids)
            for i in range(0, len(ids), 50):
                items = await self._call({"id": ",".join(ids[i:i + 50])})
                if items is None:
                    continue
                self.mark(True)
                total += len(items)
                await self._ingest(items)
        if not self.status.note and not self._discovery_allowed():
            self.status.note = "კვოტის 80% დაიხარჯა — ახალი ვიდეოების ძებნა დროებით გამორთულია"
        self.status.extra = {"quota_used": self.quota.used(), "quota_budget": self.quota.budget,
                             "next_update_at": int(min(self._next_discover, self._next_refresh, self._next_category))}
        return total

    def _tracked_ids(self) -> list[str]:
        """ბოლო 26 სთ-ში აღმოჩენილი და 7 დღეზე ახალი ვიდეოები, ყველაზე ახლები პირველი."""
        cfg = self.svc.cfg
        now = int(time.time())
        rows = self.svc.db.query(
            "SELECT external_id FROM items WHERE platform='youtube' AND dup_of IS NULL "
            "AND first_seen_at >= ? AND published_at >= ? ORDER BY first_seen_at DESC LIMIT ?",
            (now - cfg.hot_ttl_h * 3600, now - cfg.max_age_h * 3600, cfg.yt_refresh_max),
        )
        return [r["external_id"] for r in rows]
