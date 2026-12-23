"""Reddit-ის საჯარო პოსტები Arctic Shift-ის უფასო არქივის API-დან (ანგარიში/გასაღები არ სჭირდება)."""
from __future__ import annotations

import asyncio
import calendar
import html
import ipaddress
import logging
import os
import socket
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

from ..http import RATE, FetchError, fetch_with_policy
from ..genres import genre_for_subreddit
from ..models import RawItem, guess_content_lang, guess_lang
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


def _youtube_embed_url(target: object) -> str | None:
    """Convert supported public YouTube URLs to a privacy-enhanced embed URL."""
    if not isinstance(target, str):
        return None
    try:
        parts = urlsplit(target)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host not in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        return None
    video_id = None
    if host == "youtu.be":
        video_id = parts.path.strip("/").split("/", 1)[0]
    elif parts.path == "/watch":
        video_id = (parse_qs(parts.query).get("v") or [None])[0]
    else:
        segments = [x for x in parts.path.split("/") if x]
        if len(segments) >= 2 and segments[0] in {"shorts", "live", "embed"}:
            video_id = segments[1]
    if not isinstance(video_id, str) or len(video_id) != 11 or not all(ch.isalnum() or ch in "_-" for ch in video_id):
        return None
    return f"https://www.youtube-nocookie.com/embed/{video_id}"


def _youtube_thumbnail_url(target: object) -> str | None:
    """Return YouTube's public thumbnail URL without requiring a Data API key."""
    embed = _youtube_embed_url(target)
    if not embed:
        return None
    video_id = embed.rsplit("/", 1)[-1]
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _type(d: dict) -> str:
    hint = (d.get("post_hint") or "").lower()
    target = d.get("url") or ""
    host = urlsplit(target).netloc.lower() if isinstance(target, str) else ""
    if hint in ("hosted:video", "rich:video", "video") or host == "v.redd.it" or _youtube_embed_url(target):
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


def _reddit_media_url(value: object, suffix: str | None = None) -> str | None:
    """Validate signed Reddit video manifests; never accept arbitrary stream hosts."""
    if not isinstance(value, str):
        return None
    value = html.unescape(value.strip())
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        return None
    if not (host == "v.redd.it" or host.endswith(".redd.it") or host.endswith(".reddit.com") or host.endswith(".redditmedia.com")):
        return None
    if suffix and not parts.path.endswith(suffix):
        return None
    return value if len(value) <= 2048 else None


def _preview_image_url(value: object) -> str | None:
    """Accept HTTPS preview images from Reddit metadata, including external publishers/CDNs."""
    if not isinstance(value, str):
        return None
    value = html.unescape(value.strip())
    if len(value) > 2048:
        return None
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
        if parts.scheme != "https" or not host or parts.username or parts.password or port not in (None, 443):
            return None
        if host == "localhost" or host.endswith(".localhost") or host.endswith(".local") or host.endswith(".internal"):
            return None
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            return None
    except ValueError:
        return None
    return value



class _PreviewMetaParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "meta":
            return
        values = {str(k).lower(): str(v) for k, v in attrs if k and v is not None}
        key = (values.get("property") or values.get("name") or "").lower()
        if key in {"og:image", "og:image:url", "twitter:image", "twitter:image:src"}:
            self.images.append(values.get("content", ""))


def _host_is_public(host: str) -> bool:
    try:
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addresses = {ipaddress.ip_address(row[4][0]) for row in answers}
        return bool(addresses) and all(addr.is_global for addr in addresses)
    except (OSError, ValueError):
        return False


def _extract_preview_image_from_html(document: str, page_url: str) -> str | None:
    from urllib.parse import urljoin
    parser = _PreviewMetaParser()
    try:
        parser.feed(document[:1000000])
    except Exception:
        return None
    for candidate in parser.images:
        if candidate:
            image_url = _preview_image_url(urljoin(page_url, candidate))
            if image_url:
                return image_url
    return None


async def _fetch_external_preview(client, target: str) -> str | None:
    try:
        parts = urlsplit(target)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or not host or parts.username or parts.password or parts.port not in (None, 443):
            return None
        if not await asyncio.to_thread(_host_is_public, host):
            return None
        response = await client.get(
            target,
            headers={"User-Agent": "Mozilla/5.0 (compatible; PulseFeedPreview/1.0)", "Accept": "text/html"},
            timeout=5.0,
            follow_redirects=False,
        )
        if response.status_code != 200 or "text/html" not in response.headers.get("content-type", "").lower():
            return None
        if len(response.content) > 1000000:
            return None
        return _extract_preview_image_from_html(response.text, target)
    except Exception as exc:
        log.debug("External preview lookup skipped: %s", type(exc).__name__)
        return None


def _extract_media_metadata(post: dict) -> dict:
    """Extract Reddit's canonical thumbnail and signed adaptive-stream URLs."""
    media = post.get("secure_media") or post.get("secureMedia") or post.get("media") or {}
    reddit_video = (media.get("reddit_video") or media.get("redditVideo")) if isinstance(media, dict) else None
    if not isinstance(reddit_video, dict):
        preview = post.get("preview") or {}
        reddit_video = (preview.get("reddit_video_preview") or preview.get("redditVideoPreview")) if isinstance(preview, dict) else None
    if not isinstance(reddit_video, dict):
        reddit_video = {}
    preview = post.get("preview") or {}
    images = preview.get("images") if isinstance(preview, dict) else None
    preview_url = None
    if isinstance(images, list) and images and isinstance(images[0], dict):
        source = images[0].get("source") or {}
        if isinstance(source, dict):
            preview_url = source.get("url")
    thumb = post.get("thumbnail")
    if isinstance(thumb, dict):
        thumb = thumb.get("url")
    if not isinstance(thumb, str) or thumb.lower() in {"", "self", "default", "nsfw", "spoiler"}:
        thumb = preview_url
    return {
        "thumb_url": _preview_image_url(thumb),
        "dash_url": _reddit_media_url(reddit_video.get("dash_url") or reddit_video.get("dashUrl"), "/DASHPlaylist.mpd"),
        "hls_url": _reddit_media_url(reddit_video.get("hls_url") or reddit_video.get("hlsUrl"), "/HLSPlaylist.m3u8"),
        "is_video": bool(reddit_video) or (post.get("post_hint") or "").lower() in {"hosted:video", "rich:video", "video"},
    }


def enrich_from_post_records(items: list[RawItem], payload: dict) -> int:
    """Merge any available media metadata from an Arctic Shift ID lookup."""
    rows = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(rows, dict):
        children = rows.get("children") or []
        rows = [x.get("data") for x in children if isinstance(x, dict)]
    if not isinstance(rows, list):
        return 0
    by_id = {}
    for post in rows:
        if isinstance(post, dict) and post.get("id"):
            by_id[str(post["id"]).removeprefix("t3_")] = post
    enriched = 0
    for item in items:
        post = by_id.get(item.external_id)
        if not post:
            continue
        meta = _extract_media_metadata(post)
        if meta["is_video"]:
            item.type = "video"
            item.embed_url = meta["dash_url"] or item.embed_url
            item.hls_url = meta["hls_url"] or item.hls_url
        if meta["thumb_url"]:
            item.thumb_url = meta["thumb_url"]
        if meta["thumb_url"] or meta["dash_url"] or meta["hls_url"]:
            enriched += 1
    return enriched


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
        # Moderator-removed posts carry no usable content; skip them.
        if d.get("selftext") == "[removed]" or d.get("removed_by_category") or d.get("title") == "[ Removed by moderator ]":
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
            lang=guess_content_lang(title, body),
            genre=genre_for_subreddit(subreddit),
            venue=f"r/{subreddit}" if subreddit else None,
            thumb_url=(
                _youtube_thumbnail_url(d.get("url"))
                or (d.get("url") if _type(d) == "photo" and isinstance(d.get("url"), str) and d.get("url").startswith("https://") else None)
            ),
            # Reddit-hosted video manifests are enriched separately; external YouTube
            # links can be embedded directly using YouTube's privacy-enhanced player.
            embed_url=_youtube_embed_url(d.get("url")),
            is_nsfw=bool(d.get("over_18")),
            likes=d.get("score"),
            comments=d.get("num_comments"),
        ))
    return out


# Apify actor (unitbytes/reddit-scraper) runs on Apify's servers, so Render's blocked IP is not used.
# Free plan gives about $5/month; one run per subreddit per day keeps the spend inside that.
APIFY_ACTOR = "unitbytes~reddit-scraper"
APIFY_URL = f"https://api.apify.com/v2/acts/{APIFY_ACTOR}/run-sync-get-dataset-items"
APIFY_MIN_INTERVAL_S = 24 * 3600
APIFY_MAX_ITEMS = 10
ARCTIC_DOWN_S = 6 * 3600  # Arctic Shift 5xx: skip it for this long, use fallbacks
PULLPUSH_URL = "https://api.pullpush.io/reddit/search/submission/"
HOT_RSS_URL = "https://www.reddit.com/r/{subreddit}/hot.rss"


def parse_hot_rss(text: str, subreddit: str) -> list[RawItem]:
    """Parse Reddit's public ``/r/<sub>/hot.rss`` Atom feed.

    The feed keeps Reddit's own "hot" order, but it carries no score or comment
    counts, so ``likes``/``comments`` stay empty for these items. Order is kept
    by the feed position; the ranker must not treat missing metrics as zero data.
    """
    import feedparser

    out: list[RawItem] = []
    parsed = feedparser.parse(text)
    for entry in parsed.get("entries", []):
        raw_id = str(entry.get("id") or "")
        pid = raw_id.rsplit("_", 1)[-1] if raw_id.startswith("t3_") else ""
        link = entry.get("link")
        if not pid or not isinstance(link, str) or not link.startswith("https://"):
            continue
        stamp = entry.get("updated_parsed") or entry.get("published_parsed")
        if not stamp:
            continue
        published = calendar.timegm(stamp)
        title = html.unescape(str(entry.get("title") or ""))
        author = str(entry.get("author") or "").replace("/u/", "", 1).strip()
        has_author = bool(author) and author not in ("[deleted]", "AutoModerator")
        out.append(RawItem(
            platform="reddit",
            external_id=pid,
            url=link,
            type="post",
            published_at=published,
            title=title,
            body=None,
            author=f"u/{author}" if has_author else None,
            author_url=f"https://www.reddit.com/user/{author}" if has_author else None,
            lang=guess_content_lang(title, None),
            genre=genre_for_subreddit(subreddit),
            venue=f"r/{subreddit}",
        ))
    return out


def _apify_created(row: dict) -> int | None:
    for key in ("createdAt", "created_utc", "created", "publishedAt"):
        value = row.get(key)
        if isinstance(value, (int, float)):
            return int(value)
        if isinstance(value, str) and value:
            try:
                return int(float(value))
            except ValueError:
                try:
                    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    return int(dt.replace(tzinfo=dt.tzinfo or timezone.utc).timestamp())
                except ValueError:
                    continue
    return None


def parse_apify_items(rows: list, subreddit: str) -> list[RawItem]:
    """Map Apify dataset rows to RawItem. Real score/comment counts are kept, unlike the RSS feed."""
    out: list[RawItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        pid = str(row.get("id") or row.get("postId") or "").removeprefix("t3_")
        link = row.get("url") or row.get("permalink") or ""
        if isinstance(link, str) and link.startswith("/"):
            link = "https://www.reddit.com" + link
        published = _apify_created(row)
        if not pid or not published or not isinstance(link, str) or not link.startswith("https://"):
            continue
        title = html.unescape(str(row.get("title") or ""))
        if title == "[ Removed by moderator ]" or row.get("removed"):
            continue
        author = str(row.get("author") or "").strip()
        has_author = bool(author) and author not in ("[deleted]", "AutoModerator")
        score = row.get("score") if isinstance(row.get("score"), int) else None
        comments = row.get("numComments") if isinstance(row.get("numComments"), int) else row.get("num_comments")
        out.append(RawItem(
            platform="reddit",
            external_id=pid,
            url=link,
            type="post",
            published_at=published,
            title=title,
            body=None,
            author=f"u/{author}" if has_author else None,
            author_url=f"https://www.reddit.com/user/{author}" if has_author else None,
            lang=guess_content_lang(title, None),
            genre=genre_for_subreddit(subreddit),
            venue=f"r/{subreddit}",
            likes=score,
            comments=comments if isinstance(comments, int) else None,
        ))
    return out


class RedditCollector(BaseCollector):
    platform = "reddit"
    tick_s = 5.0

    # Arctic Shift is often down for days; a 15-minute pause would just retry 500s.
    pause_seconds = 3 * 3600

    def __init__(self, svc) -> None:
        super().__init__(svc)
        RATE.configure(RATE_KEY, MIN_INTERVAL_S)
        self._arctic_down_until = 0.0
        self._apify_last: dict[str, float] = {}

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
            is_georgia_source = subreddit.lower() in {
                "sakartvelo", "sakartvelo_ge", "tbilisi", "batumi",
                "kartvelian", "georgia_sakartvelo", "realgeorgia",
            }
            params = {
                # ქართულ წყაროებში უფრო ღრმა ფანჯარა გვჭირდება, რომ მხოლოდ ბოლო პოსტები არ გამოჩნდეს.
                "limit": 50 if is_georgia_source else 25,
                "sort": "desc",
                "after": now - (7 * 86400 if is_georgia_source else LOOKBACK_S),
                "fields": FIELDS,
            }
            if subreddit.lower() not in ("all", "popular"):
                params["subreddit"] = subreddit
            if await self._apify_fetch(src, subreddit, now):
                continue
            if time.time() < self._arctic_down_until:
                if not await self._pullpush_fallback(src, subreddit, now):
                    if not await self._rss_fallback(src, subreddit, now):
                        self.mark(False, "Arctic Shift down; fallbacks failed")
                        await asyncio.to_thread(self._touch, src["id"])
                continue
            try:
                request_headers = {"User-Agent": self.svc.cfg.reddit_user_agent, "Accept": "application/json"}
                # Arctic Shift intermittently returns 422 for expensive searches.
                # Use a bounded retry ladder so one slow subreddit cannot starve the rest.
                retry_params = [params]
                if is_georgia_source:
                    retry_params.extend([
                        {**params, "limit": 25, "after": now - 3 * 86400},
                        {**params, "limit": 10, "after": now - 86400},
                    ])
                else:
                    retry_params.extend([
                        {**params, "limit": 10, "after": now - 86400},
                        {**params, "limit": 5, "after": now - 12 * 3600},
                    ])
                resp = None
                for attempt, query_params in enumerate(retry_params):
                    try:
                        resp = await fetch_with_policy(
                            self.svc.client, f"{BASE}/api/posts/search",
                            params=query_params, headers=request_headers,
                            rate_key=RATE_KEY, on_attempt=self.count_request, retries=1,
                            timeout=25.0,
                        )
                        break
                    except FetchError as exc:
                        if exc.status != 422 or attempt == len(retry_params) - 1:
                            raise
                        age_hours = max(1, int((now - query_params["after"]) / 3600))
                        log.warning(
                            "Arctic Shift query timed out for r/%s; retry %d/%d with limit=%s and %dh window",
                            subreddit, attempt + 1, len(retry_params) - 1,
                            retry_params[attempt + 1]["limit"],
                            max(1, int((now - retry_params[attempt + 1]["after"]) / 3600)),
                        )
                if resp is None:
                    continue
                payload = resp.json()
                if not isinstance(payload, dict) or payload.get("error"):
                    raise ValueError(f"Arctic Shift API error: {payload.get('error') if isinstance(payload, dict) else 'invalid response'}")
                items = parse_archive_posts(payload)
                # The archive search endpoint exposes only discovery fields. Try its
                # ID lookup for richer stored records in one batch; this is same-provider,
                # no-auth enrichment and safely degrades when media fields are absent.
                raw_rows = payload.get("data") or []
                if isinstance(raw_rows, dict):
                    raw_rows = [child.get("data") for child in (raw_rows.get("children") or []) if isinstance(child, dict)]
                raw_by_id = {
                    str(row.get("id")): row for row in raw_rows
                    if isinstance(row, dict) and row.get("id")
                } if isinstance(raw_rows, list) else {}

                def has_external_link(item: RawItem) -> bool:
                    row = raw_by_id.get(item.external_id) or {}
                    target = row.get("url")
                    if not isinstance(target, str):
                        return False
                    try:
                        parts = urlsplit(target)
                    except ValueError:
                        return False
                    host = (parts.hostname or "").lower()
                    if parts.scheme != "https" or not host:
                        return False
                    return not (
                        host == "reddit.com" or host.endswith(".reddit.com")
                        or host == "redd.it" or host.endswith(".redd.it")
                        or host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
                    )

                # Skip plain text posts: metadata lookup is only useful for hosted media
                # and actual outbound links. This keeps the extra request payload small.
                media_items = [
                    x for x in items
                    if x.type in ("video", "photo") or (x.type == "post" and has_external_link(x))
                ]
                if media_items:
                    enriched = 0
                    try:
                        media_resp = await fetch_with_policy(
                            self.svc.client,
                            f"{BASE}/api/posts/ids",
                            params={"ids": ",".join(x.external_id for x in media_items[:25])},
                            headers=request_headers,
                            rate_key=RATE_KEY, on_attempt=self.count_request,
                            retries=0, timeout=15.0,
                        )
                        enriched = enrich_from_post_records(items, media_resp.json())
                    except FetchError as batch_exc:
                        # Arctic Shift can time out on a batch; try at most three single-ID
                        # lookups so a busy archive cannot stall the collector.
                        if batch_exc.status == 422:
                            for candidate in media_items[:3]:
                                try:
                                    single = await fetch_with_policy(
                                        self.svc.client, f"{BASE}/api/posts/ids",
                                        params={"ids": candidate.external_id},
                                        headers=request_headers, rate_key=RATE_KEY,
                                        on_attempt=self.count_request, retries=0, timeout=12.0,
                                    )
                                    enriched += enrich_from_post_records([candidate], single.json())
                                except (FetchError, ValueError, TypeError):
                                    continue
                        else:
                            log.info("Reddit media metadata unavailable from archive ID lookup for r/%s: %s", subreddit, batch_exc)
                    except (ValueError, TypeError) as media_exc:
                        log.info("Invalid archive media metadata for r/%s: %s", subreddit, media_exc)
                    preview_candidates = [
                        x for x in media_items
                        if x.type == "post" and not x.thumb_url and has_external_link(x)
                    ][:3]
                    for candidate in preview_candidates:
                        target = raw_by_id.get(candidate.external_id, {}).get("url")
                        if isinstance(target, str):
                            image_url = await _fetch_external_preview(self.svc.client, target)
                            if image_url:
                                candidate.thumb_url = image_url
                                enriched += 1
                    if enriched:
                        log.info("Enriched %d Reddit media/link previews for r/%s", enriched, subreddit)
                    else:
                        log.info("Archive and page metadata supplied no preview images for %d items in r/%s", len(media_items), subreddit)
                self.mark(True)
                # A successful fetch clears any earlier Arctic Shift error note; otherwise the
                # Reddit chip stays in the warning state ("!") long after the API recovered.
                self.status.note = ""
                ingest_result = None
                if items:
                    ingest_result = await asyncio.to_thread(self.svc.ingestor.ingest, items)
                    self.status.items_total += ingest_result.new
                    total += len(items)
                georgian_items = sum(
                    1 for item in items
                    if (item.lang or "").split("-", 1)[0].lower() == "ka"
                )
                recent_items = [item for item in items if item.published_at >= now - 86400]
                georgian_recent = sum(
                    1 for item in recent_items
                    if (item.lang or "").split("-", 1)[0].lower() == "ka"
                )
                log.info(
                    "Reddit r/%s fetched=%d fetched_24h=%d lang_ka=%d lang_ka_24h=%d "
                    "new=%d updated=%d duplicates=%d skipped=%d",
                    subreddit, len(items), len(recent_items), georgian_items, georgian_recent,
                    ingest_result.new if ingest_result else 0,
                    ingest_result.updated if ingest_result else 0,
                    ingest_result.duplicates if ingest_result else 0,
                    ingest_result.skipped if ingest_result else 0,
                )
                await asyncio.to_thread(self._touch, src["id"])
            except FetchError as exc:
                if exc.status is not None and exc.status >= 500:
                    self._arctic_down_until = time.time() + ARCTIC_DOWN_S
                    log.warning("Arctic Shift returned %s; skipping it for %dh", exc.status, ARCTIC_DOWN_S // 3600)
                if await self._pullpush_fallback(src, subreddit, now):
                    continue
                if await self._rss_fallback(src, subreddit, now):
                    continue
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

    async def _apify_fetch(self, src, subreddit: str, now: int) -> bool:
        """Daily top-posts pull through Apify. True when items were stored."""
        token = os.environ.get("APIFY_TOKEN", "").strip()
        if not token:
            return False
        last = self._apify_last.get(subreddit, 0.0)
        if time.time() - last < APIFY_MIN_INTERVAL_S:
            return False
        self._apify_last[subreddit] = time.time()
        try:
            resp = await fetch_with_policy(
                self.svc.client, APIFY_URL,
                method="POST",
                json_body={"subreddit": subreddit, "sort": "top", "timeFilter": "day",
                           "maxItems": APIFY_MAX_ITEMS, "scrapeComments": False, "includeNSFW": False},
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                rate_key=RATE_KEY, on_attempt=self.count_request, retries=0, timeout=180.0,
            )
            rows = resp.json()
        except (FetchError, ValueError) as exc:
            log.info("Apify fetch failed for r/%s: %s", subreddit, exc)
            return False
        if not isinstance(rows, list) or not rows:
            log.info("Apify returned no rows for r/%s", subreddit)
            return False
        if isinstance(rows[0], dict):
            log.info("Apify r/%s row keys: %s", subreddit, sorted(rows[0].keys())[:40])
        items = parse_apify_items(rows, subreddit)
        if not items:
            return False
        ingest_result = await asyncio.to_thread(self.svc.ingestor.ingest, items)
        self.status.items_total += ingest_result.new
        self.mark(True)
        self.status.note = ""
        await asyncio.to_thread(self._touch, src["id"])
        log.info("Reddit r/%s via Apify: fetched=%d new=%d updated=%d",
                 subreddit, len(items), ingest_result.new, ingest_result.updated)
        return True

    async def _pullpush_fallback(self, src, subreddit: str, now: int) -> bool:
        """Pushshift-compatible PullPush archive; used when Arctic Shift fails. True when items were stored."""
        try:
            resp = await fetch_with_policy(
                self.svc.client, PULLPUSH_URL,
                params={"subreddit": subreddit, "size": 25, "sort": "desc",
                        "sort_type": "created_utc", "after": now - 3 * 86400},
                headers={"User-Agent": self.svc.cfg.reddit_user_agent, "Accept": "application/json"},
                rate_key=RATE_KEY, on_attempt=self.count_request, retries=0, timeout=20.0,
            )
            payload = resp.json()
        except FetchError as exc:
            log.info("PullPush fallback failed for r/%s: %s", subreddit, exc)
            return False
        except ValueError as exc:
            log.info("PullPush fallback returned invalid JSON for r/%s: %s", subreddit, exc)
            return False
        items = parse_archive_posts(payload if isinstance(payload, dict) else {})
        if not items:
            return False
        ingest_result = await asyncio.to_thread(self.svc.ingestor.ingest, items)
        self.status.items_total += ingest_result.new
        self.mark(True)
        self.status.note = ""
        await asyncio.to_thread(self._touch, src["id"])
        log.info("Reddit r/%s via PullPush fallback: fetched=%d new=%d updated=%d",
                 subreddit, len(items), ingest_result.new, ingest_result.updated)
        return True

    async def _rss_fallback(self, src, subreddit: str, now: int) -> bool:
        """Use Reddit's public hot RSS when the archive API fails. True when items were stored."""
        try:
            resp = await fetch_with_policy(
                self.svc.client, HOT_RSS_URL.format(subreddit=subreddit),
                params={"limit": "25"},
                headers={"User-Agent": self.svc.cfg.reddit_user_agent, "Accept": "application/atom+xml"},
                rate_key=RATE_KEY, on_attempt=self.count_request, retries=0, timeout=20.0,
            )
        except FetchError as exc:
            log.info("Reddit hot RSS fallback failed for r/%s: %s", subreddit, exc)
            return False
        items = parse_hot_rss(resp.text, subreddit)
        if not items:
            return False
        ingest_result = await asyncio.to_thread(self.svc.ingestor.ingest, items)
        self.status.items_total += ingest_result.new
        self.mark(True)
        self.status.note = ""
        await asyncio.to_thread(self._touch, src["id"])
        log.info("Reddit r/%s via hot RSS fallback: fetched=%d new=%d updated=%d",
                 subreddit, len(items), ingest_result.new, ingest_result.updated)
        return True

    def _touch(self, source_id: int) -> None:
        self.svc.db.execute(
            "UPDATE sources SET last_polled=? WHERE id=?", (int(time.time()), source_id)
        )
