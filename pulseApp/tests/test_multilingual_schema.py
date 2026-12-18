from __future__ import annotations

import sqlite3

import pytest

from app.db import DB


def test_multilingual_schema_has_source_and_item_metadata(tmp_path):
    db = DB(str(tmp_path / "schema.db"))
    try:
        source_cols = {r["name"] for r in db.query("PRAGMA table_info(sources)")}
        item_cols = {r["name"] for r in db.query("PRAGMA table_info(items)")}
        assert {"slug", "name", "feed_url", "lang", "reliability", "rights", "enabled",
                "last_modified", "last_fetch_at", "error_count"} <= source_cols
        assert {"source_id", "lang_detected", "fetched_at", "cluster_id", "simhash"} <= item_cols
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='clusters'")
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='fetch_log'")
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='quota_usage'")
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='embedding_queue'")
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='item_embeddings'")
        queue_fk = db.query("PRAGMA foreign_key_list(embedding_queue)")
        assert any(row["table"] == "items" for row in queue_fk)
    finally:
        db.close()


def test_repository_api_key_file_reader_supports_plain_and_env_formats(tmp_path):
    from app.config import _read_api_key

    key_file = tmp_path / "api"
    key_file.write_text("test-key-value\\n", encoding="utf-8")
    assert _read_api_key(key_file) == "test-key-value"
    key_file.write_text("YT_API_KEY=another-test-key\\n", encoding="utf-8")
    assert _read_api_key(key_file) == "another-test-key"


def test_source_external_id_partial_unique_index_and_null_compatibility(tmp_path):
    db = DB(str(tmp_path / "indexes.db"))
    try:
        db.execute(
            "INSERT INTO sources(platform, external_id, kind, poll_interval_s) VALUES('rss','a','feed',600)"
        )
        source_id = db.one("SELECT id FROM sources WHERE platform='rss'")["id"]
        db.execute(
            "INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at, source_id) "
            "VALUES('rss','external-a','https://example.com/a','post',1,1,?)", (source_id,)
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at, source_id) "
                "VALUES('rss2','external-a','https://example.com/b','post',1,1,?)", (source_id,)
            )
        db.execute(
            "INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at) "
            "VALUES('legacy','same-a','https://example.com/c','post',1,1)"
        )
        db.execute(
            "INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at) "
            "VALUES('legacy2','same-a','https://example.com/d','post',1,1)"
        )
    finally:
        db.close()


def test_new_item_foreign_keys_are_enforced(tmp_path):
    db = DB(str(tmp_path / "fk.db"))
    try:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at, source_id) "
                "VALUES('rss','orphan','https://example.com/orphan','post',1,1,9999)"
            )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at, cluster_id) "
                "VALUES('rss','orphan-cluster','https://example.com/orphan','post',1,1,9999)"
            )
    finally:
        db.close()


def test_legacy_database_is_upgraded_with_real_foreign_keys(tmp_path):
    legacy_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript("""
        CREATE TABLE sources (
          id INTEGER PRIMARY KEY, platform TEXT NOT NULL, external_id TEXT NOT NULL,
          kind TEXT NOT NULL, weight REAL NOT NULL DEFAULT 1.0,
          poll_interval_s INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1,
          last_polled INTEGER NOT NULL DEFAULT 0, etag TEXT,
          UNIQUE(platform, external_id)
        );
        CREATE TABLE items (
          id INTEGER PRIMARY KEY, platform TEXT NOT NULL, external_id TEXT NOT NULL,
          url TEXT NOT NULL, canonical_url TEXT, author TEXT, author_url TEXT, venue TEXT,
          type TEXT NOT NULL, title TEXT, body TEXT, lang TEXT, genre TEXT, thumb_url TEXT,
          embed_url TEXT, hls_url TEXT, published_at INTEGER NOT NULL, first_seen_at INTEGER NOT NULL,
          content_hash INTEGER, dup_of INTEGER, is_nsfw INTEGER NOT NULL DEFAULT 0,
          UNIQUE(platform, external_id)
        );
        INSERT INTO sources(platform, external_id, kind, poll_interval_s)
          VALUES('reddit','worldnews/hot','subreddit',600);
        INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at, content_hash)
          VALUES('reddit','legacy-1','https://example.com/legacy-1','post',100,100,123);
        INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at, dup_of)
          VALUES('youtube','legacy-2','https://example.com/legacy-2','video',110,110,1);
        INSERT INTO items(platform, external_id, url, type, published_at, first_seen_at, dup_of)
          VALUES('reddit','legacy-3','https://example.com/legacy-3','post',120,120,1);
    """)
    conn.close()

    db = DB(str(legacy_path))
    try:
        row = db.one("SELECT * FROM items WHERE external_id='legacy-1'")
        assert row is not None
        assert row["simhash"] == 123
        fk_cols = {r["from"] for r in db.query("PRAGMA foreign_key_list(items)")}
        assert {"source_id", "cluster_id"} <= fk_cols
        migrated = db.query("SELECT id,platform,dup_of,cluster_id FROM items WHERE id IN (1,2,3) ORDER BY id")
        assert migrated[0]["cluster_id"] is not None
        assert migrated[1]["cluster_id"] == migrated[0]["cluster_id"]
        assert migrated[1]["dup_of"] is None  # cross-platform duplicate became a cluster member
        assert migrated[2]["cluster_id"] == migrated[0]["cluster_id"]
        assert migrated[2]["dup_of"] == migrated[0]["id"]  # same-platform duplicate remains dup_of
        source_id = db.one("SELECT id FROM sources WHERE external_id='worldnews/hot'")["id"]
        db.execute(
            "UPDATE items SET source_id=? WHERE external_id='legacy-1'", (source_id,)
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE items SET source_id=99999 WHERE external_id='legacy-1'")
    finally:
        db.close()
