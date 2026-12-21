import sqlite3

import libsql

from app.db import _LibSQLConnection


def test_libsql_embedded_connection_matches_sqlite_contract(tmp_path):
    path = tmp_path / "replica.db"
    conn = _LibSQLConnection(libsql.connect(str(path)))
    try:
        assert conn.autocommit is True
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(
            """
            CREATE TABLE parent (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE child (
                id INTEGER PRIMARY KEY,
                parent_id INTEGER REFERENCES parent(id)
            );
            """
        )
        conn.execute("INSERT INTO parent(name) VALUES (?)", ("PulseFeed",))
        row = conn.execute("SELECT id, name FROM parent").fetchone()
        assert row["name"] == "PulseFeed"
        assert row[0] == 1
        # Standalone writes must commit just like the previous sqlite3
        # connection configured with isolation_level=None.
        assert not conn.in_transaction

        # Explicit DB.tx() transactions must still remain atomic.
        conn.execute("BEGIN")
        conn.execute("INSERT INTO parent(name) VALUES (?)", ("rolled back",))
        assert conn.in_transaction
        conn.execute("ROLLBACK")
        assert not conn.in_transaction
        assert conn.execute("SELECT COUNT(*) FROM parent").fetchone()[0] == 1
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()
