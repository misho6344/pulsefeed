"""Reddit საჯარო JSON: https://www.reddit.com/r/{sub}/{hot|rising|top}.json
ავტორიზაცია არ სჭირდება, მაგრამ უნიკალური User-Agent სავალდებულოა. ETag-ით 304 ნულოვანი ხარჯია."""
from __future__ import annotations

import asyncio
import html
import logging
import time

from ..http import RATE, FetchError, fetch_with_policy
from ..genres import genre_for_subreddit
from ..models import RawItem, guess_lang
from .base import BaseCollector

log = logging.getLogger("pulsefeed.reddit")

BASE = "https://www.reddit.com"
RATE_KEY = "reddit"
MIN_INTERVAL_S = 3.0       # ~20 მოთხ./წუთი: Reddit ანონიმურს სწრაფად ბლოკავს, ამიტომ ფრთხილად
HARD_BLOCK_PAUSE_S = 6 * 3600
OAUTH_BASE = "https://oauth.reddit.com"


def _thumb(d: dict) -> str | None:
    prev = (d.get("preview") or {}).get("images") or []
    if prev:
        img = prev[0]
        res = img.get("resolutions") or []
        pick = next((r for r in res if r.get("width", 0) >= 320), None) or (res[-1] if res else img.get("source"))
        if pick and pick.get("url"):
            return html.unescape(pick["url"])
    t = d.get("thumbnail")
    if isinstance(t, str) and t.startswith("http"):
        return t
    return None


def _type(d: dict) -> str:
    hint = d.get("post_hint") or ""
    if d.get("is_video") or "video" in hint:
        return "video"
    if hint == "image" or (d.get("domain") or "") == "i.redd.it":
        return "photo"
    if d.get("is_self"):
        return "text"
    return "post"


def parse_listing(payload: dict) -> list[RawItem]:
    out: list[RawItem] = []
    children = ((payload.get("data") or {}).get("children")) or []
    for ch in children:
        d = ch.get("data") if isinstance(ch, dict) else None
        if not d or d.get("stickied"):
            continue
        pid, permalink = d.get("id"), d.get("permalink")
        created = d.get("created_utc")
        if not pid or not permalink or not created:
            continue
        author = d.get("author")
        has_author = bool(author) and author not in ("[deleted]", "AutoModerator")
        out.append(RawItem(
            platform="reddit",
            external_id=str(pid),
            url=BASE + permalink,
            type=_type(d),
            published_at=int(created),
            title=html.unescape(d.get("title") or ""),
            body=html.unescape(d.get("selftext") or "") or None,
            author=f"u/{author}" if has_author else None,
            author_url=f"{BASE}/user/{author}" if has_author else None,
            lang=guess_lang(" ".join(part for part in (d.get("title"), d.get("selftext")) if isinstance(part, str))),
            genre=genre_for_subreddit(d.get("subreddit")),
            venue=d.get("subreddit_name_prefixed") or (f"r/{d['subreddit']}" if d.get("subreddit") else None),
            thumb_url=_thumb(d),
            is_nsfw=bool(d.get("over_18")),
            likes=d.get("score") if d.get("score") is not None else d.get("ups"),
            comments=d.get("num_comments"),
        ))
    return out


class RedditCollector(BaseCollector):
    platform = "reddit"
    tick_s = 5.0

    def __init__(self, svc) -> None:
        super().__init__(svc)
        RATE.configure(RATE_KEY, MIN_INTERVAL_S)
        self._token: str | None = None
        self._token_exp = 0.0

    async def _auth_token(self) -> str | None:
        """არასავალდებულო OAuth (client_credentials): მაღალი ლიმიტი და 403-ის გარეშე. მოითხოვს REDDIT_CLIENT_ID/SECRET-ს."""
        cfg = self.svc.cfg
        if not (cfg.reddit_client_id and cfg.reddit_client_secret):
            return None
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        try:
            resp = await self.svc.client.post(
                f"{BASE}/api/v1/access_token", data={"grant_type": "client_credentials"},
                auth=(cfg.reddit_client_id, cfg.reddit_client_secret),
                headers={"User-Agent": cfg.reddit_user_agent}, timeout=15.0,
            )
            data = resp.json()
            self._token = data.get("access_token")
            self._token_exp = time.time() + float(data.get("expires_in", 3600))
            if not self._token:
                self.status.note = f"OAuth უარყოფილია (http {resp.status_code})"
            return self._token
        except Exception as exc:   # ქსელი/JSON
            self.status.note = f"OAuth შეცდომა: {type(exc).__name__}"
            return None

    async def cycle(self) -> int:
        db = self.svc.db
        now = int(time.time())
        due = await asyncio.to_thread(
            db.query,
            "SELECT id, external_id, etag FROM sources WHERE platform='reddit' AND active=1 "
            "AND last_polled + poll_interval_s <= ? ORDER BY last_polled ASC",
            (now,),
        )
        total = 0
        headers_base = {"User-Agent": self.svc.cfg.reddit_user_agent, "Accept": "application/json"}
        token = await self._auth_token()
        base = BASE
        if token:
            headers_base["Authorization"] = f"bearer {token}"
            base = OAUTH_BASE
        for src in due:
            headers = dict(headers_base)
            if src["etag"]:
                headers["If-None-Match"] = src["etag"]
            try:
                resp = await fetch_with_policy(
                    self.svc.client, f"{base}/r/{src['external_id']}.json",
                    params={"limit": 50, "raw_json": 1}, headers=headers,
                    rate_key=RATE_KEY, on_attempt=self.count_request, retries=1,
                )
                if resp.status_code == 304:
                    self.mark(True)
                    await asyncio.to_thread(self._touch, src["id"], src["etag"])
                    continue
                items = parse_listing(resp.json())
                self.mark(True)
                if not items:
                    log.info("reddit %s: ცარიელი პასუხი", src["external_id"])    # ცარიელი ≠ შეცდომა
                else:
                    res = await asyncio.to_thread(self.svc.ingestor.ingest, items)
                    self.status.items_total += res.new
                    total += len(items)
                await asyncio.to_thread(self._touch, src["id"], resp.headers.get("etag"))
            except FetchError as exc:
                self.mark(False, str(exc))
                await asyncio.to_thread(self._touch, src["id"], src["etag"])
                if exc.status in (403, 429):
                    # დაბლოკვა/ლიმიტი: დანარჩენ წყაროებს აღარ ვაწვებით, ციკლი წყდება და მეორდება პაუზის მერე
                    if exc.status == 403 and not token:
                        # მკაცრი ბლოკი (IP/ქსელი) — ხშირი ცდა არ ეხმარება და პირიქით ამძიმებს
                        self.status.paused_until = int(time.time()) + HARD_BLOCK_PAUSE_S
                        self.status.note = "Reddit ბლოკავს ამ ქსელს (403). შემდეგი ცდა 6 სთ-ში. გამოსავალი: REDDIT_CLIENT_ID (README) ან სხვა ქსელი"
                    else:
                        self.status.note = ("Reddit უარყოფს OAuth მოთხოვნას (403)" if exc.status == 403
                                            else "Reddit ლიმიტი (429) — ვისვენებთ")
                    break
            except ValueError as exc:
                self.mark(False, f"bad json: {exc}")
                await asyncio.to_thread(self._touch, src["id"], src["etag"])
        nxt = await asyncio.to_thread(
            db.one, "SELECT MIN(last_polled + poll_interval_s) AS t FROM sources WHERE platform='reddit' AND active=1")
        self.status.extra = {"next_update_at": int(nxt["t"]) if nxt and nxt["t"] else 0}
        return total

    def _touch(self, source_id: int, etag: str | None) -> None:
        self.svc.db.execute(
            "UPDATE sources SET last_polled=?, etag=? WHERE id=?", (int(time.time()), etag, source_id)
        )
