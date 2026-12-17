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
        _item("10001", "Tue, 14 Jan 2025 08:00:00 +0000", "Pinned old update"),
        _item("10002", "Thu, 17 Dec 2026 15:28:00 +0000", "Today's dog law story"),
        _item("10003", "Thu, 17 Dec 2026 19:10:00 +0000", "Latest Civil Georgia update"),
    )
    items = parse_rss_items(xml, "CivilGe", max_age_days=30, now=NOW)
    assert [item.external_id for item in items] == ["10003", "10002"]
    assert all(item.published_at >= int((NOW.timestamp() - 30 * 86400)) for item in items)
    assert items[0].canonical_url == "https://civil.ge/archives/12345"


def test_rss_parser_extracts_photo_from_media_content_and_html_description():
    xml = """<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
    <channel>
      <item>
        <title>Photo attached update</title>
        <link>https://x.com/CivilGe/status/41001</link>
        <description><![CDATA[<p>Photo attached</p><img src="https://pbs.twimg.com/media/AbCdEf.jpg?format=jpg&name=large"/>]]></description>
        <pubDate>Thu, 17 Dec 2026 19:10:00 +0000</pubDate>
      </item>
      <item>
        <title>Second photo update</title>
        <link>https://x.com/CivilGe/status/41002</link>
        <description>Second photo update</description>
        <pubDate>Thu, 17 Dec 2026 19:00:00 +0000</pubDate>
        <media:content url="https://pbs.twimg.com/media/ZyXwVu.jpg" medium="image"/>
      </item>
    </channel></rss>"""
    items = parse_rss_items(xml, "CivilGe", max_age_days=30, now=NOW)
    by_id = {item.external_id: item for item in items}
    assert by_id["41001"].thumb_url == "https://pbs.twimg.com/media/AbCdEf.jpg?format=jpg&name=large"
    assert by_id["41001"].type == "photo"
    assert by_id["41002"].thumb_url == "https://pbs.twimg.com/media/ZyXwVu.jpg"
    assert by_id["41002"].type == "photo"


def test_hydrate_metrics_recovers_x_photo_thumbnail(monkeypatch):
    from app.collectors import x as xc
    from app.models import RawItem

    item = RawItem(platform="x", external_id="41003", url="https://x.com/a/status/41003",
                   type="post", published_at=int(NOW.timestamp()))
    class Response:
        def json(self):
            return {"favorite_count": 5, "photos": [
                {"url": "https://pbs.twimg.com/media/Photo123.jpg?name=small"}
            ]}
    async def fake_fetch(*args, **kwargs):
        return Response()
    monkeypatch.setattr(xc, "fetch_with_policy", fake_fetch)
    assert asyncio.run(xc.hydrate_metrics(None, [item])) == 1
    assert item.thumb_url == "https://pbs.twimg.com/media/Photo123.jpg?name=small"
    assert item.type == "photo"


def test_rss_parser_skips_missing_and_future_dates():
    xml = _rss(
        _item("10004", "", "Missing date story"),
        _item("10005", "Fri, 18 Dec 2026 01:00:00 +0000", "Future story"),
        _item("10006", "Thu, 17 Dec 2026 15:28:00 +0000", "Current story"),
    )
    items = parse_rss_items(xml, "CivilGe", max_age_days=30, now=NOW)
    assert [item.external_id for item in items] == ["10006"]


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


def test_fetch_posts_skips_http_500_source_and_uses_freshest_rss(monkeypatch):
    from app.collectors import x as xc

    old_feed = _rss(_item("20001", "Sat, 12 Dec 2026 10:00:00 +0000", "Older mirror update"))
    fresh_feed = _rss(_item("20002", "Thu, 17 Dec 2026 19:10:00 +0000", "Fresh mirror update"))
    calls = []

    class Response:
        headers = {"content-type": "application/rss+xml"}
        def __init__(self, text):
            self.text = text
        def json(self):
            return {"favorite_count": 17, "reply_count": 4, "retweet_count": 3, "views": {"count": "900"}}

    async def fake_fetch(client, url, **kwargs):
        calls.append(url)
        if "twiiit.com" in url:
            raise RuntimeError("HTTP 500")
        if "tweet-result" in url:
            return Response("{}")
        if "shitter.privacy2026.st" in url:
            return Response(old_feed)
        return Response(fresh_feed)

    monkeypatch.setattr(xc, "fetch_with_policy", fake_fetch)
    result = asyncio.run(xc.fetch_posts(None, "CivilGe", max_age_days=30, stale_after_days=3, now=NOW))
    assert result["newest"] == NOW.replace(hour=19, minute=10)
    assert result["source_url"] == "https://nitter.privacydev.net/CivilGe/rss"
    assert result["stale"] is False
    assert result["posts"][0].likes == 17
    assert result["posts"][0].comments == 4
    assert result["posts"][0].shares == 3
    assert result["posts"][0].views == 900
    assert any("tweet-result" in url for url in calls)


def test_metrics_hydration_failure_does_not_remove_rss_post(monkeypatch):
    from app.collectors import x as xc
    from app.models import RawItem

    item = RawItem(platform="x", external_id="123456", url="https://x.com/a/status/123456",
                   type="post", published_at=int(NOW.timestamp()))
    async def failed(*args, **kwargs):
        raise RuntimeError("metrics unavailable")
    monkeypatch.setattr(xc, "fetch_with_policy", failed)
    assert asyncio.run(xc.hydrate_metrics(None, [item])) == 0
    assert item.external_id == "123456"


def test_fetch_posts_reports_oldest_source_timestamp_beyond_final_age_gate(monkeypatch):
    from app.collectors import x as xc

    old_feed = _rss(_item("30001", "Thu, 12 Nov 2026 10:00:00 +0000", "Old mirror story"))
    class Response:
        headers = {"content-type": "application/rss+xml"}
        text = old_feed
    async def fake_fetch(client, url, **kwargs):
        return Response()
    monkeypatch.setattr(xc, "fetch_with_policy", fake_fetch)
    result = asyncio.run(xc.fetch_posts(None, "CivilGe", max_age_days=30, stale_after_days=3, now=NOW))
    assert result["posts"] == []
    assert result["fetched"] == 1
    assert result["newest"] is not None
    assert result["stale"] is True
