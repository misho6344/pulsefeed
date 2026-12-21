"""Registry-driven RSS/Atom collector with conditional requests and per-source failure isolation."""
from __future__ import annotations

import asyncio
import calendar
import hashlib
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx
import feedparser

from ..genres import genre_for_rss
from ..perf import timed_call
from ..models import RawItem, canonicalize_url, guess_lang, safe_url
from .base import BaseCollector

log = logging.getLogger("pulsefeed.rss")
MAX_AGE_S = 7 * 86400
MAX_BODY_CHARS = 12000


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child(node: ET.Element, *names: str) -> ET.Element | None:
    wanted = set(names)
    for child in list(node):
        if _local(child.tag) in wanted:
            return child
    return None


def _text(node: ET.Element, *names: str) -> str:
    child = _child(node, *names)
    return "".join(child.itertext()).strip() if child is not None else ""


def _link(node: ET.Element) -> str:
    for child in list(node):
        if _local(child.tag) == "link":
            value = child.attrib.get("href") or "".join(child.itertext()).strip()
            if value and child.attrib.get("rel", "alternate") in {"alternate", "canonical"}:
                return value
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


class _HTMLContent(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.images: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag.lower() in {"script", "style"}:
            self._skip += 1
        if tag.lower() == "img":
            for key in ("src", "data-src", "data-original"):
                if values.get(key):
                    self.images.append(values[key])
                    break

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style"} and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.text.append(data.strip())


def _html_content(value: str, base_url: str) -> tuple[str, str | None]:
    parser = _HTMLContent()
    try:
        parser.feed(value[:MAX_BODY_CHARS * 8])
    except Exception:
        pass
    body = re.sub(r"\s+", " ", unescape(" ".join(parser.text))).strip()
    image = next((safe_url(urljoin(base_url, u)) for u in parser.images if safe_url(urljoin(base_url, u))), None)
    return body[:MAX_BODY_CHARS], image


@timed_call("parse_feed", warn_wall=1.0)
def parse_feed(xml: str, source: dict, now: int | None = None) -> list[RawItem]:
    now = int(time.time()) if now is None else int(now)
    slug = source["slug"]
    source_lang = source["lang"]
    source_id = int(source["id"])
    out: list[RawItem] = []
    seen: set[str] = set()
    try:
        root = ET.fromstring(xml)
        entries = []
        for node in root.iter():
            if _local(node.tag) not in {"item", "entry"}:
                continue
            content_node = _child(node, "encoded", "content", "description", "summary")
            entries.append({
                "link": _link(node),
                "guid": _text(node, "guid", "id"),
                "date": _text(node, "pubdate", "published", "updated", "date", "issued"),
                "title": _text(node, "title"),
                "content": "".join(content_node.itertext()) if content_node is not None else "",
                "author": _text(node, "creator", "author", "name"),
                "images": [
                    child.attrib.get("url") for child in node.iter()
                    if _local(child.tag) in {"content", "thumbnail", "enclosure"}
                    and child.attrib.get("url")
                    and (not child.attrib.get("type") or child.attrib.get("type", "").startswith("image/"))
                ],
            })
    except ET.ParseError:
        # Some publishers emit recoverable, malformed XML. Keep strict parsing for
        # valid feeds and use feedparser only as a tolerant recovery path.
        parsed = feedparser.parse(xml)
        entries = []
        for entry in parsed.entries:
            links = entry.get("links") or []
            raw_link = entry.get("link") or next(
                (link.get("href") for link in links if link.get("rel", "alternate") in {"alternate", "canonical"}), ""
            )
            date_struct = entry.get("published_parsed") or entry.get("updated_parsed")
            published = calendar.timegm(date_struct) if date_struct else None
            content_values = entry.get("content") or []
            raw_content = content_values[0].get("value", "") if content_values else entry.get("summary", "")
            images = []
            for enclosure in entry.get("enclosures") or []:
                if enclosure.get("href") and (not enclosure.get("type") or enclosure.get("type", "").startswith("image/")):
                    images.append(enclosure["href"])
            for media in entry.get("media_thumbnail") or []:
                if media.get("url"):
                    images.append(media["url"])
            entries.append({
                "link": raw_link, "guid": entry.get("id", ""),
                "date": published, "title": entry.get("title", ""),
                "content": raw_content, "author": (entry.get("author_detail") or {}).get("name") or entry.get("author", ""),
                "images": images,
            })
    for entry in entries:
        raw_link = entry["link"]
        url = safe_url(urljoin(source["feed_url"], raw_link)) if raw_link else None
        canonical = canonicalize_url(url)
        if not url or not canonical:
            continue
        date_value = entry["date"]
        published = date_value if isinstance(date_value, int) else _published(date_value)
        # Feeds such as BBC/DW may contain old entries before current entries; never trust feed order.
        if published is None or published > now + 900 or published < now - MAX_AGE_S:
            continue
        guid = entry["guid"] or canonical
        external_id = f"{slug}:{hashlib.sha256(str(guid).encode('utf-8')).hexdigest()[:32]}"
        if external_id in seen:
            continue
        seen.add(external_id)
        title = str(entry["title"] or "").strip()
        body, html_image = _html_content(str(entry["content"] or ""), url)
        thumb = html_image
        for candidate in entry["images"]:
            thumb = safe_url(urljoin(url, candidate)) or thumb
            if thumb:
                break
        author = str(entry["author"] or "")[:100] or source["name"]
        detected = guess_lang(f"{title} {body}")
        effective_lang = detected or source_lang
        out.append(RawItem(
            platform="rss",
            external_id=external_id,
            url=url,
            canonical_url=canonical,
            type="photo" if thumb else "post",
            published_at=published,
            title=title[:500] or body[:120],
            body=body or None,
            author=author,
            venue=source["name"],
            lang=effective_lang,
            source_id=source_id,
            source_lang=source_lang,
            genre=genre_for_rss(title, body),
            thumb_url=thumb,
        ))
    return sorted(out, key=lambda item: item.published_at, reverse=True)


class RSSCollector(BaseCollector):
    platform = "rss"
    tick_s = 10.0

    def __init__(self, svc, source):
        self.source = dict(source)
        self.platform = f"rss:{self.source['slug']}"
        super().__init__(svc)
        self._next_poll = 0
        self.tick_s = min(30.0, max(5.0, float(self.source["interval_s"])))

    def _fetch_netgazeti(self, headers: dict):
        from curl_cffi import requests
        return requests.get(
            self.source["feed_url"], headers=headers, timeout=20, impersonate="chrome"
        )

    async def cycle(self) -> int:
        now = int(time.time())
        if now < self._next_poll:
            return 0
        self._next_poll = now + max(60, int(self.source["interval_s"]))
        source_id = int(self.source["id"])
        started = int(time.time())
        headers = {"Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8",
                   "User-Agent": "PulseFeed/1.0 (+https://pulsefeed-es7v.onrender.com)"}
        if self.source.get("etag"):
            headers["If-None-Match"] = self.source["etag"]
        if self.source.get("last_modified"):
            headers["If-Modified-Since"] = self.source["last_modified"]
        http_status = None
        try:
            self.count_request("started")
            if self.source["slug"] == "netgazeti-ka":
                response = await asyncio.to_thread(self._fetch_netgazeti, headers)
            else:
                response = await self.svc.client.get(self.source["feed_url"], headers=headers, timeout=20.0)
            http_status = response.status_code
            if response.status_code == 304:
                await asyncio.to_thread(self.svc.db.execute,
                    "UPDATE sources SET last_fetch_at=?, error_count=0 WHERE id=?", (int(time.time()), source_id)
                )
                await asyncio.to_thread(self.svc.db.execute,
                    "INSERT INTO fetch_log(source_id,started_at,finished_at,status,http_status,etag,last_modified) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (source_id, started, int(time.time()), "not_modified", 304,
                     response.headers.get("ETag", self.source.get("etag")),
                     response.headers.get("Last-Modified", self.source.get("last_modified"))),
                )
                self.mark(True)
                return 0
            response.raise_for_status()
            # CPU-bound XML parsing: keep it off the event loop so HTTP stays responsive.
            items = await asyncio.to_thread(parse_feed, response.text, self.source, now)
            result = await asyncio.to_thread(self.svc.ingestor.ingest, items) if items else None
            etag = response.headers.get("ETag")
            last_modified = response.headers.get("Last-Modified")
            finished = int(time.time())
            await asyncio.to_thread(self.svc.db.execute,
                "UPDATE sources SET etag=COALESCE(?,etag), last_modified=COALESCE(?,last_modified), "
                "last_fetch_at=?, error_count=0 WHERE id=?",
                (etag, last_modified, finished, source_id),
            )
            await asyncio.to_thread(self.svc.db.execute,
                "INSERT INTO fetch_log(source_id,started_at,finished_at,status,http_status,items_seen,items_new,etag,last_modified) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (source_id, started, finished, "ok", http_status, len(items),
                 result.new if result else 0, etag, last_modified),
            )
            self.status.items_total += result.new if result else 0
            self.status.extra = {"source": self.source["slug"], "fetched": len(items)}
            self.mark(True)
            return len(items)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            finished = int(time.time())
            message = f"{type(exc).__name__}: {exc}"[:500]
            await asyncio.to_thread(self.svc.db.execute,
                "UPDATE sources SET last_fetch_at=?, error_count=error_count+1 WHERE id=?",
                (finished, source_id),
            )
            await asyncio.to_thread(self.svc.db.execute,
                "INSERT INTO fetch_log(source_id,started_at,finished_at,status,http_status,error) "
                "VALUES(?,?,?,?,?,?)",
                (source_id, started, finished, "error", http_status, message),
            )
            self.mark(False, message)
            log.warning("RSS %s failed: %s", self.source["slug"], message)
            return 0
