from dataclasses import replace

from fastapi.testclient import TestClient

from app.collectors.reddit import parse_archive_posts
from app.collectors.youtube import parse_videos
from app.genres import GENRES, SUBREDDIT_GENRES, YT_CATEGORIES, genre_for_subreddit, genre_for_youtube
from app.main import create_app
from tests.conftest import NOW, add_item, add_snap
from tests.test_parsers_http import REDDIT, YT


def test_all_mapped_genres_are_valid():
    assert set(YT_CATEGORIES.values()) <= set(GENRES) and set(SUBREDDIT_GENRES.values()) <= set(GENRES)


def test_mapping_functions():
    assert genre_for_youtube("10") == "music" and genre_for_youtube("20") == "gaming"
    assert genre_for_youtube(None) == "other" and genre_for_youtube("9999") == "other"
    assert genre_for_subreddit("Soccer") == "sports" and genre_for_subreddit("unknownsub") == "other"
    assert genre_for_subreddit(None) == "other"


def test_parsers_set_genre():
    yt = {"items": [dict(YT["items"][0], snippet=dict(YT["items"][0]["snippet"], categoryId="25"))]}
    assert parse_videos(yt)[0].genre == "news"
    assert parse_archive_posts(REDDIT)[0].genre == "animals"          # r/aww


def test_feed_and_validation(cfg):
    app = create_app(replace(cfg), start_background=False)
    svc = app.state.svc
    for k, g in enumerate(["music", "music", "gaming", None]):
        i = add_item(svc.db, "youtube", f"g{k}", published=NOW - 3600, author=f"a{k}")
        if g:
            svc.db.execute("UPDATE items SET genre=? WHERE id=?", (g, i))
        for s in range(4):
            add_snap(svc.db, i, NOW - 1800 + s * 600, views=1000 * (s + 1), likes=10 * (s + 1))
    b = svc.ranker.run_once(now=NOW)
    svc.hub.publish(b.hot, b.day, b.provisional)
    c = TestClient(app)
    assert len(c.get("/api/v1/feed?genre=music").json()["items"]) == 2
    assert [e["genre"] for e in c.get("/api/v1/feed?genre=gaming").json()["items"]] == ["gaming"]
    assert len(c.get("/api/v1/feed?genre=other").json()["items"]) == 1       # NULL → other
    assert c.get("/api/v1/feed?genre=cooking").status_code == 422


def test_old_database_is_migrated(tmp_path):
    import sqlite3
    from app.db import DB
    path = str(tmp_path / "old.db")
    from app.db import SCHEMA
    c = sqlite3.connect(path)
    c.executescript(SCHEMA.replace("  genre TEXT,\n", ""))       # წინა ვერსიის სქემა
    c.commit(); c.close()
    db = DB(path)
    assert "genre" in {r[1] for r in db.conn.execute("PRAGMA table_info(items)")}
