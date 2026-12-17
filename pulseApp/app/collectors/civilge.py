"""Civil.ge-ის საჯარო RSS: სტატიები რჩება დაფაზე X-ის გათიშვის შემთხვევაშიც."""
from __future__ import annotations

import asyncio
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlsplit

from ..http import RATE, FetchError, fetch_with_policy
from ..models import RawItem, guess_lang, safe_url
from .base import BaseCollector

log = logging.getLogger("pulsefeed.civilge")
FEED_URL = "https://civil.ge/feed"
RATE_KEY = "civilge"
MIN_INTERVAL_S = 30.0


class _ImageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "img":
            values = dict(attrs)
            candidate = values.get("src") or values.get("data-src")
            if candidate:
                self.images.append(candidate)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _text(node: ET.Element, name: str) -> str:
    for child in list(node):
        if _local(child.tag) == name:
            return "".join(child.itertext()).strip()
    return ""


def _published(value: str) -> int | None:
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (TypeError, ValueError, OverflowError):
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def _description_text(value: str) -> str:
    value = unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", value).strip()[:12000]


def parse_civilge_feed(xml: str, now: int | None = None) -> list[RawItem]:
    root = ET.fromstring(xml)
    now = int(time.time()) if now is None else int(now)
    out, seen = [], set()
    for node in root.iter():
        if _local(node.tag) not in {"item", "entry"}:
            continue
        link = _text(node, "link")
        if not link:
            for child in list(node):
                if _local(child.tag) == "link":
                    link = child.attrib.get("href", "")
                    break
        link = safe_url(link)
        if not link:
            continue
        parts = urlsplit(link)
        if parts.hostname not in {"civil.ge", "www.civil.ge"}:
            continue
        published = _published(_text(node, "pubdate") or _text(node, "published") or _text(node, "updated"))
        if not published or published > now + 900 or published < now - 14 * 86400:
            continue
        canonical = "https://civil.ge" + parts.path.rstrip("/")
        external_id = re.search(r"/archives/(\d+)", canonical)
        if not external_id:
            continue
        key = external_id.group(1)
        if key in seen:
            continue
        seen.add(key)
        title = _text(node, "title")
        description = _text(node, "encoded") or _text(node, "description") or _text(node, "summary") or _text(node, "content")
        body = _description_text(description)
        image_parser = _ImageParser()
        try:
            image_parser.feed(description)
        except Exception:
            pass
        thumb = None
        for child in node.iter():
            if _local(child.tag) in {"content", "thumbnail", "enclosure"}:
                thumb = safe_url(child.attrib.get("url"))
                if thumb:
                    break
        if not thumb:
            thumb = next((safe_url(v) for v in image_parser.images if safe_url(v)), None)
        out.append(RawItem(
            platform="x", external_id=f"civilge:{key}", url=canonical, canonical_url=canonical,
            type="photo" if thumb else "post", published_at=published,
            title=title[:500] or body[:120], body=body or None,
            author="Civil Georgia", author_url="https://civil.ge/",
            venue="Civil.ge RSS", lang=guess_lang(title + " " + body), genre="news",
            thumb_url=thumb, views=None, likes=None, comments=None, shares=None,
        ))
    return sorted(out, key=lambda item: item.published_at, reverse=True)


class CivilGeCollector(BaseCollector):
    platform = "civilge"
    tick_s = 5.0

    def __init__(self, svc) -> None:
        super().__init__(svc)
        RATE.configure(RATE_KEY, MIN_INTERVAL_S)
        self._next_poll = 0

    async def cycle(self) -> int:
        now = int(time.time())
        if now < self._next_poll:
            return 0
        self._next_poll = now + self.svc.cfg.civilge_poll_s
        try:
            response = await fetch_with_policy(
                self.svc.client, FEED_URL,
                headers={"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8",
                         "User-Agent": "PulseFeed/1.0 (+https://pulsefeed-es7v.onrender.com)"},
                rate_key=RATE_KEY, retries=1, timeout=15.0, on_attempt=self.count_request,
            )
            items = parse_civilge_feed(response.text, now)
            if items:
                result = await asyncio.to_thread(self.svc.ingestor.ingest, items)
                self.status.items_total += result.new
            newest = items[0].published_at if items else 0
            if newest:
                await asyncio.to_thread(self.svc.db.set_meta, "civilge_feed_newest", str(newest))
            self.status.extra = {"feed_url": FEED_URL, "fetched": len(items), "newest": newest}
            self.mark(True)
            log.info("Civil.ge RSS fetched=%s newest=%s", len(items), newest)
            return len(items)
        except (FetchError, ValueError, TypeError) as exc:
            self.mark(False, str(exc))
            log.warning("Civil.ge RSS fetch failed: %s", exc)
            return 0
