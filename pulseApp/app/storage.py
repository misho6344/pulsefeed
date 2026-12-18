"""Optional durable SQLite snapshots for Render's ephemeral filesystem.

The application continues to use its normal local SQLite database. When R2
credentials are configured, this module restores the latest snapshot at boot
and uploads consistent snapshots periodically.
"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

log = logging.getLogger("pulsefeed.storage")


class R2SQLiteBackup:
    def __init__(
        self,
        client: Any,
        bucket: str,
        object_key: str = "backups/pulsefeed.sqlite3",
        interval_s: int = 300,
    ) -> None:
        self.client = client
        self.bucket = bucket
        self.object_key = object_key
        self.interval_s = max(60, min(3600, int(interval_s)))

    @classmethod
    def from_env(cls) -> "R2SQLiteBackup | None":
        names = (
            "R2_ACCOUNT_ID",
            "R2_ACCESS_KEY_ID",
            "R2_SECRET_ACCESS_KEY",
            "R2_BUCKET",
        )
        values = {name: os.getenv(name, "").strip() for name in names}
        if not any(values.values()):
            return None

        missing = [name for name, value in values.items() if not value]
        if missing:
            raise RuntimeError(
                "R2 backup is partially configured; missing: " + ", ".join(missing)
            )

        try:
            import boto3
            from botocore.config import Config as BotoConfig
        except ImportError as exc:
            raise RuntimeError(
                "R2 backup is configured but boto3 is not installed"
            ) from exc

        endpoint = f"https://{values['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com"
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name="auto",
            aws_access_key_id=values["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=values["R2_SECRET_ACCESS_KEY"],
            config=BotoConfig(
                signature_version="s3v4",
                connect_timeout=8,
                read_timeout=45,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )
        try:
            interval_s = int(os.getenv("R2_BACKUP_INTERVAL_S", "300"))
        except ValueError as exc:
            raise RuntimeError("R2_BACKUP_INTERVAL_S must be an integer") from exc

        return cls(
            client=client,
            bucket=values["R2_BUCKET"],
            object_key=os.getenv(
                "R2_OBJECT_KEY", "backups/pulsefeed.sqlite3"
            ).strip() or "backups/pulsefeed.sqlite3",
            interval_s=interval_s,
        )

    @staticmethod
    def _is_missing_object(exc: Exception) -> bool:
        response = getattr(exc, "response", None)
        if not isinstance(response, dict):
            return False
        error = response.get("Error") or {}
        code = str(error.get("Code", ""))
        status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
        if code == "NoSuchBucket":
            return False
        return code in {"404", "NoSuchKey", "NotFound"} or status == 404

    def restore_if_missing(self, database_path: str | Path) -> bool:
        """Restore the remote snapshot only when no non-empty local DB exists.

        A failed download or integrity check raises instead of starting with an
        empty database and later overwriting the valid remote snapshot.
        """
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > 0:
            return False

        try:
            self.client.head_object(Bucket=self.bucket, Key=self.object_key)
        except Exception as exc:
            if self._is_missing_object(exc):
                log.info("No previous R2 SQLite snapshot found; starting a new database")
                return False
            raise RuntimeError("Could not check the R2 SQLite snapshot") from exc

        fd, temporary_name = tempfile.mkstemp(
            prefix="pulsefeed-restore-", suffix=".sqlite3", dir=str(path.parent)
        )
        os.close(fd)
        temporary_path = Path(temporary_name)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=self.object_key)
            body = response["Body"]
            try:
                with temporary_path.open("wb") as output:
                    shutil.copyfileobj(body, output)
            finally:
                body.close()

            check = None
            try:
                check = sqlite3.connect(str(temporary_path))
                result = check.execute("PRAGMA quick_check").fetchone()
            except sqlite3.DatabaseError as exc:
                raise RuntimeError("The SQLite snapshot downloaded from R2 is invalid") from exc
            finally:
                if check is not None:
                    check.close()
            if not result or result[0] != "ok":
                raise RuntimeError("The SQLite snapshot downloaded from R2 failed quick_check")

            # Remove stale sidecars before replacing the database file.
            for suffix in ("-wal", "-shm"):
                sidecar = Path(str(path) + suffix)
                if sidecar.exists():
                    sidecar.unlink()
            os.replace(temporary_path, path)
            log.info("Restored SQLite database from R2 (%s bytes)", path.stat().st_size)
            return True
        finally:
            temporary_path.unlink(missing_ok=True)

    def upload_snapshot(self, connection: sqlite3.Connection, lock: Any) -> int:
        """Upload a consistent SQLite backup without interrupting normal queries."""
        fd, temporary_name = tempfile.mkstemp(
            prefix="pulsefeed-backup-", suffix=".sqlite3"
        )
        os.close(fd)
        temporary_path = Path(temporary_name)
        destination = None
        try:
            destination = sqlite3.connect(str(temporary_path))
            with lock:
                connection.backup(destination)
            result = destination.execute("PRAGMA quick_check").fetchone()
            if not result or result[0] != "ok":
                raise RuntimeError("Local SQLite backup failed quick_check")
            destination.close()
            destination = None

            size = temporary_path.stat().st_size
            self.client.upload_file(
                str(temporary_path),
                self.bucket,
                self.object_key,
                ExtraArgs={"ContentType": "application/vnd.sqlite3"},
            )
            log.info(
                "Uploaded SQLite snapshot to R2 (%s bytes, key=%s)",
                size,
                self.object_key,
            )
            return size
        finally:
            if destination is not None:
                destination.close()
            temporary_path.unlink(missing_ok=True)
