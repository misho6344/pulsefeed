"""Fast-start ASGI shell for Render.

Bind the public HTTP port before importing the data/collector stack. Static
assets are served immediately; API traffic is handed to the full application
once its background lifespan has been attached.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from pathlib import Path

from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.staticfiles import StaticFiles

log = logging.getLogger("pulsefeed.bootstrap")
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
DYNAMIC_PREFIXES = ("/api/", "/internal/", "/metrics", "/healthz")


class BootstrapApp:
    def __init__(self) -> None:
        self.static = StaticFiles(directory=str(WEB_DIR), html=True)
        self.inner = None
        self.stop_event: asyncio.Event | None = None
        self.init_task: asyncio.Task | None = None

    async def __call__(self, scope, receive, send):
        scope_type = scope.get("type")
        if scope_type == "lifespan":
            await self._lifespan(receive, send)
            return

        if scope_type != "http":
            if self.inner is not None:
                await self.inner(scope, receive, send)
            elif scope_type == "websocket":
                await send({"type": "websocket.close", "code": 1013})
            return

        path = scope.get("path", "/")
        if path.startswith(DYNAMIC_PREFIXES):
            inner = self.inner
            if inner is None:
                response = JSONResponse(
                    {"ok": False, "status": "initializing"},
                    status_code=503,
                    headers={"Retry-After": "2", "Cache-Control": "no-store"},
                )
                await response(scope, receive, send)
                return
            await inner(scope, receive, send)
            return

        async def secure_static_send(message):
            if message["type"] == "http.response.start":
                headers = {key.lower(): value for key, value in message.get("headers", [])}
                headers[b"cache-control"] = b"no-cache"
                headers[b"content-security-policy"] = (
                    b"default-src 'self'; img-src 'self' https: data:; "
                    b"style-src 'self'; script-src 'self' https://cdn.dashjs.org https://cdn.jsdelivr.net; "
                    b"connect-src 'self' https://v.redd.it; media-src 'self' blob: https://v.redd.it; "
                    b"frame-src https://www.youtube-nocookie.com https://www.redditmedia.com; "
                    b"base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
                )
                headers[b"x-content-type-options"] = b"nosniff"
                headers[b"referrer-policy"] = b"strict-origin-when-cross-origin"
                message = {**message, "headers": list(headers.items())}
            await send(message)

        try:
            await self.static(scope, receive, secure_static_send)
        except StarletteHTTPException as exc:
            # Unknown static paths (bots, typos) raise 404 inside StaticFiles;
            # answer them as 404 instead of an unhandled ASGI error (500).
            if exc.status_code != 404:
                raise
            response = PlainTextResponse("Not Found", status_code=404, headers={"Cache-Control": "no-store"})
            await response(scope, receive, send)

    async def _lifespan(self, receive, send):
        while True:
            message = await receive()
            message_type = message.get("type")
            if message_type == "lifespan.startup":
                self.stop_event = asyncio.Event()
                self.init_task = asyncio.create_task(self._load_full_app(), name="pulsefeed-full-app-loader")
                # Do not wait for remote DB or collector imports before Uvicorn
                # binds PORT. The static shell is already able to answer requests.
                await send({"type": "lifespan.startup.complete"})
            elif message_type == "lifespan.shutdown":
                if self.stop_event is not None:
                    self.stop_event.set()
                if self.init_task is not None:
                    self.init_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await self.init_task
                self.inner = None
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def _load_full_app(self):
        try:
            # Import the heavier FastAPI routes/services only after the public
            # socket is listening. DB creation/migrations remain off the loop.
            from .config import load_config
            from .main import create_app

            config = await asyncio.to_thread(load_config)
            inner = create_app(config)
            async with inner.router.lifespan_context(inner):
                self.inner = inner
                log.info("Full PulseFeed API attached; readiness is managed by its initializer")
                if self.stop_event is not None:
                    await self.stop_event.wait()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Full PulseFeed API failed to initialize")
        finally:
            self.inner = None


app = BootstrapApp()
