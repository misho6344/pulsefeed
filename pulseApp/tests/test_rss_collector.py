from __future__ import annotations

from email.utils import formatdate

from app.collectors.rss import parse_feed
from app.models import RawItem, canonicalize_url
from app.config import Config
from app.services import Services
from app.embeddings import cosine_similarity, merge_story_clusters
from app.genres import genre_for_rss
from tests.conftest import NOW, add_item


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


def test_parse_feed_recovers_malformed_xml_from_publisher():
    xml = f"""<rss><channel>
      <item><title>ქართული სიახლე დღეს</title>
        <link>https://example.com/recovered</link><guid>recovered-1</guid>
        <pubDate>{formatdate(NOW - 120, usegmt=True)}</pubDate>
        <description><![CDATA[<p>ქართული ტექსტი აღდგენილი RSS ჩანაწერიდან.</p>]]></description>
      </item>
    </channe></rss>"""
    items = parse_feed(xml, source(), now=NOW)
    assert len(items) == 1
    assert items[0].url == "https://example.com/recovered"
    assert "აღდგენილი RSS" in items[0].body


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
    assert db.one("SELECT COUNT(*) c FROM embedding_queue WHERE item_id IN (?,?)", (rows[0]["id"], rows[1]["id"]))["c"] == 2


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
    assert rows[1]["cluster_id"] == rows[0]["cluster_id"]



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



def test_source_registry_loads_outside_social_seed_sources(tmp_path):
    svc = Services(Config(db_path=str(tmp_path / "registry.db"), reddit_sources=("a/hot",), yt_regions=("US",)))
    try:
        # Legacy source seeding remains limited to the existing social collectors.
        assert svc.db.one("SELECT COUNT(*) c FROM sources WHERE active=1")["c"] == 2
        svc.load_source_registry()
        assert svc.db.one("SELECT COUNT(*) c FROM sources WHERE platform='rss' AND active=1")["c"] == 21
        langs = {row["lang"] for row in svc.db.query(
            "SELECT DISTINCT lang FROM sources WHERE platform='rss' AND active=1"
        )}
        assert langs == {"ka", "ru", "en"}
        assert svc.db.one(
            "SELECT COUNT(*) c FROM sources WHERE platform='rss' AND active=1 AND rights='excerpt'"
        )["c"] == 21
        svc.seed_sources()
        assert svc.db.one("SELECT COUNT(*) c FROM sources WHERE platform='rss' AND active=1")["c"] == 21
    finally:
        svc.db.close()


def test_multilingual_day_board_is_top_of_last_24_hours_and_latest_is_chronological(stack):
    db, ranker = stack["db"], stack["ranker"]
    old = add_item(db, "rss", "older-than-day", published=NOW - 30 * 3600, itype="post")
    first = add_item(db, "rss", "day-first", published=NOW - 8 * 3600, itype="post")
    newest = add_item(db, "rss", "day-newest", published=NOW - 2 * 3600, itype="post")

    boards = ranker.run_multilingual_once(now=NOW)

    assert {item["id"] for item in boards.day} == {first, newest}
    assert old not in {item["id"] for item in boards.day}
    assert [item["id"] for item in boards.latest] == [newest, first, old]
    assert boards.day[0]["score"] >= boards.day[1]["score"]


def test_rss_items_and_fetch_logs_have_separate_retention(stack):
    db = stack["db"]
    db.execute(
        "INSERT INTO sources(platform,external_id,kind,poll_interval_s,slug,name,feed_url,lang,rights) "
        "VALUES('rss','retention','feed',900,'retention','Retention','https://retention.example/feed','en','excerpt')"
    )
    source_id = db.one("SELECT id FROM sources WHERE slug='retention'")["id"]
    cluster = db.execute(
        "INSERT INTO clusters(created_at,updated_at,title,summary,canonical_url,last_seen_at) "
        "VALUES(?,?,?,?,?,?)",
        (NOW - 20 * 86400, NOW - 20 * 86400, "Old cluster", "Summary", "https://retention.example/story", NOW - 8 * 86400),
    ).lastrowid
    item = db.execute(
        "INSERT INTO items(source_id,cluster_id,platform,external_id,url,canonical_url,type,title,body,published_at,first_seen_at,fetched_at) "
        "VALUES(?,?,'rss','retention:1','https://retention.example/story','https://retention.example/story',"
        "'post','Old item','Old body',?,?,?)",
        (source_id, cluster, NOW - 8 * 86400, NOW - 8 * 86400, NOW - 8 * 86400),
    ).lastrowid
    db.execute(
        "INSERT INTO fetch_log(source_id,started_at,finished_at,status) VALUES(?,?,?,'ok')",
        (source_id, NOW - 31 * 86400, NOW - 31 * 86400),
    )
    from app.services import Services
    from app.hub import Hub
    # Reuse the fixture database without opening or mutating another DB connection.
    maintenance = Services.__new__(Services)
    maintenance.cfg = stack["cfg"]
    maintenance.db = db
    maintenance.index = stack["index"]
    maintenance.hub = Hub()
    result = maintenance.maintenance_sync(now=NOW)
    assert result["items_deleted"] == 1
    assert result["fetch_logs_deleted"] == 1
    assert db.one("SELECT COUNT(*) c FROM clusters WHERE id=?", (cluster,))["c"] == 1
    assert db.one("SELECT primary_item_id FROM clusters WHERE id=?", (cluster,))["primary_item_id"] is None



def test_legacy_civilge_items_are_not_ranked_as_x(stack):
    db, ranker = stack["db"], stack["ranker"]
    db.execute(
        "INSERT INTO items(platform,external_id,url,canonical_url,venue,type,title,body,lang,published_at,first_seen_at) "
        "VALUES('x','civilge:legacy','https://x.com/CivilGe/status/1','https://civil.ge/archives/1',"
        "'Civil.ge RSS','post','Civil.ge headline','Civil.ge excerpt text','en',?,?)",
        (NOW - 300, NOW - 300),
    )
    db.execute(
        "INSERT INTO items(platform,external_id,url,venue,type,title,body,lang,published_at,first_seen_at) "
        "VALUES('x','tweet-1','https://x.com/user/status/2','X','post','X headline','X post body','en',?,?)",
        (NOW - 200, NOW - 200),
    )
    boards = ranker.run_multilingual_once(now=NOW)
    civilge = next(item for item in boards.hot if item["title"] == "Civil.ge headline")
    xpost = next(item for item in boards.hot if item["title"] == "X headline")
    assert civilge["platform"] == "rss"
    assert civilge["source_name"] == "Civil.ge"
    assert civilge["url"] == "https://civil.ge/archives/1"
    assert xpost["platform"] == "x"



def test_multilingual_embedding_cosine_and_cluster_merge(stack):
    db, ing = stack["db"], stack["ingestor"]
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0
    ids = []
    for slug, lang in (("embed-ka", "ka"), ("embed-en", "en")):
        db.execute(
            "INSERT INTO sources(platform,external_id,kind,poll_interval_s,slug,name,feed_url,lang,rights) "
            "VALUES('rss',?,'feed',900,?,?,?,?,'excerpt')",
            (slug, slug, slug, f"https://{slug}.example/feed", lang),
        )
        ids.append(db.one("SELECT id FROM sources WHERE slug=?", (slug,))["id"])
    item_ids = []
    for slug, source_id, lang in (("embed-ka", ids[0], "ka"), ("embed-en", ids[1], "en")):
        ing.ingest([RawItem(
            platform="rss", external_id=f"{slug}:1", url=f"https://{slug}.example/story",
            type="post", published_at=NOW - 300, title=f"{slug} multilingual story",
            body="Short source excerpt.", source_id=source_id, source_lang=lang, lang=lang,
        )], now=NOW)
        item_ids.append(db.one("SELECT id FROM items WHERE external_id=?", (f"{slug}:1",))["id"])
    before = db.query("SELECT cluster_id FROM items WHERE id IN (?,?)", item_ids)
    assert before[0]["cluster_id"] != before[1]["cluster_id"]
    target = merge_story_clusters(db, item_ids[1], item_ids[0], now=NOW)
    after = db.query("SELECT cluster_id FROM items WHERE id IN (?,?)", item_ids)
    assert target is not None
    assert after[0]["cluster_id"] == after[1]["cluster_id"] == target
    assert db.one("SELECT source_count FROM clusters WHERE id=?", (target,))["source_count"] == 2



def test_cluster_language_filter_matches_every_publisher_language():
    from app.hub import Hub
    hub = Hub()
    card = {
        "id": 1, "platform": "rss", "type": "post", "lang": "en", "genre": "news",
        "sources": [
            {"name": "Georgian publisher", "lang": "ka", "url": "https://ka.example/story"},
            {"name": "English publisher", "lang": "en", "url": "https://en.example/story"},
        ],
    }
    hub.publish([card], [], False, [card])
    assert hub.filtered("latest", None, None, "ka")
    assert hub.filtered("latest", None, None, "en")
    facets = hub.facets("latest", None, None, None, None)
    assert facets["lang"]["ka"] == 1
    assert facets["lang"]["en"] == 1



def test_rss_topic_classifier_supports_georgian_and_other_languages():
    assert genre_for_rss("AI technology startup", "") == "tech"
    assert genre_for_rss("ეკონომიკის ზრდა და ბიზნესი", "") == "business"
    assert genre_for_rss("Научное исследование", "") == "science"
    assert genre_for_rss("Football championship", "") == "sports"
    assert genre_for_rss("სკოლებისა და უნივერსიტეტების ახალი სასწავლო პროგრამა", "") == "education"
    assert genre_for_rss("ჯანდაცვის სისტემის ახალი ამბები", "") == "lifestyle"
    assert genre_for_rss("რაგბის ჩემპიონატის ფინალი", "") == "sports"
    assert genre_for_rss("თბილისში ახალი მუსიკალური კონცერტი გაიმართება", "") == "music"
    assert genre_for_rss("General political headline", "") == "news"
