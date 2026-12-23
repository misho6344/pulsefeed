"""FastAPI აპლიკაცია: /api/v1/feed, /item/{id}, /stream (SSE), /platforms, /healthz, /metrics + სტატიკური ფრონტი."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders

from .config import ROOT, Config, load_config
from .genres import GENRES
from .hub import parse_platforms
from .probe import run_probe
from .services import Services

log = logging.getLogger("pulsefeed.api")

Genre = Literal["news", "sports", "music", "gaming", "entertainment", "comedy", "tech", "science", "business", "education", "lifestyle", "animals", "other"]
assert set(Genre.__args__) == set(GENRES)
WEB_DIR = ROOT / "web"
SSE_HEARTBEAT_S = 20

CSP = (
    "default-src 'self'; img-src 'self' https: data:; style-src 'self'; script-src 'self' https://cdn.dashjs.org https://cdn.jsdelivr.net; "
    "connect-src 'self' https://v.redd.it; media-src 'self' blob: https://v.redd.it; "
    "frame-src https://www.youtube-nocookie.com https://www.redditmedia.com; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)


class SecurityHeaders:
    """წმინდა ASGI middleware (BaseHTTPMiddleware SSE-ს აფუჭებს)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        is_static = not scope["path"].startswith(("/api/", "/internal/", "/metrics", "/healthz"))

        async def wrapped(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                if is_static:
                    # ბრაუზერი ყოველთვის ამოწმებს (ETag), ამიტომ განახლების მერე ძველი app.js არ დარჩება ქეშში
                    h["Cache-Control"] = "no-cache"
                h.setdefault("Content-Security-Policy", CSP)
                h.setdefault("X-Content-Type-Options", "nosniff")
                # YouTube embeds require an origin Referer; never expose the full page URL cross-origin.
                h["Referrer-Policy"] = "strict-origin-when-cross-origin" if is_static else "no-referrer"
            await send(message)

        await self.app(scope, receive, wrapped)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def create_app(cfg: Config | None = None, start_background: bool = True) -> FastAPI:
    cfg = cfg or load_config()
    # Render must be able to bind its HTTP port before remote DB sync, schema
    # migrations, index loading, or the initial ranking pass can block startup.
    # Keep synchronous construction for isolated tests that disable background work.
    svc = None if start_background else Services(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_task = None

        async def initialize():
            nonlocal svc
            try:
                # DB.__init__ performs synchronous libSQL sync/migrations; move it
                # off the event loop and, crucially, out of ASGI startup.
                svc = await asyncio.to_thread(Services, cfg)
                app.state.svc = svc
                await svc.start()
                app.state.ready = True
                log.info("PulseFeed initialization completed; API is ready")
                if os.environ.get("PROBE", "1") != "0":
                    async def _probe():
                        app.state.probe = await run_probe()
                    return asyncio.create_task(_probe(), name="startup-probe")
            except asyncio.CancelledError:
                raise
            except Exception:
                app.state.startup_error = True
                log.exception("PulseFeed background initialization failed")
            return None

        if start_background:
            init_task = asyncio.create_task(initialize(), name="pulsefeed-initialization")
        yield
        app.state.ready = False
        pending = [task for task in (init_task, app.state.probe_task, app.state.refresh_task, app.state.embedding_task)
                   if task is not None and not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        if start_background and svc is not None:
            await svc.stop()
        elif not start_background and svc is not None:
            await svc.stop()

    app = FastAPI(title="PulseFeed", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.svc = svc
    app.state.ready = not start_background
    app.state.startup_error = False
    app.state.probe = None
    app.state.probe_task = None
    app.state.refresh_task = None
    app.state.embedding_task = None
    app.add_middleware(SecurityHeaders)

    @app.middleware("http")
    async def require_initialized(request: Request, call_next):
        path = request.url.path
        is_dynamic = path.startswith(("/api/", "/internal/", "/metrics"))
        # Serve the static shell immediately; only data endpoints wait for DB readiness.
        if start_background and is_dynamic and not app.state.ready:
            return JSONResponse(
                {"ok": False, "status": "initializing" if not app.state.startup_error else "initialization_failed"},
                status_code=503,
                headers={"Retry-After": "10", "Cache-Control": "no-store"},
            )
        return await call_next(request)

    async def rate_limit(request: Request) -> None:
        if not svc.hub.allow(client_ip(request), cfg.rate_ip_per_min):
            raise HTTPException(429, "too many requests", headers={"Retry-After": "30"})

    # ------------------------------------------------------------------
    @app.api_route("/healthz", methods=["GET", "HEAD"])
    async def healthz(request: Request):
        if svc is None or not app.state.ready:
            response = JSONResponse(
                {"ok": False, "status": "initializing" if not app.state.startup_error else "initialization_failed"},
                status_code=503,
                headers={"Retry-After": "10", "Cache-Control": "no-store"},
            )
        else:
            # Liveness only: do not touch the database here. DB calls wait on the
            # global DB lock, which ingestion can hold for a long time, and the
            # health probe must still answer in that case.
            body = {"ok": True, "gen": svc.hub.gen, "ranked_age_s": int(time.time()) - svc.hub.generated_at if svc.hub.gen else None}
            response = JSONResponse(body, status_code=200, headers={"Cache-Control": "no-store"})

        # UptimeRobot's free HTTP monitor sends HEAD. Preserve the GET status
        # and headers, including the representation length, but never send a body.
        if request.method == "HEAD":
            return Response(status_code=response.status_code, headers=dict(response.headers))
        return response

    @app.get("/api/v1/probe", dependencies=[Depends(rate_limit)])
    async def probe():
        return JSONResponse(app.state.probe or {"status": "running or disabled"}, headers={"Cache-Control": "no-store"})

    @app.get("/metrics", response_class=PlainTextResponse)
    async def metrics():
        svc.metrics.gauge("sse_connections", sum(svc.hub.sse_count.values()))
        return svc.metrics.render()

    # ------------------------------------------------------------------
    @app.get("/api/feed", dependencies=[Depends(rate_limit)])
    @app.get("/api/v1/feed", dependencies=[Depends(rate_limit)])
    async def feed(
        response: Response,
        board: Literal["hot", "day", "latest"] = "hot",
        platforms: str | None = Query(None, max_length=100),
        itype: Literal["video", "photo", "post", "text"] | None = Query(None, alias="type"),
        lang: str | None = Query(None, max_length=8),
        language: str | None = Query(None, max_length=8),
        genre: Genre | None = None,
        topic: Genre | None = None,
        cursor: str | None = Query(None, max_length=20),
        limit: int = Query(cfg.page_size, ge=1, le=cfg.page_size),
    ):
        offset = 0
        if cursor:
            if not cursor.isdigit():
                raise HTTPException(422, "bad cursor")
            offset = int(cursor)
        lang_filter = language or lang
        genre_filter = topic or genre
        lst = svc.hub.filtered(board, parse_platforms(platforms), itype, lang_filter, genre_filter)
        page = lst[offset: offset + limit]
        nxt = str(offset + limit) if offset + limit < len(lst) else None
        response.headers["Cache-Control"] = "public, max-age=5"
        return {
            "items": page, "next_cursor": nxt, "generated_at": svc.hub.generated_at,
            "gen": svc.hub.gen, "total": len(lst),
            "facets": svc.hub.facets(board, parse_platforms(platforms), itype, lang_filter, genre_filter),
            "provisional": board == "hot" and any(e["provisional"] for e in lst[:cfg.page_size]),
        }

    @app.post("/internal/refresh")
    async def internal_refresh(request: Request):
        if len(cfg.refresh_secret) < 32:
            raise HTTPException(503, "scheduled refresh secret must be at least 32 characters")
        supplied = request.headers.get("x-pulsefeed-secret", "")
        if not hmac.compare_digest(supplied, cfg.refresh_secret):
            raise HTTPException(401, "unauthorized")
        current = app.state.refresh_task
        if current is not None and not current.done():
            return JSONResponse({"status": "already_running"}, status_code=202)
        async def run_refresh():
            try:
                await svc.refresh_once()
            except Exception:
                log.exception("scheduled refresh failed")
        app.state.refresh_task = asyncio.create_task(run_refresh(), name="scheduled-refresh")
        return JSONResponse({"status": "accepted"}, status_code=202, headers={"Cache-Control": "no-store"})

    @app.post("/internal/embeddings")
    async def internal_embeddings(request: Request):
        if len(cfg.refresh_secret) < 32:
            raise HTTPException(503, "scheduled refresh secret must be at least 32 characters")
        if not cfg.embedding_api_url:
            raise HTTPException(503, "embedding provider is not configured")
        supplied = request.headers.get("x-pulsefeed-secret", "")
        if not hmac.compare_digest(supplied, cfg.refresh_secret):
            raise HTTPException(401, "unauthorized")
        current = app.state.embedding_task
        if current is not None and not current.done():
            return JSONResponse({"status": "already_running"}, status_code=202)
        async def run_embeddings():
            try:
                from .embeddings import EmbeddingWorker
                result = await EmbeddingWorker(svc).process_once()
                if result.get("processed", 0):
                    await svc.rank_and_publish()
            except Exception:
                log.exception("embedding batch failed")
        app.state.embedding_task = asyncio.create_task(run_embeddings(), name="embedding-batch")
        return JSONResponse({"status": "accepted"}, status_code=202, headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/item/{item_id}", dependencies=[Depends(rate_limit)])
    async def item(item_id: int, response: Response):
        def load():
            row = svc.db.one(
                "SELECT i.*, sc.velocity, sc.score, sc.z, "
                "CASE WHEN i.venue='Civil.ge RSS' THEN 'Civil.ge' ELSE src.name END AS source_name, "
                "src.lang AS source_lang, CASE WHEN src.rights IS NOT NULL THEN src.rights "
                "WHEN i.venue='Civil.ge RSS' OR i.external_id LIKE 'civilge:%' THEN 'excerpt' ELSE 'full_ok' END AS rights "
                "FROM items i LEFT JOIN scores sc ON sc.item_id=i.id "
                "LEFT JOIN sources src ON src.id=i.source_id WHERE i.id=?",
                (item_id,),
            )
            if not row:
                return None
            snaps = svc.db.query(
                "SELECT taken_at, views, likes, comments, shares FROM snapshots WHERE item_id=? ORDER BY taken_at",
                (item_id,),
            )
            related = svc.db.query(
                "SELECT DISTINCT CASE WHEN i.venue='Civil.ge RSS' THEN 'Civil.ge' ELSE COALESCE(src.name,i.venue,i.platform) END AS name, "
                "COALESCE(i.lang_detected,src.lang,i.lang) AS lang, "
                "CASE WHEN i.venue='Civil.ge RSS' THEN COALESCE(i.canonical_url,i.url) ELSE i.url END AS url, "
                "CASE WHEN src.rights IS NOT NULL THEN src.rights "
                "WHEN i.venue='Civil.ge RSS' OR i.external_id LIKE 'civilge:%' THEN 'excerpt' ELSE 'full_ok' END AS rights "
                "FROM items i LEFT JOIN sources src ON src.id=i.source_id "
                "WHERE (i.cluster_id=? AND ? IS NOT NULL) OR i.id=? OR i.dup_of=?",
                (row["cluster_id"], row["cluster_id"], item_id, item_id),
            )
            return row, snaps, related

        found = await asyncio.to_thread(load)
        if not found:
            raise HTTPException(404, "not found")
        row, snaps, related = found
        body_limit = 600 if row["rights"] == "excerpt" else 280 if row["rights"] == "summary_only" else 12000
        visible_body = (row["body"] or "")[:body_limit] or None
        step = max(1, len(snaps) // 120)
        series = [dict(s) for s in snaps[::step]]
        if snaps and series[-1]["taken_at"] != snaps[-1]["taken_at"]:
            series.append(dict(snaps[-1]))
        response.headers["Cache-Control"] = "public, max-age=10"
        return {
            "id": row["id"], "platform": row["platform"], "type": row["type"], "url": row["url"],
            "title": row["title"], "body": visible_body, "author": row["author"], "author_url": row["author_url"],
            "lang": row["lang_detected"] or row["source_lang"] or row["lang"],
            "venue": row["venue"], "thumb_url": row["thumb_url"], "embed_url": row["embed_url"], "hls_url": row["hls_url"],
            "published_at": row["published_at"], "first_seen_at": row["first_seen_at"],
            "duplicate_of": row["dup_of"], "cluster_id": row["cluster_id"],
            "source_name": row["source_name"] or row["venue"], "source_lang": row["source_lang"],
            "rights": row["rights"], "sources": [dict(r) for r in related],
            "velocity": row["velocity"], "score": row["score"], "snapshots": series,
        }

    @app.get("/api/v1/platforms", dependencies=[Depends(rate_limit)])
    async def platforms_status():
        now = int(time.time())
        counts = await asyncio.to_thread(
            svc.db.query, "SELECT CASE WHEN platform IN ('x','rss','civilge') THEN 'x' ELSE platform END AS platform, "
            "COUNT(*) c FROM items WHERE first_seen_at>=? "
            "GROUP BY CASE WHEN platform IN ('x','rss','civilge') THEN 'x' ELSE platform END", (now - 86400,)
        )
        per_platform = {r["platform"]: r["c"] for r in counts}
        top20: dict[str, int] = {}
        for e in svc.hub.filtered("hot", None, None, None)[:20]:
            platform = "x" if e["platform"] in {"rss", "civilge"} else e["platform"]
            top20[platform] = top20.get(platform, 0) + 1
        names = sorted(set(per_platform) | set(svc.status))
        out = []
        for name in names:
            st = svc.status.get(name)
            out.append({
                "platform": name,
                "enabled": st.enabled if st else True,
                "note": st.note if st else "",
                "last_ok": st.last_ok if st else 0,
                "last_error": st.last_error if st else "",
                "consecutive_failures": st.consecutive_failures if st else 0,
                "paused_until": st.paused_until if st else 0,
                "items_24h": per_platform.get(name, 0),
                "hot_top20": top20.get(name, 0),
                "last_fetch_at": st.last_fetch_at if st else 0,
                "extra": st.extra if st else {},
            })
        p95 = svc.metrics.latency_p95()
        return {"platforms": out, "discovery_to_feed_p95_s": None if p95 is None else round(p95, 1), "now": now,
                "ranked_at": svc.hub.generated_at, "rank_interval_s": cfg.rank_interval_s}

    # ------------------------------------------------------------------
    @app.get("/api/v1/stream")
    async def stream(
        request: Request,
        board: Literal["hot", "day", "latest"] = "hot",
        platforms: str | None = Query(None, max_length=100),
        itype: Literal["video", "photo", "post", "text"] | None = Query(None, alias="type"),
        lang: str | None = Query(None, max_length=8),
        language: str | None = Query(None, max_length=8),
        genre: Genre | None = None,
        topic: Genre | None = None,
    ):
        lang_filter = language or lang
        genre_filter = topic or genre
        ip = client_ip(request)
        if svc.hub.sse_count[ip] >= cfg.sse_max_per_ip:
            raise HTTPException(429, "too many streams", headers={"Retry-After": "30"})
        svc.hub.sse_count[ip] += 1
        plat = parse_platforms(platforms)

        async def gen():
            hub = svc.hub
            known: set[int] = set()
            last_gen = -1
            try:
                yield "retry: 3000\n\n"
                while True:
                    ev = hub.event               # ჯერ ვიღებთ event-ს, მერე ვამოწმებთ gen-ს → გამოქვეყნება არ დაგვეკარგება
                    if hub.gen != last_gen:
                        last_gen = hub.gen
                        snap = hub.snapshot(board, plat, itype, lang_filter, genre_filter, cfg.page_size)
                        lst = snap.lst
                        new = [e for e in lst if e["id"] not in known]
                        known = {e["id"] for e in lst} | known
                        if len(known) > 5000:
                            known = {e["id"] for e in lst}
                            new = list(lst)
                        # base JSON გენერაციის მიხედვით ერთხელ შედგება; კლიენტს მხოლოდ "new" ემატება
                        body = f'{snap.base_json},"new":{json.dumps(new, separators=(",", ":"))}}}'
                        yield f"id: {last_gen}\nevent: rank\ndata: {body}\n\n"
                    try:
                        await asyncio.wait_for(ev.wait(), SSE_HEARTBEAT_S)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
            finally:
                svc.hub.sse_count[ip] -= 1

        return StreamingResponse(
            gen(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
        )

    if WEB_DIR.is_dir():
        app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
    return app
