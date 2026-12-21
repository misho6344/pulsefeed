"""Optional batch multilingual embeddings; never called from the ingestion path."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time

import httpx

from .ingest import Ingestor

log = logging.getLogger("pulsefeed.embeddings")
SIMILARITY_THRESHOLD = 0.86
BATCH_SIZE = 24


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def merge_story_clusters(db, item_id: int, match_id: int, now: int | None = None) -> int | None:
    now = int(time.time()) if now is None else int(now)
    with db.tx() as conn:
        current = conn.execute(
            "SELECT id,source_id,platform,lang_detected,lang,cluster_id FROM items WHERE id=?", (item_id,)
        ).fetchone()
        matched = conn.execute(
            "SELECT id,source_id,platform,lang_detected,lang,cluster_id FROM items WHERE id=?", (match_id,)
        ).fetchone()
        if not current or not matched:
            return None
        same_source = (
            current["source_id"] == matched["source_id"]
            if current["source_id"] is not None or matched["source_id"] is not None
            else current["platform"] == matched["platform"]
        )
        if same_source:
            return None
        if (current["lang_detected"] or current["lang"]) not in {"ka", "ru", "en"}:
            return None
        if (matched["lang_detected"] or matched["lang"]) not in {"ka", "ru", "en"}:
            return None
        target = int(matched["cluster_id"]) if matched["cluster_id"] is not None else Ingestor._ensure_cluster(conn, match_id, now)
        old = int(current["cluster_id"]) if current["cluster_id"] is not None else Ingestor._ensure_cluster(conn, item_id, now)
        if old != target:
            conn.execute("UPDATE items SET cluster_id=? WHERE cluster_id=?", (target, old))
            conn.execute(
                "DELETE FROM clusters WHERE id=? AND NOT EXISTS (SELECT 1 FROM items WHERE cluster_id=?)",
                (old, old),
            )
        Ingestor._refresh_cluster(conn, target, now)
        return target


class EmbeddingWorker:
    def __init__(self, svc):
        self.svc = svc

    async def process_once(self, batch_size: int = BATCH_SIZE) -> dict:
        cfg = self.svc.cfg
        if not cfg.embedding_api_url:
            return {"status": "disabled", "processed": 0}
        if not cfg.embedding_model:
            return {"status": "disabled", "processed": 0}
        now = int(time.time())
        # Recover jobs left in processing after a process restart.
        await asyncio.to_thread(
            self.svc.db.execute,
            "UPDATE embedding_queue SET status='pending',updated_at=? "
            "WHERE status='processing' AND updated_at<?", (now, now - 900)
        )
        rows = await asyncio.to_thread(
            self.svc.db.query,
            "SELECT q.item_id,i.title,i.body,i.source_id,i.platform,i.lang_detected,i.lang "
            "FROM embedding_queue q JOIN items i ON i.id=q.item_id "
            "WHERE (q.status IN ('pending','failed') AND q.next_attempt_at<=?) "
            "OR (q.status='done' AND NOT EXISTS (SELECT 1 FROM item_embeddings e "
            "WHERE e.item_id=q.item_id AND e.model=?)) "
            "ORDER BY q.created_at LIMIT ?",
            (now, cfg.embedding_model, max(1, min(64, batch_size))),
        )
        if not rows:
            return {"status": "idle", "processed": 0}
        ids = [int(row["item_id"]) for row in rows]
        marks = ",".join("?" for _ in ids)
        await asyncio.to_thread(
            self.svc.db.execute,
            f"UPDATE embedding_queue SET status='processing',updated_at=? WHERE item_id IN ({marks})",
            (now, *ids),
        )
        texts = [
            "passage: " + " ".join(part for part in (row["title"] or "", row["body"] or "") if part)[:6000]
            for row in rows
        ]
        headers = {"Content-Type": "application/json"}
        if cfg.embedding_api_key:
            headers["Authorization"] = f"Bearer {cfg.embedding_api_key}"
        own_client = self.svc.client is None
        client = self.svc.client or httpx.AsyncClient(timeout=60.0, follow_redirects=True)
        try:
            response = await client.post(
                cfg.embedding_api_url,
                headers=headers,
                json={"model": cfg.embedding_model, "input": texts},
                timeout=60.0,
            )
            response.raise_for_status()
            payload = response.json()
            data = sorted(payload.get("data", []), key=lambda entry: int(entry.get("index", 0)))
            if len(data) != len(rows):
                raise ValueError("embedding provider returned an unexpected vector count")
            processed = 0
            for row, entry in zip(rows, data):
                vector = [float(value) for value in entry.get("embedding", [])]
                if not vector or any(not math.isfinite(value) for value in vector):
                    raise ValueError("embedding provider returned an invalid vector")
                item_id = int(row["item_id"])
                await asyncio.to_thread(
                    self.svc.db.execute,
                    "INSERT INTO item_embeddings(item_id,model,dimensions,vector_json,created_at) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET model=excluded.model,"
                    "dimensions=excluded.dimensions,vector_json=excluded.vector_json,created_at=excluded.created_at",
                    (item_id, cfg.embedding_model, len(vector), json.dumps(vector), int(time.time())),
                )
                candidates = await asyncio.to_thread(
                    self.svc.db.query,
                    "SELECT e.item_id,e.vector_json,i.source_id,i.platform,i.lang_detected,i.lang "
                    "FROM item_embeddings e JOIN items i ON i.id=e.item_id "
                    "WHERE e.model=? AND e.item_id<>?",
                    (cfg.embedding_model, item_id),
                )
                best_id, best_similarity = None, SIMILARITY_THRESHOLD
                for candidate in candidates:
                    same_source = (
                        candidate["source_id"] == row["source_id"]
                        if row["source_id"] is not None or candidate["source_id"] is not None
                        else candidate["platform"] == row["platform"]
                    )
                    if same_source:
                        continue
                    if (candidate["lang_detected"] or candidate["lang"]) not in {"ka", "ru", "en"}:
                        continue
                    similarity = cosine_similarity(vector, json.loads(candidate["vector_json"]))
                    if similarity >= best_similarity:
                        best_id, best_similarity = int(candidate["item_id"]), similarity
                if best_id is not None:
                    await asyncio.to_thread(merge_story_clusters, self.svc.db, item_id, best_id)
                await asyncio.to_thread(
                    self.svc.db.execute,
                    "UPDATE embedding_queue SET status='done',last_error=NULL,updated_at=? WHERE item_id=?",
                    (int(time.time()), item_id),
                )
                processed += 1
            return {"status": "ok", "processed": processed}
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"[:500]
            retry_at = int(time.time()) + 300
            for item_id in ids:
                await asyncio.to_thread(
                    self.svc.db.execute,
                    "UPDATE embedding_queue SET status='failed',attempts=attempts+1,next_attempt_at=?,"
                    "last_error=?,updated_at=? WHERE item_id=? AND status='processing'",
                    (retry_at, message, int(time.time()), item_id),
                )
            log.warning("embedding batch failed: %s", message)
            return {"status": "error", "processed": 0, "error": message}
        finally:
            if own_client:
                await client.aclose()
