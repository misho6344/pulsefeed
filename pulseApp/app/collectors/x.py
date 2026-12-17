"""X-ის საჯარო RSS წყაროები: Twiiit/Nitter mirrors; HTML პროფილის პარსინგი აღარ გამოიყენება."""
from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser

from ..http import RATE, fetch_with_policy
from ..models import RawItem, guess_lang, safe_url
from .base import BaseCollector
from .social import clean_caption, make_raw, title_from

log = logging.getLogger("pulsefeed.x")
RATE_KEY = "x"
MIN_INTERVAL_S = 3.0
METRICS_RATE_KEY = "x_metrics"
MAX_METRIC_HYDRATIONS = 20
RSS_SOURCES = (
    "https://twiiit.com/{h}/rss",
    "https://shitter.privacy2026.st/{h}/rss",
    "https://nitter.privacydev.net/{h}/rss",
    "https://nitter.poast.org/{h}/rss",
)
STATUS_RE = re.compile(r"/status/(\d+)")
ARTICLE_RE = re.compile(r"https?://(?:www\.)?civil\.ge/archives/(\d+)", re.I)
UA = "Mozilla/5.0 (compatible; PulseFeed/1.0; +https://pulsefeed-es7v.onrender.com)"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(node: ET.Element, name: str) -> str:
    for child in list(node):
        if _local(child.tag) == name.lower():
            return "".join(child.itertext()).strip()
    return ""


class _MediaImageParser(HTMLParser):
    """RSS description-ში ჩაშენებული ფოტოების უსაფრთხო ამომღები."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() not in {"img", "source"}:
            return
        values = dict(attrs)
        for key in ("src", "data-src", "data-original", "srcset"):
            value = values.get(key)
            if not value:
                continue
            # srcset-ის პირველი, ყველაზე მცირე კანდიდატის ნაცვლად ვირჩევთ ბოლო/უმაღლეს ვარიანტს.
            candidate = value.split(",")[-1].strip().split(" ")[0] if key == "srcset" else value
            candidate = safe_url(candidate)
            if candidate:
                self.images.append(candidate)


def _rss_thumbnail(node: ET.Element, description: str) -> str | None:
    # Nitter/Twiiit სხვადასხვა RSS namespace-ს იყენებს.
    for child in node.iter():
        name = _local(child.tag)
        if name not in {"content", "thumbnail", "enclosure"}:
            continue
        media_type = (child.attrib.get("medium") or child.attrib.get("type") or "").lower()
        url = safe_url(child.attrib.get("url") or child.attrib.get("href"))
        if url and (not media_type or media_type.startswith("image") or name in {"thumbnail", "enclosure"}):
            return url
    parser = _MediaImageParser()
    try:
        parser.feed(description or "")
    except Exception:
        pass
    return parser.images[0] if parser.images else None


def _hydrated_thumbnail(data: dict) -> str | None:
    """tweet-result-ის photos/mediaDetails/entities და video poster ველები."""
    candidates = []
    for key in ("photos", "mediaDetails", "media_details"):
        value = data.get(key)
        if isinstance(value, list):
            candidates.extend(value)
    for parent_key in ("entities", "extended_entities"):
        parent = data.get(parent_key)
        if isinstance(parent, dict):
            media = parent.get("media")
            if isinstance(media, list):
                candidates.extend(media)
    video = data.get("video")
    if isinstance(video, dict):
        candidates.append(video)
    for entry in candidates:
        if not isinstance(entry, dict):
            continue
        for key in ("url", "media_url_https", "media_url", "mediaUrl", "src", "poster"):
            candidate = safe_url(entry.get(key))
            if candidate:
                return candidate
        sizes = entry.get("sizes")
        if isinstance(sizes, dict):
            for size in ("large", "medium", "small", "thumb"):
                value = sizes.get(size)
                if isinstance(value, dict):
                    candidate = safe_url(value.get("url"))
                    if candidate:
                        return candidate
    return None


def _dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        value = parsedate_to_datetime(raw.strip())
    except (TypeError, ValueError, OverflowError):
        try:
            value = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except (TypeError, ValueError, OverflowError):
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def parse_rss_items(xml: str, handle: str, blocked: tuple[str, ...] = (),
                    max_age_days: int = 30, now: datetime | None = None) -> list[RawItem]:
    """RSS item-ების დეტერმინისტული პარსინგი; თარიღის გარეშე/მომავლის ელემენტები იფილტრება."""
    root = ET.fromstring(xml)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    cutoff = now - timedelta(days=max(1, min(90, int(max_age_days))))
    future_limit = now + timedelta(minutes=15)
    rows: list[tuple[datetime, RawItem]] = []
    seen: set[str] = set()
    for node in root.iter():
        if _local(node.tag) != "item":
            continue
        link = _child_text(node, "link")
        description = _child_text(node, "description")
        thumb = _rss_thumbnail(node, description)
        published = _dt(_child_text(node, "pubdate") or _child_text(node, "published") or _child_text(node, "updated"))
        match = STATUS_RE.search(link)
        if not match or published is None or published > future_limit:
            continue
        sid = match.group(1)
        if sid in seen:
            continue
        seen.add(sid)
        body = clean_caption(description)
        # Twiiit/Nitter descriptions may contain an expanded Civil.ge article link.
        article_match = ARTICLE_RE.search(unescape(description))
        canonical = f"https://civil.ge/archives/{article_match.group(1)}" if article_match else None
        haystack = f"{title_from(body)} {body}".lower()
        if not body or any(word.lower() in haystack for word in blocked if word):
            continue
        rows.append((published, make_raw(
            platform="x", external_id=sid,
            url=f"https://x.com/{handle}/status/{sid}",
            canonical_url=canonical,
            type="photo" if thumb else "post", published_at=int(published.timestamp()),
            title=title_from(body), body=body or None, author=handle,
            author_url=f"https://x.com/{handle}", thumb_url=thumb,
            lang=guess_lang(body), views=None,
        )))
    rows.sort(key=lambda pair: pair[0], reverse=True)
    # Sort first, then apply the configured age gate so pinned/feed order cannot affect selection.
    return [item for published, item in rows if published >= cutoff]


def _newest(items: list[RawItem]) -> datetime | None:
    if not items:
        return None
    return datetime.fromtimestamp(max(x.published_at for x in items), timezone.utc)


async def fetch_posts(client, handle: str, blocked: tuple[str, ...] = (),
                      max_age_days: int = 30, stale_after_days: int = 3,
                      now: datetime | None = None, on_attempt=None) -> dict:
    """ყველა RSS mirror-ს ამოწმებს; ირჩევს უახლესს და არა უბრალოდ პირველ ხელმისაწვდომს."""
    now = now or datetime.now(timezone.utc)
    best = None
    errors = []
    for template in RSS_SOURCES:
        url = template.format(h=handle)
        try:
            response = await fetch_with_policy(
                client, url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8"},
                rate_key=RATE_KEY, retries=0, timeout=15.0, on_attempt=on_attempt,
            )
            content_type = response.headers.get("content-type", "").lower()
            if "html" in content_type and "<rss" not in response.text[:2048].lower():
                raise ValueError("source returned HTML, not RSS")
            if "<rss" not in response.text[:4096].lower():
                raise ValueError("not an RSS document")
            # Parse the maximum supported window first so stale mirrors remain diagnosable.
            all_items = parse_rss_items(response.text, handle, blocked, 90, now)
            newest = _newest(all_items)
            cutoff = now - timedelta(days=max(1, min(90, int(max_age_days))))
            items = [item for item in all_items if item.published_at >= int(cutoff.timestamp())]
            stale = newest is None or (now - newest) >= timedelta(days=stale_after_days)
            candidate = {"posts": items, "source_url": url, "fetched": len(all_items),
                         "newest": newest, "stale": stale}
            if best is None or (newest or datetime.min.replace(tzinfo=timezone.utc)) > (
                best["newest"] or datetime.min.replace(tzinfo=timezone.utc)
            ):
                best = candidate
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
            log.warning("X RSS source failed for @%s (%s): %s", handle, url, exc)
    if best is not None:
        await hydrate_metrics(client, best["posts"], on_attempt=on_attempt)
        return best
    raise RuntimeError("; ".join(errors) or f"no RSS source available for @{handle}")



async def hydrate_metrics(client, items: list[RawItem], on_attempt=None) -> int:
    """RSS-ით აღმოჩენილ ID-ებზე მეორადად იღებს engagement-ს; პროფილის პინირებული პოსტები არ აღმოაჩენს."""
    RATE.configure(METRICS_RATE_KEY, 0.5)
    hydrated = 0
    for item in items[:MAX_METRIC_HYDRATIONS]:
        url = f"https://cdn.syndication.twimg.com/tweet-result?id={item.external_id}&token=x"
        try:
            response = await fetch_with_policy(
                client, url, headers={"User-Agent": UA, "Accept": "application/json"},
                rate_key=METRICS_RATE_KEY, retries=0, timeout=8.0, on_attempt=on_attempt,
            )
            data = response.json()
            if not isinstance(data, dict):
                continue
            # RSS mirrors omit media inconsistently; tweet-result often exposes photos separately.
            if not item.thumb_url:
                item.thumb_url = _hydrated_thumbnail(data)
                if item.thumb_url and item.type != "video":
                    item.type = "photo"
            item.likes = data.get("favorite_count") if isinstance(data.get("favorite_count"), int) else item.likes
            replies = data.get("reply_count", data.get("conversation_count"))
            item.comments = replies if isinstance(replies, int) else item.comments
            retweets = data.get("retweet_count")
            item.shares = retweets if isinstance(retweets, int) else item.shares
            views = data.get("views")
            if isinstance(views, dict):
                views = views.get("count")
            if isinstance(views, str) and views.isdigit():
                views = int(views)
            item.views = views if isinstance(views, int) else item.views
            if any(value is not None for value in (item.likes, item.comments, item.shares, item.views)):
                hydrated += 1
        except Exception as exc:
            log.debug("X metrics unavailable for tweet %s: %s", item.external_id, type(exc).__name__)
    return hydrated


async def collect(handles: tuple[str, ...] | list[str], fetch_one):
    """ანგარიშები იზოლირებულია: ერთის შეცდომა დანარჩენების შეგროვებას არ წყვეტს."""
    posts, health = [], []
    for handle in handles:
        try:
            result = await fetch_one(handle)
            posts.extend(result["posts"])
            health.append({"account": handle, "ok": True, "fetched": result["fetched"], "kept": len(result["posts"]),
                           "newest": result["newest"].isoformat() if result["newest"] else None,
                           "stale": result["stale"], "source": result["source_url"]})
        except Exception as exc:
            log.exception("X account @%s failed", handle)
            health.append({"account": handle, "ok": False, "error": str(exc)})
    return posts, health


class XCollector(BaseCollector):
    platform = "x"
    tick_s = 5.0

    def __init__(self, svc) -> None:
        super().__init__(svc)
        RATE.configure(RATE_KEY, MIN_INTERVAL_S)
        self._next_poll = 0

    def available(self) -> bool:
        if not self.svc.cfg.x_accounts:
            self.status.note = "X_ACCOUNTS არ არის დაყენებული"
            return False
        return True

    async def cycle(self) -> int:
        cfg = self.svc.cfg
        now = int(datetime.now(timezone.utc).timestamp())
        if now < self._next_poll:
            return 0
        self._next_poll = now + cfg.x_poll_s
        async def one(handle):
            return await fetch_posts(self.svc.client, handle, cfg.social_blocked_words,
                                     cfg.x_max_age_days, cfg.x_stale_after_days,
                                     on_attempt=self.count_request)
        items, health = await collect(cfg.x_accounts, one)
        total = 0
        for row in health:
            if row["ok"]:
                self.mark(True)
            else:
                self.mark(False, row["error"])
        if items:
            result = await asyncio.to_thread(self.svc.ingestor.ingest, items)
            self.status.items_total += result.new
            total = len(items)
        civil_newest = await asyncio.to_thread(self.svc.db.get_meta, "civilge_feed_newest")
        civil_newest = int(civil_newest) if civil_newest else None
        for row in health:
            if not row["ok"]:
                continue
            newest = datetime.fromisoformat(row["newest"]) if row["newest"] else None
            if civil_newest and newest:
                row["stale_vs_civilge"] = (civil_newest - int(newest.timestamp())) > cfg.x_stale_after_days * 86400
            else:
                row["stale_vs_civilge"] = newest is None
        self.status.extra = {"accounts": health, "newest_civilge": civil_newest}
        for row in health:
            if row["ok"]:
                log.info("X RSS @%s source=%s fetched=%s kept=%s newest=%s stale=%s stale_vs_civilge=%s",
                         row["account"], row["source"], row["fetched"], row["kept"], row["newest"],
                         row["stale"], row.get("stale_vs_civilge"))
        return total
