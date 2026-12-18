from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


@dataclass
class RawItem:
    """კოლექტორის გამოსავალი — ერთიანი ფორმა ყველა პლატფორმისთვის."""
    platform: str
    external_id: str
    url: str
    type: str
    published_at: int
    title: str | None = None
    body: str | None = None
    author: str | None = None
    author_url: str | None = None
    venue: str | None = None
    lang: str | None = None
    genre: str | None = None
    thumb_url: str | None = None
    embed_url: str | None = None
    hls_url: str | None = None
    canonical_url: str | None = None
    is_nsfw: bool = False
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    source_id: int | None = None
    source_lang: str | None = None


def safe_url(u: str | None) -> str | None:
    """მხოლოდ http(s). javascript:, data: და სხვა სქემები ითიშება."""
    if not u or not isinstance(u, str):
        return None
    u = u.strip()
    if len(u) > 2048:
        return None
    try:
        parts = urlsplit(u)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return u


_GEORGIAN = re.compile(r"[\u10A0-\u10FF\u1C90-\u1CBF]")
_CYRILLIC = re.compile(r"[\u0400-\u04FF]")
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_HANGUL = re.compile(r"[\uAC00-\uD7AF]")
_KANA = re.compile(r"[\u3040-\u30FF]")
_HAN = re.compile(r"[\u4E00-\u9FFF]")
_LATIN = re.compile(r"[A-Za-z]")


def guess_lang(text: str | None) -> str | None:
    """უხეში ევრისტიკა დამწერლობით."""
    if not text:
        return None
    counts = {
        "ka": len(_GEORGIAN.findall(text)), "ru": len(_CYRILLIC.findall(text)),
        "ar": len(_ARABIC.findall(text)), "hi": len(_DEVANAGARI.findall(text)),
        "ko": len(_HANGUL.findall(text)), "ja": len(_KANA.findall(text)),
        "zh": len(_HAN.findall(text)), "en": len(_LATIN.findall(text)),
    }
    if counts["ja"]:
        counts["zh"] = 0
    lang, n = max(counts.items(), key=lambda kv: kv[1])
    return lang if n >= 3 else None


def guess_content_lang(title: str | None, body: str | None = None) -> str | None:
    """Detect language from title/body separately so long English text cannot hide Georgian."""
    title_lang = guess_lang(title)
    body_lang = guess_lang(body)
    # Georgian in either meaningful content field is enough to classify a mixed-language post.
    if title_lang == "ka" or body_lang == "ka":
        return "ka"
    return title_lang or body_lang or guess_lang(f"{title or ''} {body or ''}")


_TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source"}


def canonicalize_url(u: str | None) -> str | None:
    """Canonical URL for story-level matching; safe_url remains the security validator."""
    u = safe_url(u)
    if not u:
        return None
    try:
        parts = urlsplit(u)
        host = (parts.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        port = parts.port
        netloc = host
        if port and not ((parts.scheme == "http" and port == 80) or (parts.scheme == "https" and port == 443)):
            netloc = f"{host}:{port}"
        query = [
            (key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_PARAMS
        ]
        query.sort()
        path = parts.path or "/"
        if path != "/":
            path = path.rstrip("/")
        return urlunsplit((parts.scheme.lower(), netloc, path, urlencode(query, doseq=True), ""))
    except ValueError:
        return None
