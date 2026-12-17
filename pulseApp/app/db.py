"""SQLite ფენა: ერთი კავშირი, WAL რეჟიმი, ბლოკი თრედებს შორის.
SQLite წერას სერიულად ასრულებს, ამ მასშტაბზე (რამდენიმე ათასი ჩანაწერი/დღე) ეს საკმარისია."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY,
  platform TEXT NOT NULL,
  external_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  weight REAL NOT NULL DEFAULT 1.0,
  poll_interval_s INTEGER NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  last_polled INTEGER NOT NULL DEFAULT 0,
  etag TEXT,
  UNIQUE (platform, external_id)
);

CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY,
  platform TEXT NOT NULL,
  external_id TEXT NOT NULL,
  url TEXT NOT NULL,
  canonical_url TEXT,
  author TEXT,
  author_url TEXT,
  venue TEXT,
  type TEXT NOT NULL,
  title TEXT,
  body TEXT,
  lang TEXT,
  genre TEXT,
  thumb_url TEXT,
  embed_url TEXT,
  hls_url TEXT,
  published_at INTEGER NOT NULL,
  first_seen_at INTEGER NOT NULL,
  content_hash INTEGER,
  dup_of INTEGER,
  is_nsfw INTEGER NOT NULL DEFAULT 0,
  UNIQUE (platform, external_id)
);
CREATE INDEX IF NOT EXISTS ix_items_first_seen ON items (first_seen_at);
CREATE INDEX IF NOT EXISTS ix_items_published ON items (published_at);
CREATE INDEX IF NOT EXISTS ix_items_dup ON items (dup_of);

CREATE TABLE IF NOT EXISTS snapshots (
  item_id INTEGER NOT NULL,
  taken_at INTEGER NOT NULL,
  views INTEGER,
  likes INTEGER,
  comments INTEGER,
  shares INTEGER,
  e REAL NOT NULL,
  PRIMARY KEY (item_id, taken_at)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_snap_time ON snapshots (taken_at);

CREATE TABLE IF NOT EXISTS scores (
  item_id INTEGER PRIMARY KEY,
  velocity REAL NOT NULL DEFAULT 0,
  n INTEGER NOT NULL DEFAULT 0,
  last_ts INTEGER NOT NULL,
  last_e REAL NOT NULL,
  last_views INTEGER,
  seen_ts INTEGER NOT NULL,
  views INTEGER, likes INTEGER, comments INTEGER, shares INTEGER,
  raw REAL NOT NULL DEFAULT 0,
  z REAL NOT NULL DEFAULT 0,
  score REAL NOT NULL DEFAULT 0,
  day_delta REAL NOT NULL DEFAULT 0,
  day_z REAL NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


def to_signed64(v: int) -> int:
    return v - (1 << 64) if v >= (1 << 63) else v


def to_unsigned64(v: int) -> int:
    return v + (1 << 64) if v < 0 else v


class DB:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA busy_timeout=30000")
            self.conn.executescript(SCHEMA)
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(items)")}
            if "genre" not in cols:      # ძველი ბაზის მიგრაცია
                self.conn.execute("ALTER TABLE items ADD COLUMN genre TEXT")
            if "hls_url" not in cols:
                self.conn.execute("ALTER TABLE items ADD COLUMN hls_url TEXT")
            if "canonical_url" not in cols:
                self.conn.execute("ALTER TABLE items ADD COLUMN canonical_url TEXT")
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_items_canonical ON items (canonical_url)")
            # Fold previously collected Civil.ge rows into the unified X platform without losing IDs or snapshots.
            self.conn.execute(
                "UPDATE items SET platform='x', external_id='civilge:' || external_id WHERE platform='civilge'"
            )

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self.lock:
            return self.conn.execute(sql, tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self.lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.executemany(sql, rows)
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    def one(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, tuple(params)).fetchone()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.conn.execute("BEGIN")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    def close(self) -> None:
        with self.lock:
            self.conn.close()
