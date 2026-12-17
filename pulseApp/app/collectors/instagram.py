"""Instagram: საჯარო პროფილის პოსტები ავტორიზაციის, cookie-სა და გასაღების გარეშე.

ჯერ JSON endpoint (ხშირად 429-ს აბრუნებს), მერე პროფილის HTML-ის ფოლბექი.
ყველა გარე ზარი fetch_with_policy-ით მიდის (ტაიმაუტი, retry, backoff, Retry-After)."""
from __future__ import annotations

import asyncio
import logging
import time
from urllib.parse import quote

import httpx

from ..http import RATE, FetchError, fetch_with_policy
from ..models import RawItem, guess_lang, safe_url
from .base import BaseCollector
from .social import clean_caption, epoch_or_none, extract_balanced, make_raw, passes_filters, title_from

log = logging.getLogger("pulsefeed.instagram")

BASE = "https://www.instagram.com"
IG_APP_ID = "936619743392459"   # ვებ-აპის საჯარო ID, რომელსაც Instagram-ის საკუთარი ვებ-კლიენტი იყენებს
RATE_KEY = "instagram"
MIN_INTERVAL_S = 3.0            # დომენზე მაქსიმუმ 1 მოთხოვნა 3 წამში
LOOKBACK_LIMIT = 12


def node_to_raw(node: dict, username: str, blocked_words: tuple[str, ...] = ()) -> RawItem | None:
    shortcode = node.get("shortcode")
    if not shortcode:
        return None
    edges = (node.get("edge_media_to_caption") or {}).get("edges") or []
    caption = clean_caption((edges[0].get("node") or {}).get("text") if edges else "")
    owner = (node.get("owner") or {}).get("username") or username
    thumb = safe_url(node.get("display_url"))
    published = epoch_or_none(node.get("taken_at_timestamp"))
    if published is None or not passes_filters(title_from(caption), caption, thumb, blocked_words):
        return None
    is_video = bool(node.get("is_video"))
    return make_raw(
        platform="instagram",
        external_id=shortcode,
        url=f"https://www.instagram.com/p/{shortcode}/",
        type="video" if is_video else "photo",
        published_at=published,
        title=title_from(caption),
        body=caption or None,
        author=owner,
        author_url=f"https://www.instagram.com/{owner}/",
        thumb_url=thumb,
        lang=guess_lang(caption),
        views=(node.get("video_view_count") if is_video else None),
        likes=(node.get("edge_liked_by") or {}).get("count"),
        comments=(node.get("edge_media_to_comment") or {}).get("count"),
    )


def _from_edges(edges: list, username: str, blocked: tuple[str, ...]) -> list[RawItem]:
    out: list[RawItem] = []
    for e in edges or []:
        raw = node_to_raw((e or {}).get("node") or {}, username, blocked)
        if raw:
            out.append(raw)
    return out


def parse_json_api(body: str, username: str, blocked: tuple[str, ...] = ()) -> list[RawItem]:
    import json

    data = json.loads(body)
    user = ((data or {}).get("data") or {}).get("user") or {}
    edges = (user.get("edge_owner_to_timeline_media") or {}).get("edges") or []
    return _from_edges(edges, username, blocked)[:LOOKBACK_LIMIT]


def parse_profile_html(html: str, username: str, blocked: tuple[str, ...] = ()) -> list[RawItem]:
    # VERIFY: გასაღების სახელი ხშირად იცვლება; შეცდომის შემთხვევაში ლოგში ცარიელი შედეგი ჩანს.
    key = html.find('"edge_owner_to_timeline_media"')
    if key == -1:
        return []
    edges = extract_balanced(html, html.find('"edges"', key), "[")
    if not isinstance(edges, list):
        return []
    return _from_edges(edges, username, blocked)[:LOOKBACK_LIMIT]


async def fetch_profile(client: httpx.AsyncClient, username: str, blocked: tuple[str, ...], on_attempt=None) -> list[RawItem]:
    try:
        resp = await fetch_with_policy(
            client, f"{BASE}/api/v1/users/web_profile_info/",
            params={"username": username},
            headers={"x-ig-app-id": IG_APP_ID, "Accept": "application/json"},
            rate_key=RATE_KEY, retries=1, timeout=8.0, on_attempt=on_attempt,
        )
        items = parse_json_api(resp.text, username, blocked)
        if items:
            return items
    except (FetchError, ValueError):
        pass  # 429 ან გატეხილი JSON → HTML ფოლბექი
    resp = await fetch_with_policy(
        client, f"{BASE}/{quote(username)}/",
        headers={"Accept": "text/html"}, rate_key=RATE_KEY, retries=1, timeout=8.0, on_attempt=on_attempt,
    )
    return parse_profile_html(resp.text, username, blocked)


class InstagramCollector(BaseCollector):
    platform = "instagram"
    tick_s = 5.0

    def __init__(self, svc) -> None:
        super().__init__(svc)
        RATE.configure(RATE_KEY, MIN_INTERVAL_S)

    def available(self) -> bool:
        if not self.svc.cfg.instagram_accounts:
            self.status.note = "INSTAGRAM_ACCOUNTS არ არის დაყენებული"
            return False
        return True

    async def cycle(self) -> int:
        db = self.svc.db
        cfg = self.svc.cfg
        due = await asyncio.to_thread(
            db.query,
            "SELECT id, external_id FROM sources WHERE platform='instagram' AND active=1 "
            "AND last_polled + poll_interval_s <= ? ORDER BY last_polled ASC",
            (int(time.time()),),
        )
        total = 0
        for src in due:
            try:
                items = await fetch_profile(
                    self.svc.client, src["external_id"], cfg.social_blocked_words,
                    on_attempt=self.count_request,
                )
                self.mark(True)
                if items:
                    res = await asyncio.to_thread(self.svc.ingestor.ingest, items)
                    self.status.items_total += res.new
                    total += len(items)
            except FetchError as exc:
                self.mark(False, str(exc))
                if exc.status in (403, 429):
                    self.status.note = f"Instagram შეზღუდა მოთხოვნა (HTTP {exc.status}) — შემდეგ ციკლზე ხელახლა ვცდით"
            except (ValueError, TypeError) as exc:
                self.mark(False, f"bad Instagram response: {exc}")
            finally:
                await asyncio.to_thread(self._touch, src["id"])
        return total

    def _touch(self, source_id: int) -> None:
        self.svc.db.execute("UPDATE sources SET last_polled=? WHERE id=?", (int(time.time()), source_id))
