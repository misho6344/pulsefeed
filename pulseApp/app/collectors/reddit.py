"""Reddit-ის საჯარო პოსტები Arctic Shift-ის უფასო არქივის API-დან (ანგარიში/გასაღები არ სჭირდება)."""
from __future__ import annotations

import asyncio
import html
import logging
import time
from urllib.parse import urlsplit

from ..http import RATE, FetchError, fetch_with_policy
from ..genres import genre_for_subreddit
from ..models import RawItem, guess_lang
from .base import BaseCollector

log = logging.getLogger("pulsefeed.reddit")

BASE = "https://arctic-shift.photon-reddit.com"
RATE_KEY = "reddit"
MIN_INTERVAL_S = 1.0
LOOKBACK_S = 3 * 86400
FIELDS = "id,title,selftext,score,created_utc,author,num_comments,subreddit,over_18,post_hint,url"


def _post_url(d: dict) -> str | None:
    subreddit, pid = d.get("subreddit"), d.get("id")
    if not pid:
        return None
    if subreddit:
        return f"https://www.reddit.com/r/{subreddit}/comments/{pid}/"
    return f"https://www.reddit.com/comments/{pid}/"


def _type(d: dict) -> str:
    hint = (d.get("post_hint") or "").lower()
    target = d.get("url") or ""
    host = urlsplit(target).netloc.lower() if isinstance(target, str) else ""
    if hint in ("hosted:video", "rich:video", "video") or host == "v.redd.it":
        return "video"
    if hint == "image" or host == "i.redd.it":
        return "photo"
    if d.get("selftext"):
        return "text"
    return "post"


def _reddit_dash_url(target: object) -> str | None:
    """Reddit-ის საკუთარ ვიდეოჰოსტზე აბრუნებს DASH manifest-ს; სხვა დომენს არ ენდობა."""
    if not isinstance(target, str):
        return None
    parts = urlsplit(target)
    video_id = parts.path.strip("/").split("/", 1)[0]
    if parts.scheme != "https" or parts.netloc.lower() != "v.redd.it":
        return None
    if not video_id or not all(ch.isalnum() or ch in "_-" for ch in video_id):
        return None
    return f"https://v.redd.it/{video_id}/DASHPlaylist.mpd"


def parse_archive_posts(payload: dict) -> list[RawItem]:
    """Arctic Shift /api/posts/search პასუხის data მასივს RawItem-ებად გარდაქმნის."""
    rows = payload.get("data") or []
    # Listing ფორმასაც ვიღებთ, რათა ძველი fixture-ები/პასუხები თავსებადი იყოს.
    if isinstance(rows, dict):
        rows = rows.get("children") or []
        rows = [x.get("data") for x in rows if isinstance(x, dict)]
    if not isinstance(rows, list):
        return []

    out: list[RawItem] = []
    for d in rows:
        if not isinstance(d, dict):
            continue
        pid, created = d.get("id"), d.get("created_utc")
        permalink = _post_url(d)
        if not pid or not created or not permalink:
            continue
        try:
            published = int(float(created))
        except (TypeError, ValueError, OverflowError):
            continue
        author = d.get("author")
        has_author = bool(author) and author not in ("[deleted]", "AutoModerator")
        title = html.unescape(str(d.get("title") or ""))
        body = html.unescape(str(d.get("selftext") or "")) or None
        subreddit = d.get("subreddit")
        out.append(RawItem(
            platform="reddit",
            external_id=str(pid),
            url=permalink,
            type=_type(d),
            published_at=published,
            title=title,
            body=body,
            author=f"u/{author}" if has_author else None,
            author_url=f"https://www.reddit.com/user/{author}" if has_author else None,
            lang=guess_lang(" ".join(part for part in (title, body) if part)),
            genre=genre_for_subreddit(subreddit),
            venue=f"r/{subreddit}" if subreddit else None,
            thumb_url=(d.get("url") if _type(d) == "photo" and isinstance(d.get("url"), str) and d.get("url").startswith("https://") else None),
            embed_url=(
                _reddit_dash_url(d.get("url"))
                or (f"https://www.redditmedia.com/r/{subreddit}/comments/{pid}/?embed=true&autoplay=false"
                    if _type(d) == "video" and subreddit else None)
            ),
            is_nsfw=bool(d.get("over_18")),
            likes=d.get("score"),
            comments=d.get("num_comments"),
        ))
    return out


class RedditCollector(BaseCollector):
    platform = "reddit"
    tick_s = 5.0

    def __init__(self, svc) -> None:
        super().__init__(svc)
        RATE.configure(RATE_KEY, MIN_INTERVAL_S)

    async def cycle(self) -> int:
        db = self.svc.db
        now = int(time.time())
        due = await asyncio.to_thread(
            db.query,
            "SELECT id, external_id FROM sources WHERE platform='reddit' AND active=1 "
            "AND last_polled + poll_interval_s <= ? ORDER BY last_polled ASC",
            (now,),
        )
        total = 0
        for src in due:
            # Source ფორმატი რჩება subreddit/sort; Arctic Shift-ში sort არის created_utc,
            # ამიტომ hot/rising-ის ნაცვლად ვიღებთ უახლეს საჯაროდ არქივირებულ პოსტებს.
            subreddit = src["external_id"].split("/", 1)[0].strip()
            params = {
                "limit": 25,
                "sort": "desc",
                "after": now - LOOKBACK_S,
                "fields": FIELDS,
            }
            if subreddit.lower() not in ("all", "popular"):
                params["subreddit"] = subreddit
            try:
                request_headers = {"User-Agent": self.svc.cfg.reddit_user_agent, "Accept": "application/json"}
                try:
                    resp = await fetch_with_policy(
                        self.svc.client, f"{BASE}/api/posts/search",
                        params=params, headers=request_headers,
                        rate_key=RATE_KEY, on_attempt=self.count_request, retries=1,
                        timeout=25.0,
                    )
                except FetchError as exc:
                    # Arctic Shift sometimes returns 422 when its search query times out.
                    # Retry once with a smaller result set and narrower date window.
                    if exc.status != 422:
                        raise
                    fallback_params = {**params, "limit": 10, "after": now - 86400}
                    log.warning("Arctic Shift query timed out for r/%s; retrying with limit=10 and 24h window", subreddit)
                    resp = await fetch_with_policy(
                        self.svc.client, f"{BASE}/api/posts/search",
                        params=fallback_params, headers=request_headers,
                        rate_key=RATE_KEY, on_attempt=self.count_request, retries=1,
                        timeout=25.0,
                    )
                payload = resp.json()
                if not isinstance(payload, dict) or payload.get("error"):
                    raise ValueError(f"Arctic Shift API error: {payload.get('error') if isinstance(payload, dict) else 'invalid response'}")
                items = parse_archive_posts(payload)
                self.mark(True)
                if items:
                    res = await asyncio.to_thread(self.svc.ingestor.ingest, items)
                    self.status.items_total += res.new
                    total += len(items)
                await asyncio.to_thread(self._touch, src["id"])
            except FetchError as exc:
                self.mark(False, str(exc))
                await asyncio.to_thread(self._touch, src["id"])
                if exc.status == 429:
                    self.status.note = "Arctic Shift API ლიმიტი (429) — შემდეგ ციკლზე ხელახლა ვცდით"
                    break
                if exc.status in (403, 404):
                    self.status.note = f"Arctic Shift API მიუწვდომელია (HTTP {exc.status})"
                    break
            except (ValueError, TypeError) as exc:
                self.mark(False, f"bad Arctic Shift response: {exc}")
                await asyncio.to_thread(self._touch, src["id"])
        nxt = await asyncio.to_thread(
            db.one, "SELECT MIN(last_polled + poll_interval_s) AS t FROM sources WHERE platform='reddit' AND active=1")
        self.status.extra = {"next_update_at": int(nxt["t"]) if nxt and nxt["t"] else 0}
        return total

    def _touch(self, source_id: int) -> None:
        self.svc.db.execute(
            "UPDATE sources SET last_polled=? WHERE id=?", (int(time.time()), source_id)
        )
