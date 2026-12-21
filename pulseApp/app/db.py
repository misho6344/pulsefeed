"""SQLite ფენა: ერთი კავშირი, WAL რეჟიმი, ბლოკი თრედებს შორის.
SQLite წერას სერიულად ასრულებს, ამ მასშტაბზე (რამდენიმე ათასი ჩანაწერი/დღე) ეს საკმარისია."""
from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import threading
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

log = logging.getLogger(__name__)
from .storage import R2SQLiteBackup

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
  slug TEXT,
  name TEXT,
  feed_url TEXT,
  lang TEXT,
  reliability REAL NOT NULL DEFAULT 0.7,
  rights TEXT NOT NULL DEFAULT 'excerpt' CHECK (rights IN ('full_ok','excerpt','summary_only')),
  enabled INTEGER NOT NULL DEFAULT 1,
  last_modified TEXT,
  last_fetch_at INTEGER,
  error_count INTEGER NOT NULL DEFAULT 0,
  UNIQUE (platform, external_id)
);

CREATE TABLE IF NOT EXISTS clusters (
  id INTEGER PRIMARY KEY,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  score REAL NOT NULL DEFAULT 0,
  primary_item_id INTEGER,
  title TEXT,
  summary TEXT,
  canonical_url TEXT,
  lang TEXT,
  genre TEXT,
  image_url TEXT,
  last_seen_at INTEGER,
  source_count INTEGER NOT NULL DEFAULT 0,
  sources_json TEXT
);

CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY,
  source_id INTEGER REFERENCES sources(id),
  lang_detected TEXT,
  fetched_at INTEGER,
  cluster_id INTEGER REFERENCES clusters(id),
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
  simhash INTEGER,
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

CREATE TABLE IF NOT EXISTS fetch_log (
  id INTEGER PRIMARY KEY,
  source_id INTEGER REFERENCES sources(id),
  started_at INTEGER NOT NULL,
  finished_at INTEGER,
  status TEXT NOT NULL,
  http_status INTEGER,
  error TEXT,
  items_seen INTEGER NOT NULL DEFAULT 0,
  items_new INTEGER NOT NULL DEFAULT 0,
  etag TEXT,
  last_modified TEXT
);

CREATE INDEX IF NOT EXISTS ix_fetch_log_source_time ON fetch_log(source_id, started_at);

CREATE TABLE IF NOT EXISTS quota_usage (
  service TEXT NOT NULL,
  usage_date TEXT NOT NULL,
  units INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(service, usage_date)
) WITHOUT ROWID;
"""



_LOOP_CALL_SITES: set[str] = set()
_loop_log = logging.getLogger("pulsefeed.db")


def _warn_if_on_event_loop(op: str) -> None:
    """Log (once per call site) any DB call made on the asyncio event loop thread.

    Such calls wait on the global DB lock and can stall every HTTP request.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    frame = sys._getframe(2)  # caller of execute/query/one/tx
    site = f"{frame.f_code.co_filename}:{frame.f_lineno} {op}"
    if site not in _LOOP_CALL_SITES:
        _LOOP_CALL_SITES.add(site)
        _loop_log.warning("DB %s called on the event loop at %s:%s (blocks requests)", op, frame.f_code.co_filename, frame.f_lineno)

class _MappingRow:
    """Small sqlite3.Row-compatible wrapper for libSQL tuple results."""
    def __init__(self, names, values):
        self._names = tuple(names)
        self._values = tuple(values)
        self._index = {name: i for i, name in enumerate(self._names)}

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._values[self._index[key]]
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def keys(self):
        return self._names


class _LibSQLCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def _wrap(self, values):
        if values is None:
            return None
        names = [column[0] for column in (self._cursor.description or ())]
        return _MappingRow(names, values)

    def fetchone(self):
        return self._wrap(self._cursor.fetchone())

    def fetchall(self):
        return [self._wrap(row) for row in self._cursor.fetchall()]

    def fetchmany(self, size=None):
        rows = self._cursor.fetchmany() if size is None else self._cursor.fetchmany(size)
        return [self._wrap(row) for row in rows]

    def __iter__(self):
        while True:
            row = self.fetchone()
            if row is None:
                break
            yield row

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class _LibSQLConnection:
    """Adapt the official libSQL DB-API driver to the sqlite3 features PulseFeed uses."""

    def __init__(self, connection):
        self._connection = connection
        self._explicit_transaction = False

    def _after_statement(self, sql):
        keyword = sql.lstrip().split(None, 1)[0].rstrip(";").upper() if sql.strip() else ""
        if keyword == "BEGIN":
            self._explicit_transaction = True
        elif keyword in {"COMMIT", "END", "ROLLBACK"}:
            self._explicit_transaction = False
        elif not self._explicit_transaction:
            # libsql-python exposes isolation_level as read-only. Match PulseFeed's
            # existing sqlite3 autocommit behavior by committing each standalone
            # statement; explicit DB.tx()/executemany transactions remain atomic.
            self._connection.commit()

    def execute(self, sql, parameters=()):
        cursor = self._connection.execute(sql, parameters)
        self._after_statement(sql)
        return _LibSQLCursor(cursor)

    def executemany(self, sql, parameters):
        cursor = self._connection.executemany(sql, parameters)
        if not self._explicit_transaction:
            self._connection.commit()
        return _LibSQLCursor(cursor)

    def executescript(self, script):
        # libsql-python intentionally omits sqlite3.executescript; split only at
        # complete SQL statements so trigger bodies containing semicolons survive.
        pending = ""
        last = None
        for line in script.splitlines(keepends=True):
            pending += line
            if sqlite3.complete_statement(pending):
                statement = pending.strip()
                if statement:
                    last = self.execute(statement)
                pending = ""
        if pending.strip():
            last = self.execute(pending.strip())
        return last

    @property
    def row_factory(self):
        return None

    @row_factory.setter
    def row_factory(self, value):
        # Rows are wrapped by _LibSQLCursor instead of a driver row_factory.
        return None

    def sync(self):
        return self._connection.sync()

    def close(self):
        return self._connection.close()

    def __getattr__(self, name):
        return getattr(self._connection, name)


def to_signed64(v: int) -> int:
    return v - (1 << 64) if v >= (1 << 63) else v


def to_unsigned64(v: int) -> int:
    return v + (1 << 64) if v < 0 else v


class DB:
    def __init__(self, path: str):
        self.lock = threading.RLock()
        self.backup_store = None
        remote_url = os.environ.get("TURSO_DATABASE_URL", "").strip()
        auth_token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
        if bool(remote_url) != bool(auth_token):
            raise RuntimeError("TURSO_DATABASE_URL and TURSO_AUTH_TOKEN must both be configured")
        self.remote = bool(remote_url)
        if self.remote:
            try:
                import libsql
            except ImportError as exc:
                raise RuntimeError("Turso storage is configured but libsql is not installed") from exc
            sync_interval = max(15, min(300, int(os.environ.get("TURSO_SYNC_INTERVAL_S", "60"))))
            # Keep the old local SQLite file untouched. The replica is disposable;
            # the remote Turso database is the durable source of truth.
            replica_path = f"{path}.libsql-replica"
            raw_connection = libsql.connect(
                replica_path,
                sync_url=remote_url,
                auth_token=auth_token,
                sync_interval=sync_interval,
            )
            self.conn = _LibSQLConnection(raw_connection)
            self.conn.sync()
            log.info("Turso embedded replica enabled (sync interval: %ss)", sync_interval)
        else:
            if path != ":memory:":
                database_path = Path(path)
                database_path.parent.mkdir(parents=True, exist_ok=True)
                self.backup_store = R2SQLiteBackup.from_env()
                if self.backup_store is not None:
                    self.backup_store.restore_if_missing(database_path)
            self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA busy_timeout=30000")
            log.info("DB init: applying base schema")
            self.conn.executescript(SCHEMA)
            log.info("DB init: checking schema migrations")
            cluster_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(clusters)")}
            cluster_additions = {
                "title": "TEXT", "summary": "TEXT", "canonical_url": "TEXT", "lang": "TEXT",
                "genre": "TEXT", "image_url": "TEXT", "last_seen_at": "INTEGER",
                "source_count": "INTEGER NOT NULL DEFAULT 0", "sources_json": "TEXT",
            }
            for name, declaration in cluster_additions.items():
                if name not in cluster_cols:
                    self.conn.execute(f"ALTER TABLE clusters ADD COLUMN {name} {declaration}")

            source_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(sources)")}
            source_additions = {
                "slug": "TEXT", "name": "TEXT", "feed_url": "TEXT", "lang": "TEXT",
                "interval_s": "INTEGER NOT NULL DEFAULT 900",
                "reliability": "REAL NOT NULL DEFAULT 0.7",
                "rights": "TEXT NOT NULL DEFAULT 'excerpt'",
                "enabled": "INTEGER NOT NULL DEFAULT 1", "last_modified": "TEXT",
                "last_fetch_at": "INTEGER", "error_count": "INTEGER NOT NULL DEFAULT 0",
            }
            for name, declaration in source_additions.items():
                if name not in source_cols:
                    self.conn.execute(f"ALTER TABLE sources ADD COLUMN {name} {declaration}")
            self.conn.execute("UPDATE sources SET interval_s=poll_interval_s WHERE interval_s=900 AND poll_interval_s<>900")
            self.conn.execute(
                "UPDATE sources SET slug=COALESCE(slug, platform || ':' || external_id), "
                "name=COALESCE(name, external_id), enabled=active"
            )

            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(items)")}
            additions = {"genre": "TEXT", "hls_url": "TEXT", "canonical_url": "TEXT",
                         "source_id": "INTEGER", "lang_detected": "TEXT", "fetched_at": "INTEGER",
                         "cluster_id": "INTEGER", "simhash": "INTEGER"}
            for name, declaration in additions.items():
                if name not in cols:
                    self.conn.execute(f"ALTER TABLE items ADD COLUMN {name} {declaration}")
            self.conn.execute("UPDATE items SET simhash=content_hash WHERE simhash IS NULL AND content_hash IS NOT NULL")
            # Upgrade pre-multilingual databases: ALTER TABLE cannot add REFERENCES constraints.
            fk_cols = {r[3] for r in self.conn.execute("PRAGMA foreign_key_list(items)")}
            if not {"source_id", "cluster_id"} <= fk_cols:
                for index_name in ("ix_items_first_seen", "ix_items_published", "ix_items_dup",
                                   "ix_items_canonical", "ix_items_source_ext", "ix_items_cluster"):
                    self.conn.execute(f"DROP INDEX IF EXISTS {index_name}")
                self.conn.execute("ALTER TABLE items RENAME TO items_legacy_migration")
                self.conn.execute("""
                    CREATE TABLE items (
                      id INTEGER PRIMARY KEY,
                      source_id INTEGER REFERENCES sources(id),
                      lang_detected TEXT,
                      fetched_at INTEGER,
                      cluster_id INTEGER REFERENCES clusters(id),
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
                      simhash INTEGER,
                      dup_of INTEGER,
                      is_nsfw INTEGER NOT NULL DEFAULT 0,
                      UNIQUE (platform, external_id)
                    )
                """)
                self.conn.execute("""
                    INSERT INTO items (
                      id, source_id, lang_detected, fetched_at, cluster_id, platform, external_id, url,
                      canonical_url, author, author_url, venue, type, title, body, lang, genre, thumb_url,
                      embed_url, hls_url, published_at, first_seen_at, content_hash, simhash, dup_of, is_nsfw
                    )
                    SELECT
                      id, source_id, lang_detected, fetched_at, cluster_id, platform, external_id, url,
                      canonical_url, author, author_url, venue, type, title, body, lang, genre, thumb_url,
                      embed_url, hls_url, published_at, first_seen_at, content_hash, simhash, dup_of, is_nsfw
                    FROM items_legacy_migration
                """)
                self.conn.execute("DROP TABLE items_legacy_migration")
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_items_first_seen ON items (first_seen_at)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_items_published ON items (published_at)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_items_dup ON items (dup_of)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_items_canonical ON items (canonical_url)")
            self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_items_source_ext ON items(source_id, external_id) WHERE source_id IS NOT NULL")
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_items_cluster ON items(cluster_id)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_fetch_log_source_time ON fetch_log(source_id, started_at)")
            self.conn.executescript("""
                CREATE TRIGGER IF NOT EXISTS trg_sources_rights_insert
                BEFORE INSERT ON sources
                WHEN NEW.rights NOT IN ('full_ok','excerpt','summary_only')
                BEGIN SELECT RAISE(ABORT, 'invalid source rights'); END;
                CREATE TRIGGER IF NOT EXISTS trg_sources_rights_update
                BEFORE UPDATE OF rights ON sources
                WHEN NEW.rights NOT IN ('full_ok','excerpt','summary_only')
                BEGIN SELECT RAISE(ABORT, 'invalid source rights'); END;
            """)
            # These item-dependent tables are created after any legacy items-table rebuild.
            # Otherwise SQLite would retarget their foreign keys to the temporary renamed table.
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS embedding_queue (
                  item_id INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
                  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','done','failed')),
                  attempts INTEGER NOT NULL DEFAULT 0,
                  next_attempt_at INTEGER NOT NULL DEFAULT 0,
                  last_error TEXT,
                  created_at INTEGER NOT NULL,
                  updated_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS ix_embedding_queue_pending
                  ON embedding_queue(status,next_attempt_at,created_at);
                CREATE TABLE IF NOT EXISTS item_embeddings (
                  item_id INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
                  model TEXT NOT NULL,
                  dimensions INTEGER NOT NULL,
                  vector_json TEXT NOT NULL,
                  created_at INTEGER NOT NULL
                );
            """)
            # Convert legacy cross-platform dup_of groups into story clusters.
            log.info("DB init: checking legacy cross-platform duplicates")
            legacy_roots = self.conn.execute(
                "SELECT DISTINCT root.id,root.platform,root.title,root.body,root.canonical_url,root.url,"
                "root.lang_detected,root.lang,root.genre,root.thumb_url,root.published_at,root.cluster_id "
                "FROM items child JOIN items root ON root.id=child.dup_of "
                "WHERE child.platform<>root.platform"
            ).fetchall()
            log.info("DB init: migrating %s legacy duplicate roots", len(legacy_roots))
            if legacy_roots:
                self.conn.execute("BEGIN")
            for root in legacy_roots:
                cluster_id = root["cluster_id"]
                if cluster_id is None:
                    cur = self.conn.execute(
                        "INSERT INTO clusters(created_at,updated_at,title,summary,canonical_url,lang,genre,image_url,"
                        "last_seen_at,primary_item_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (root["published_at"], int(time.time()), root["title"], root["body"],
                         root["canonical_url"] or root["url"], root["lang_detected"] or root["lang"],
                         root["genre"], root["thumb_url"], root["published_at"], root["id"]),
                    )
                    cluster_id = int(cur.lastrowid)
                self.conn.execute(
                    "UPDATE items SET cluster_id=? WHERE id=? OR dup_of=?",
                    (cluster_id, root["id"], root["id"]),
                )
                self.conn.execute(
                    "UPDATE items SET dup_of=NULL WHERE dup_of=? AND platform<>?",
                    (root["id"], root["platform"]),
                )
                source_count = self.conn.execute(
                    "SELECT COUNT(DISTINCT platform) FROM items WHERE cluster_id=?", (cluster_id,)
                ).fetchone()[0]
                self.conn.execute(
                    "UPDATE clusters SET source_count=? WHERE id=?", (source_count, cluster_id)
                )

            if legacy_roots:
                self.conn.execute("COMMIT")
            log.info("DB init: legacy duplicate migration complete")
            violations = self.conn.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise sqlite3.IntegrityError(f"foreign key check failed: {len(violations)} violation(s)")
            # Fold previously collected Civil.ge rows into the unified X platform without losing IDs or snapshots.
            self.conn.execute(
                "UPDATE items SET platform='x', external_id='civilge:' || external_id WHERE platform='civilge'"
            )
            log.info("DB init: schema and data migrations complete")
            if self.remote:
                log.info("DB init: final Turso sync starting")
                self.conn.sync()
                log.info("DB init: final Turso sync complete")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        _warn_if_on_event_loop("execute")
        with self.lock:
            return self.conn.execute(sql, tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        _warn_if_on_event_loop("executemany")
        with self.lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.executemany(sql, rows)
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        _warn_if_on_event_loop("query")
        with self.lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    def one(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        _warn_if_on_event_loop("one")
        with self.lock:
            return self.conn.execute(sql, tuple(params)).fetchone()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        _warn_if_on_event_loop("tx")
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

    def sync(self) -> None:
        """Synchronize the embedded replica with the durable Turso primary."""
        if not self.remote:
            return
        with self.lock:
            self.conn.sync()

    @property
    def backup_enabled(self) -> bool:
        return self.backup_store is not None

    @property
    def backup_interval_s(self) -> int:
        return self.backup_store.interval_s if self.backup_store is not None else 300

    def backup_remote(self) -> int:
        """Write a consistent snapshot to R2; no-op when remote backups are disabled."""
        if self.backup_store is None:
            return 0
        return self.backup_store.upload_snapshot(self.conn, self.lock)

    def close(self) -> None:
        with self.lock:
            if self.remote:
                try:
                    self.conn.sync()
                except Exception:
                    log.exception("Final Turso sync failed; periodic sync remains enabled")
            self.conn.close()
