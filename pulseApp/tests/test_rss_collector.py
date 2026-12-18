from __future__ import annotations

from email.utils import formatdate

from app.collectors.rss import parse_feed
from app.models import RawItem, canonicalize_url
from tests.conftest import NOW


def source(source_id=1, slug="test", lang="ka", rights="excerpt"):
    return {
        "id": source_id,
        "slug": slug,
        "name": f"Source {slug}",
        "feed_url": "https://example.com/feed/",
        "lang": lang,
        "rights": rights,
        "interval_s": 900,
    }


def test_canonicalize_url_removes_tracking_and_normalizes_host():
    assert canonicalize_url("https://www.Example.com/story/?utm_source=rss&b=2&a=1#top") == (
        "https://example.com/story?a=1&b=2"
    )


def test_parse_feed_extracts_atom_rss_fields_language_and_image():
    xml = f"""<?xml version="1.0"?>
    <rss xmlns:content="http://purl.org/rss/1.0/modules/content/">
      <channel><item>
        <title>ქართული ამბავი დღეს თბილისში</title>
        <link>https://example.com/story/123?utm_source=feed</link>
        <guid>story-123</guid>
        <pubDate>{formatdate(NOW - 3600, usegmt=True)}</pubDate>
        <content:encoded><![CDATA[<p>ქართული ტექსტი მნიშვნელოვანი ამბავია.</p><img src="/images/story.jpg">]]></content:encoded>
      </item></channel>
    </rss>"""
    items = parse_feed(xml, source(), now=NOW)
    assert len(items) == 1
    item = items[0]
    assert item.source_id == 1
    assert item.source_lang == "ka"
    assert item.lang == "ka"
    assert item.canonical_url == "https://example.com/story/123"
    assert item.thumb_url == "https://example.com/images/story.jpg"
    assert "ქართული ტექსტი" in item.body
    assert item.external_id.startswith("test:")


def test_parse_feed_ignores_old_feed_entries_and_invalid_urls():
    xml = f"""<rss><channel>
      <item><title>Old item</title><link>https://example.com/old</link>
        <guid>old</guid><pubDate>Wed, 01 Jan 2023 10:00:00 GMT</pubDate></item>
      <item><title>Bad link</title><link>javascript:alert(1)</link>
        <guid>bad</guid><pubDate>{formatdate(NOW - 60, usegmt=True)}</pubDate></item>
      <item><title>Fresh English story</title><link>https://example.com/new</link>
        <guid>new</guid><pubDate>{formatdate(NOW - 60, usegmt=True)}</pubDate>
        <description><![CDATA[<p>English story with enough words for language detection.</p>]]></description></item>
    </channel></rss>"""
    items = parse_feed(xml, source(lang="ka"), now=NOW)
    assert len(items) == 1
    assert items[0].lang == "en"
    assert items[0].source_lang == "ka"


def test_rss_ingest_clips_excerpt_and_clusters_different_sources(stack):
    db, ing = stack["db"], stack["ingestor"]
    ids = []
    for slug, lang in (("publisher-ka", "ka"), ("publisher-en", "en")):
        db.execute(
            "INSERT INTO sources(platform,external_id,kind,poll_interval_s,slug,name,feed_url,lang,reliability,rights) "
            "VALUES('rss',?,'feed',900,?,?,?, ?,0.9,'excerpt')",
            (slug, slug, slug, f"https://{slug}.example/feed", lang),
        )
        ids.append(db.one("SELECT id FROM sources WHERE slug=?", (slug,))["id"])

    canonical = "https://shared.example/story/1?utm_campaign=one"
    body = "A long article body. " * 100
    first = RawItem(
        platform="rss", external_id="publisher-ka:1", url=canonical, canonical_url=canonical,
        type="post", published_at=NOW - 600, title="ქართული სათაური ახალი ამბები",
        body=body, lang="ka", source_id=ids[0], source_lang="ka", venue="publisher-ka",
    )
    second = RawItem(
        platform="rss", external_id="publisher-en:1", url="https://shared.example/story/1",
        canonical_url="https://shared.example/story/1", type="post", published_at=NOW - 500,
        title="English title for the same news story", body=body, lang="en",
        source_id=ids[1], source_lang="en", venue="publisher-en",
    )
    ing.ingest([first], now=NOW)
    ing.ingest([second], now=NOW + 1)
    rows = db.query("SELECT * FROM items WHERE source_id IN (?,?) ORDER BY id", ids)
    assert len(rows) == 2
    assert rows[0]["cluster_id"] == rows[1]["cluster_id"]
    assert rows[0]["cluster_id"] is not None
    assert rows[0]["dup_of"] is None and rows[1]["dup_of"] is None
    assert len(rows[0]["body"]) == 600
    assert len(rows[1]["body"]) == 600
    assert rows[1]["lang_detected"] == "en"


def test_rss_same_source_similar_item_uses_dup_of_not_new_cluster(stack):
    db, ing = stack["db"], stack["ingestor"]
    db.execute(
        "INSERT INTO sources(platform,external_id,kind,poll_interval_s,slug,name,feed_url,lang,rights) "
        "VALUES('rss','one','feed',900,'one','One','https://one.example/feed','en','excerpt')"
    )
    source_id = db.one("SELECT id FROM sources WHERE slug='one'")["id"]
    title = "Scientists discover a remarkable new species near the Pacific ocean"
    for n in (1, 2):
        ing.ingest([RawItem(
            platform="rss", external_id=f"one:{n}", url=f"https://one.example/{n}",
            type="post", published_at=NOW - 300, title=title, body="Scientists report this important discovery today.",
            source_id=source_id, source_lang="en", lang="en",
        )], now=NOW + n)
    rows = db.query("SELECT id, dup_of, cluster_id FROM items WHERE source_id=?", (source_id,))
    assert len(rows) == 2
    assert rows[0]["dup_of"] is None
    assert rows[1]["dup_of"] == rows[0]["id"]
    assert rows[1]["cluster_id"] is None



def test_multilingual_ranker_returns_one_cluster_card_for_multiple_publishers(stack):
    db, ing, ranker = stack["db"], stack["ingestor"], stack["ranker"]
    source_ids = []
    for slug, lang in (("source-a", "ka"), ("source-b", "en")):
        db.execute(
            "INSERT INTO sources(platform,external_id,kind,poll_interval_s,slug,name,feed_url,lang,reliability,rights) "
            "VALUES('rss',?,'feed',900,?,?,?, ?,0.9,'excerpt')",
            (slug, slug, slug, f"https://{slug}.example/feed", lang),
        )
        source_ids.append(db.one("SELECT id FROM sources WHERE slug=?", (slug,))["id"])
    ing.ingest([RawItem(
        platform="rss", external_id="source-a:1", url="https://shared.example/cluster/1",
        canonical_url="https://shared.example/cluster/1", type="post", published_at=NOW - 3600,
        title="ქართული სათაური მნიშვნელოვანი ამბავი", body="ქართული ტექსტი ამბის შესახებ.",
        source_id=source_ids[0], source_lang="ka", lang="ka", venue="Source A", genre="news",
    )], now=NOW)
    ing.ingest([RawItem(
        platform="rss", external_id="source-b:1", url="https://shared.example/cluster/1?utm_source=b",
        canonical_url="https://shared.example/cluster/1", type="post", published_at=NOW - 1800,
        title="English headline for the same developing story", body="English summary of the same story.",
        source_id=source_ids[1], source_lang="en", lang="en", venue="Source B", genre="news",
    )], now=NOW)
    boards = ranker.run_multilingual_once(now=NOW)
    assert len(boards.hot) == 1
    assert len(boards.latest) == 1
    card = boards.hot[0]
    assert card["source_count"] == 2
    assert len(card["sources"]) == 2
    assert card["cluster_id"] is not None
    assert card["score"] > 0
