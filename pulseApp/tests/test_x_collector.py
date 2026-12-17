from datetime import datetime, timezone
import asyncio

from app.collectors.x import collect, parse_rss_items

NOW = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)


def _item(tweet_id, date, text="Civil Georgia public update"):
    return f"""
    <item>
      <title>{text}</title>
      <link>https://x.com/CivilGe/status/{tweet_id}</link>
      <description><![CDATA[{text} https://civil.ge/archives/12345]]></description>
      <pubDate>{date}</pubDate>
    </item>"""


def _rss(*items):
    return "<rss version='2.0'><channel>" + "".join(items) + "</channel></rss>"


def test_rss_parser_discards_old_pinned_post_and_keeps_today_posts_sorted():
    xml = _rss(
        _item("oldpinned", "Tue, 14 Jan 2025 08:00:00 +0000", "Pinned old update"),
        _item("today1", "Thu, 17 Dec 2026 15:28:00 +0000", "Today's dog law story"),
        _item("today2", "Thu, 17 Dec 2026 19:10:00 +0000", "Latest Civil Georgia update"),
    )
    items = parse_rss_items(xml, "CivilGe", max_age_days=30, now=NOW)
    assert [item.external_id for item in items] == ["today2", "today1"]
    assert all(item.published_at >= int((NOW.timestamp() - 30 * 86400)) for item in items)
    assert items[0].canonical_url == "https://civil.ge/archives/12345"


def test_rss_parser_skips_missing_and_future_dates():
    xml = _rss(
        _item("missing", "", "Missing date story"),
        _item("future", "Fri, 18 Dec 2026 01:00:00 +0000", "Future story"),
        _item("recent", "Thu, 17 Dec 2026 15:28:00 +0000", "Current story"),
    )
    items = parse_rss_items(xml, "CivilGe", max_age_days=30, now=NOW)
    assert [item.external_id for item in items] == ["recent"]


def test_collect_continues_when_one_account_source_fails():
    async def fetch_one(handle):
        if handle == "Broken":
            raise RuntimeError("HTTP 500")
        return {
            "posts": [handle],
            "fetched": 1,
            "newest": NOW,
            "stale": False,
            "source_url": "https://twiiit.com/Working/rss",
        }

    posts, health = asyncio.run(collect(["Broken", "Working"], fetch_one))
    assert posts == ["Working"]
    assert health[0]["ok"] is False and "500" in health[0]["error"]
    assert health[1]["ok"] is True and health[1]["fetched"] == 1
