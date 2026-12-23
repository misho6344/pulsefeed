from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import RawItem
from tests.conftest import NOW, add_item, add_snap


def populate(svc, n_yt=5, n_rd=5):
    db = svc.db
    for k in range(n_yt):
        i = add_item(db, "youtube", f"y{k}", published=NOW - 3600, author=f"yc{k}", itype="video")
        for s in range(4):
            add_snap(db, i, NOW - 1800 + s * 600, views=1000 * (k + 1) * (s + 1), likes=50 * (s + 1) * (k + 1), comments=5)
    for k in range(n_rd):
        i = add_item(db, "reddit", f"r{k}", published=NOW - 3600, author=f"ru{k}", itype="photo" if k % 2 else "text")
        db.execute("UPDATE items SET lang=? WHERE id=?", ("ka" if k == 0 else "en", i))
        for s in range(4):
            add_snap(db, i, NOW - 1800 + s * 600, likes=20 * (k + 1) * (s + 1), comments=3)
    boards = svc.ranker.run_once(now=NOW)
    svc.hub.publish(boards.hot, boards.day, boards.provisional)


@pytest.fixture
def client(cfg):
    app = create_app(cfg, start_background=False)
    populate(app.state.svc)
    return TestClient(app)


def test_feed_basic(client):
    r = client.get("/api/v1/feed")
    assert r.status_code == 200
    d = r.json()
    assert len(d["items"]) == 10 and d["total"] == 10 and d["next_cursor"] is None and d["provisional"] is False
    assert r.headers["cache-control"] == "public, max-age=5"
    first = d["items"][0]
    for key in ("id", "platform", "type", "url", "title", "stats", "rate", "score", "also", "published_at"):
        assert key in first
    scores = [e["score"] for e in d["items"]]
    assert scores == sorted(scores, reverse=True)


def test_feed_filters(client):
    assert {e["platform"] for e in client.get("/api/v1/feed?platforms=yt").json()["items"]} == {"youtube"}
    assert {e["platform"] for e in client.get("/api/v1/feed?platforms=rd,youtube").json()["items"]} == {"youtube", "reddit"}
    assert client.get("/api/v1/feed?platforms=facebook").json()["items"] == []
    assert {e["type"] for e in client.get("/api/v1/feed?type=photo").json()["items"]} == {"photo"}
    assert [e["lang"] for e in client.get("/api/v1/feed?lang=ka").json()["items"]] == ["ka"]


def test_empty_platform_selection_returns_no_content(client):
    from app.hub import parse_platforms

    assert parse_platforms(None) is None
    assert parse_platforms("") == set()
    response = client.get("/api/v1/feed?platforms=")
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


def test_news_rss_is_included_in_unified_x_filter(client):
    svc = client.app.state.svc
    svc.hub.entries["hot"] = [{
        "id": 987, "platform": "rss", "type": "post", "lang": "ka",
        "sources": [], "genre": "news", "provisional": False,
    }]
    response = client.get("/api/v1/feed?platforms=x")
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [987]
    assert response.json()["facets"]["platform"] == {"x": 1}


def test_civilge_platform_filter_aliases_to_unified_x(client):
    svc = client.app.state.svc
    item_id = add_item(svc.db, "x", "civilge:123", published=NOW - 300, author="Civil Georgia")
    for step in range(4):
        add_snap(svc.db, item_id, NOW - 1800 + step * 600, likes=10 + step)
    boards = svc.ranker.run_once(now=NOW)
    svc.hub.publish(boards.hot, boards.day, boards.provisional)
    response = client.get("/api/v1/feed?platforms=civilge").json()
    assert response["items"]
    assert all(item["platform"] == "x" for item in response["items"])


def test_feed_pagination(client):
    p1 = client.get("/api/v1/feed?limit=4").json()
    assert len(p1["items"]) == 4 and p1["next_cursor"] == "4"
    p2 = client.get("/api/v1/feed?limit=4&cursor=4").json()
    p3 = client.get("/api/v1/feed?limit=4&cursor=8").json()
    ids = [e["id"] for p in (p1, p2, p3) for e in p["items"]]
    assert len(ids) == 10 and len(set(ids)) == 10 and p3["next_cursor"] is None


def test_feed_validation(client):
    assert client.get("/api/v1/feed?board=weekly").status_code == 422
    assert client.get("/api/v1/feed?type=gif").status_code == 422
    assert client.get("/api/v1/feed?cursor=abc").status_code == 422
    assert client.get("/api/v1/feed?cursor=-1").status_code == 422
    assert client.get("/api/v1/feed?limit=0").status_code == 422
    assert client.get("/api/v1/feed?limit=1000").status_code == 422
    assert client.get("/api/v1/feed?cursor=99999").json()["items"] == []


def test_day_board(client):
    d = client.get("/api/v1/feed?board=day").json()
    assert len(d["items"]) == 10


def test_item_endpoint(client):
    some = client.get("/api/v1/feed").json()["items"][0]
    d = client.get(f"/api/v1/item/{some['id']}").json()
    assert d["id"] == some["id"] and len(d["snapshots"]) == 4 and d["title"] == some["title"]
    assert "body" in d
    assert client.get("/api/v1/item/999999").status_code == 404
    assert client.get("/api/v1/item/abc").status_code == 422


def test_healthz_metrics_platforms(client):
    h = client.get("/healthz")
    assert h.status_code == 200 and h.json()["ok"] is True
    assert "pulsefeed_board_size_hot" in client.get("/metrics").text


def test_healthz_head_ready(client):
    response = client.head("/healthz")
    assert response.status_code == 200
    assert response.content == b""
    assert response.headers["cache-control"] == "no-store"


def test_healthz_get_and_head_during_initialization(cfg):
    app = create_app(cfg, start_background=False)
    app.state.ready = False
    client = TestClient(app)

    get_response = client.get("/healthz")
    head_response = client.head("/healthz")

    assert get_response.status_code == 503
    assert get_response.json() == {"ok": False, "status": "initializing"}
    assert get_response.headers["retry-after"] == "10"
    assert get_response.headers["cache-control"] == "no-store"
    assert head_response.status_code == 503
    assert head_response.content == b""
    assert head_response.headers["retry-after"] == "10"
    assert head_response.headers["cache-control"] == "no-store"
    p = client.get("/api/v1/platforms").json()
    assert {x["platform"] for x in p["platforms"]} == {"youtube", "reddit"}
    assert all(x["hot_top20"] >= 1 and "last_fetch_at" in x for x in p["platforms"])
    assert p["ranked_at"] == client.app.state.svc.hub.generated_at and p["rank_interval_s"] == 300


def test_security_headers_and_static(client):
    r = client.get("/")
    assert r.status_code == 200 and "PulseFeed" in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"  # YouTube embed-ს origin სჭირდება
    assert client.get("/api/v1/feed").headers["referrer-policy"] == "no-referrer"
    assert client.get("/app.js").status_code == 200 and client.get("/style.css").status_code == 200
    assert "set-cookie" not in r.headers
    assert client.get("/app.js").headers["cache-control"] == "no-cache"
    assert client.get("/api/v1/feed").headers["cache-control"] == "public, max-age=5"


def test_no_docs_exposed(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_rate_limit(cfg):
    app = create_app(replace(cfg, rate_ip_per_min=5), start_background=False)
    populate(app.state.svc, 1, 1)
    c = TestClient(app)
    codes = [c.get("/api/v1/feed").status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429, 429]
    assert c.get("/healthz").status_code == 200           # ინფრასტრუქტურა ლიმიტს არ ექვემდებარება


def test_empty_feed_is_valid(cfg):
    c = TestClient(create_app(cfg, start_background=False))
    d = c.get("/api/v1/feed").json()
    assert d["items"] == [] and d["next_cursor"] is None


def test_maintenance_retention(cfg):
    app = create_app(cfg, start_background=False)
    svc = app.state.svc
    old = add_item(svc.db, "reddit", "old", published=NOW - 20 * 86400, first_seen=NOW - 20 * 86400)
    new = add_item(svc.db, "reddit", "new", published=NOW - 100, first_seen=NOW - 100)
    add_snap(svc.db, old, NOW - 20 * 86400, likes=1)
    add_snap(svc.db, new, NOW - 8 * 86400, likes=1)
    add_snap(svc.db, new, NOW - 100, likes=2)
    info = svc.maintenance_sync(now=NOW)
    assert info["items_deleted"] == 1
    assert svc.db.one("SELECT COUNT(*) c FROM items")["c"] == 1
    assert svc.db.one("SELECT COUNT(*) c FROM snapshots")["c"] == 1


def test_garbage_collector_removes_orphaned_rows_and_old_quota(cfg):
    app = create_app(cfg, start_background=False)
    svc = app.state.svc
    svc.db.execute(
        "INSERT INTO snapshots(item_id,taken_at,e) VALUES(?,?,?)",
        (999999, NOW, 1.0),
    )
    svc.db.execute(
        "INSERT INTO scores(item_id,last_ts,last_e,seen_ts) VALUES(?,?,?,?)",
        (999999, NOW, 1.0, NOW),
    )
    svc.db.execute(
        "INSERT INTO quota_usage(service,usage_date,units,updated_at) VALUES(?,?,?,?)",
        ("youtube", "2020-01-01", 12, NOW),
    )
    svc.db.execute(
        "INSERT INTO quota_usage(service,usage_date,units,updated_at) VALUES(?,?,?,?)",
        ("youtube", "2026-12-18", 3, NOW),
    )

    result = svc.garbage_collect_sync(now=NOW)
    assert result["orphan_snapshots_deleted"] == 1
    assert result["orphan_scores_deleted"] == 1
    assert result["old_quota_rows_deleted"] == 1
    assert svc.db.one("SELECT COUNT(*) c FROM quota_usage WHERE usage_date='2026-12-18'")["c"] == 1


def test_facets_count_options_given_other_filters(client):
    d = client.get("/api/v1/feed").json()["facets"]
    assert d["platform"] == {"youtube": 5, "reddit": 5}
    assert d["type"]["video"] == 5 and d["type"]["photo"] + d["type"]["text"] == 5
    # პლატფორმის არჩევისას ტიპების რაოდენობა მხოლოდ მასში ითვლება, პლატფორმების რაოდენობა კი — არა
    f = client.get("/api/v1/feed?platforms=reddit").json()["facets"]
    assert "video" not in f["type"] and f["platform"] == {"youtube": 5, "reddit": 5}
    assert client.get("/api/v1/feed?lang=ka").json()["facets"]["lang"]["ka"] == 1
    assert client.get("/api/v1/feed?lang=ka").json()["facets"]["lang"].get("en", 0) == 4   # სხვა ენა ჯერ კიდევ ჩანს არჩევისთვის


def test_language_none_option_selects_items_without_language(client):
    svc = client.app.state.svc
    entries = svc.hub.entries["hot"]
    before = {e["id"] for e in entries if not e["lang"]}              # YouTube-ის ტესტური ელემენტებს ენა არ აქვთ
    assert len(before) == 5
    extra = [e for e in entries if e["lang"]][:2]
    for e in extra:
        e["lang"] = None
    expected = before | {e["id"] for e in extra}
    d = client.get("/api/v1/feed?lang=none").json()
    assert {e["id"] for e in d["items"]} == expected
    assert d["facets"]["lang"]["none"] == len(expected) == 7
    langs = {e["lang"] for e in client.get("/api/v1/feed?lang=en").json()["items"]}
    assert langs == {"en"}



def test_legacy_feed_alias_and_latest_board(client):
    assert client.get("/api/feed").status_code == 200
    response = client.get("/api/v1/feed?board=latest")
    assert response.status_code == 200
    assert "items" in response.json()


def test_reader_enforces_excerpt_rights_server_side(client):
    svc = client.app.state.svc
    svc.db.execute(
        "INSERT INTO sources(platform,external_id,kind,poll_interval_s,slug,name,feed_url,lang,rights) "
        "VALUES('rss','rights-test','feed',900,'rights-test','Rights Test','https://rights.example/feed','en','excerpt')"
    )
    source_id = svc.db.one("SELECT id FROM sources WHERE slug='rights-test'")["id"]
    body = "FULL ARTICLE CONTENT " * 100
    cur = svc.db.execute(
        "INSERT INTO items(source_id,platform,external_id,url,type,title,body,lang,lang_detected,published_at,first_seen_at) "
        "VALUES(?,'rss','rights-test:1','https://rights.example/story','post','Rights test title',?,'en','en',?,?)",
        (source_id, body, NOW - 60, NOW - 60),
    )
    response = client.get(f"/api/v1/item/{cur.lastrowid}")
    assert response.status_code == 200
    data = response.json()
    assert data["rights"] == "excerpt"
    assert len(data["body"]) == 600
    assert data["sources"][0]["name"] == "Rights Test"


def test_internal_refresh_requires_configured_shared_secret(cfg):
    app = create_app(replace(cfg, refresh_secret="test-secret-that-is-at-least-32-characters-long"), start_background=False)
    client = TestClient(app)
    assert client.post("/internal/refresh", headers={"X-PulseFeed-Secret": "wrong-secret"}).status_code == 401
    response = client.post("/internal/refresh", headers={"X-PulseFeed-Secret": "test-secret-that-is-at-least-32-characters-long"})
    assert response.status_code == 202
    assert response.json()["status"] in {"accepted", "already_running"}



def test_feed_language_and_topic_query_aliases(client):
    svc = client.app.state.svc
    svc.db.execute(
        "INSERT INTO sources(platform,external_id,kind,poll_interval_s,slug,name,feed_url,lang,reliability,rights) "
        "VALUES('rss','alias-test','feed',900,'alias-test','Alias Test','https://alias.example/feed','en',0.9,'excerpt')"
    )
    source_id = svc.db.one("SELECT id FROM sources WHERE slug='alias-test'")["id"]
    svc.ingestor.ingest([RawItem(
        platform="rss", external_id="alias-test:1", url="https://alias.example/story",
        type="post", published_at=NOW - 300, title="English news headline",
        body="A short English news summary for query filtering.",
        source_id=source_id, source_lang="en", lang="en", genre="news",
    )], now=NOW)
    boards = svc.ranker.run_multilingual_once(now=NOW)
    svc.hub.publish(boards.hot, boards.day, boards.provisional, boards.latest)
    response = client.get("/api/feed?language=en&topic=news&board=latest")
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    assert response.json()["items"][0]["lang"] == "en"
