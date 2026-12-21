import io
import sqlite3
import threading

import pytest

from app.storage import R2SQLiteBackup


class FakeS3:
    def __init__(self):
        self.objects = {}

    def head_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            error = RuntimeError("missing object")
            error.response = {
                "Error": {"Code": "NoSuchKey"},
                "ResponseMetadata": {"HTTPStatusCode": 404},
            }
            raise error
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def get_object(self, *, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def upload_file(self, filename, bucket, key, ExtraArgs=None):
        with open(filename, "rb") as source:
            self.objects[(bucket, key)] = source.read()


def test_r2_backup_restores_sqlite_and_preserves_existing_local_database(tmp_path):
    source_path = tmp_path / "source.sqlite3"
    source = sqlite3.connect(source_path)
    source.execute("CREATE TABLE posts (id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
    source.execute("INSERT INTO posts(title) VALUES (?)", ("ქართული პოსტი",))
    source.commit()

    client = FakeS3()
    store = R2SQLiteBackup(client, "pulsefeed", "backups/pulsefeed.sqlite3")
    uploaded_size = store.upload_snapshot(source, threading.RLock())
    assert uploaded_size > 0

    restored_path = tmp_path / "restored.sqlite3"
    assert store.restore_if_missing(restored_path) is True
    with sqlite3.connect(restored_path) as restored:
        assert restored.execute("SELECT title FROM posts").fetchone()[0] == "ქართული პოსტი"

    with sqlite3.connect(restored_path) as restored:
        restored.execute("INSERT INTO posts(title) VALUES (?)", ("local update",))
    assert store.restore_if_missing(restored_path) is False
    with sqlite3.connect(restored_path) as restored:
        assert restored.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 2

    source.close()


def test_r2_restore_returns_false_when_no_remote_snapshot_exists(tmp_path):
    store = R2SQLiteBackup(FakeS3(), "pulsefeed")
    assert store.restore_if_missing(tmp_path / "new.sqlite3") is False


def test_r2_restore_rejects_corrupt_remote_snapshot_without_creating_database(tmp_path):
    client = FakeS3()
    client.objects[("pulsefeed", "backups/pulsefeed.sqlite3")] = b"not a sqlite database"
    store = R2SQLiteBackup(client, "pulsefeed")
    destination = tmp_path / "restored.sqlite3"

    with pytest.raises(RuntimeError, match="invalid|quick_check"):
        store.restore_if_missing(destination)
    assert not destination.exists()


def test_r2_configuration_must_be_complete(monkeypatch):
    monkeypatch.setenv("R2_ACCOUNT_ID", "account")
    monkeypatch.delenv("R2_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("R2_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.delenv("R2_BUCKET", raising=False)

    with pytest.raises(RuntimeError, match="partially configured"):
        R2SQLiteBackup.from_env()
