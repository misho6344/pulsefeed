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
        assert {"source_id", "lang_detected", "fetched_at", "cluster_id"} <= item_cols
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='clusters'")
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='fetch_log'")
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='quota_usage'")
    finally:
        db.close()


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
