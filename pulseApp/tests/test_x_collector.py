"""X-ის ბოლო 30 დღის ფილტრის რეგრესიული ტესტები."""
import json
from datetime import datetime, timezone

from app.collectors.x import parse_timeline_html


def _x_date(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%a %b %d %H:%M:%S +0000 %Y")


def _html(tweets: list[dict]) -> str:
    entries = [{"content": {"tweet": tweet}} for tweet in tweets]
    payload = {"props": {"pageProps": {"timeline": {"entries": entries}}}}
    return '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(payload) + "</script>"


def _tweet(tweet_id: str, created_at: str, text: str = "Recent public update") -> dict:
    return {
        "id_str": tweet_id,
        "created_at": created_at,
        "full_text": text,
        "favorite_count": 12,
        "user": {"screen_name": "CivilGe", "name": "Civil Georgia"},
        "mediaDetails": [{"type": "photo", "media_url_https": "https://pbs.twimg.com/media/example.jpg"}],
    }


def test_x_parser_keeps_only_last_configured_days():
    now = 1_800_000_000
    html = _html([
        _tweet("recent001", _x_date(now - 3 * 86400)),
        _tweet("boundary1", _x_date(now - 30 * 86400)),
        _tweet("old000001", _x_date(now - 31 * 86400)),
        _tweet("future001", _x_date(now + 3600)),
    ])

    items = parse_timeline_html(html, "CivilGe", max_age_days=30, now=now)

    assert {item.external_id for item in items} == {"recent001", "boundary1"}


def test_x_parser_respects_configured_window_and_skips_missing_dates():
    now = 1_800_000_000
    recent = _tweet("recent002", _x_date(now - 10 * 86400))
    old = _tweet("old000002", _x_date(now - 20 * 86400))
    missing = _tweet("missing01", "")
    html = _html([recent, old, missing])

    items = parse_timeline_html(html, "CivilGe", max_age_days=14, now=now)

    assert [item.external_id for item in items] == ["recent002"]
