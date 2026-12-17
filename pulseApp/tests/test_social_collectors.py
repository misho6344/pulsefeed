"""Instagram და X კოლექტორები: პარსერები fixture-ებით, ფოლბექი mock-transport-ით (ქსელი არ არის)."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.collectors import instagram as ig
from app.collectors import x as xc
from app.collectors.social import extract_balanced, passes_filters
from app.config import load_config
from app.hub import parse_platforms
from app.models import RawItem

BLOCKED = ("nsfw", "porn", "xxx", "onlyfans", "gore")

EDGES = [
    {"node": {"shortcode": "AAA", "display_url": "https://i.example/1.jpg", "is_video": False,
              "edge_liked_by": {"count": 42}, "edge_media_to_comment": {"count": 3},
              "edge_media_to_caption": {"edges": [{"node": {"text": "first #tag"}}]},
              "taken_at_timestamp": 1765900000}},
    {"node": {"shortcode": "BBB", "display_url": "https://i.example/2.jpg", "is_video": True,
              "video_view_count": 900, "edge_liked_by": {"count": 5},
              "edge_media_to_caption": {"edges": [{"node": {"text": 'video "quoted" } brace'}}]},
              "taken_at_timestamp": 1765900100}},
    {"node": {"shortcode": "NOTHUMB", "display_url": None,
              "edge_media_to_caption": {"edges": [{"node": {"text": "no thumb"}}]}, "taken_at_timestamp": 1765900200}},
    {"node": {"shortcode": "NSFW1", "display_url": "https://i.example/3.jpg",
              "edge_media_to_caption": {"edges": [{"node": {"text": "some nsfw stuff"}}]}, "taken_at_timestamp": 1765900300}},
]
PROFILE_HTML = (
    '<html><script>window.__d={"data":{"user":{"edge_owner_to_timeline_media":'
    f'{{"count":4,"edges":{json.dumps(EDGES)}}}}}}}</script></html>'
)
JSON_BODY = json.dumps({"data": {"user": {"edge_owner_to_timeline_media": {"edges": EDGES}}}})

TWEETS = {"props": {"pageProps": {"timeline": {"entries": [
    {"content": {"tweet": {"id_str": "111", "full_text": "hi <b>there</b>", "created_at": "Thu Dec 17 10:00:00 +0000 2026",
                           "favorite_count": 7, "user": {"screen_name": "acc", "name": "Acc"},
                           "mediaDetails": [{"type": "photo", "media_url_https": "https://m.example/1.jpg"}]}}},
    {"content": {"tweet": {"id_str": "222", "text": "text only", "created_at": "Thu Dec 17 11:00:00 +0000 2026",
                           "user": {"screen_name": "acc"}}}},
    {"content": {}},
]}}}}
TIMELINE_HTML = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(TWEETS)}</script></html>'


# ---------- დამხმარეები
def test_extract_balanced_respects_strings_and_escapes():
    assert extract_balanced('x={"a":"}{\\"}"}', 0, "{") == {"a": '}{"}'}
    assert extract_balanced("no json here", 0, "{") is None


def test_filters_drop_empty_title_missing_thumb_and_blocked_words():
    assert passes_filters("hello", "body", "https://t", BLOCKED)
    assert not passes_filters("   ", "", "https://t", BLOCKED)
    assert not passes_filters("hello", "", None, BLOCKED)
    assert not passes_filters("Some NSFW", "", "https://t", BLOCKED)


# ---------- Instagram
def test_instagram_html_parses_and_filters():
    items = ig.parse_profile_html(PROFILE_HTML, "someone", BLOCKED)
    ids = [i.external_id for i in items]
    assert ids == ["AAA", "BBB"]                      # NOTHUMB და NSFW1 გამოვიდა
    a, b = items
    assert a.type == "photo" and a.likes == 42 and a.comments == 3 and a.published_at == 1765900000
    assert b.type == "video" and b.views == 900
    assert b.body == 'video "quoted" } brace'
    assert a.url == "https://www.instagram.com/p/AAA/"


def test_instagram_json_api_parses_same_shape():
    items = ig.parse_json_api(JSON_BODY, "someone", BLOCKED)
    assert [i.external_id for i in items] == ["AAA", "BBB"]


def test_instagram_html_missing_marker_returns_empty():
    assert ig.parse_profile_html("<html>nothing</html>", "x", BLOCKED) == []


def test_instagram_falls_back_to_html_when_json_is_rate_limited():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "web_profile_info" in str(request.url):
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, text=PROFILE_HTML)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await ig.fetch_profile(client, "someone", BLOCKED)

    items = asyncio.run(run())
    assert [i.external_id for i in items] == ["AAA", "BBB"]
    assert "web_profile_info" in calls[0]
    assert calls[-1].startswith("https://www.instagram.com/someone")


def test_instagram_forbidden_html_raises_fetch_error():
    from app.http import FetchError

    def handler(request):
        return httpx.Response(403, text="nope")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await ig.fetch_profile(client, "someone", BLOCKED)

    with pytest.raises(FetchError):
        asyncio.run(run())


# ---------- X
def test_x_timeline_parses_media_and_drops_text_only():
    items = xc.parse_timeline_html(TIMELINE_HTML, "acc", BLOCKED)
    assert [i.external_id for i in items] == ["111"]   # 222 არ აქვს thumbnail → გამოვიდა
    t = items[0]
    assert t.type == "photo" and t.likes == 7 and t.author == "Acc"
    assert t.url == "https://x.com/acc/status/111"
    assert t.body == "hi there"                        # HTML ტეგები მოიხსნა
    assert t.published_at == 1797501600                # 2026-12-17 10:00:00 UTC


def test_x_missing_next_data_returns_empty():
    assert xc.parse_timeline_html("<html></html>", "acc", BLOCKED) == []


# ---------- კონფიგურაცია და ალიასები
def test_config_reads_social_accounts_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("INSTAGRAM_ACCOUNTS", "alpha, beta")
    monkeypatch.setenv("X_ACCOUNTS", "gamma")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "c.db"))
    cfg = load_config()
    assert cfg.instagram_accounts == ("alpha", "beta")
    assert cfg.x_accounts == ("gamma",)
    assert "nsfw" in cfg.social_blocked_words


def test_social_platforms_have_aliases():
    assert parse_platforms("ig,tw") == {"instagram", "x"}
    assert parse_platforms("instagram,reddit") == {"instagram", "reddit"}


# ---------- ბოლოდან ბოლომდე ingest-ით
def test_social_items_are_ingested_and_deduplicated(stack):
    items = ig.parse_profile_html(PROFILE_HTML, "someone", BLOCKED) + xc.parse_timeline_html(TIMELINE_HTML, "acc", BLOCKED)
    first = stack["ingestor"].ingest(items, now=1_800_000_000)
    assert first.new == 3
    again = stack["ingestor"].ingest(items, now=1_800_000_000)
    assert again.new == 0
    rows = stack["db"].query("SELECT platform, external_id FROM items ORDER BY platform, external_id")
    assert [(r["platform"], r["external_id"]) for r in rows] == [("instagram", "AAA"), ("instagram", "BBB"), ("x", "111")]
