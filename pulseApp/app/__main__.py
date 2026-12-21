"""Start the fast HTTP shell first; the full API loads after the socket is open."""
import logging
import os

import uvicorn

from .bootstrap import app
from .config import load_config


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    cfg = load_config()
    on_render = bool(os.environ.get("RENDER"))
    host = "0.0.0.0" if on_render else cfg.host
    port = int(os.environ.get("PORT", "10000" if on_render else str(cfg.port)))
    print(f"\n  PulseFeed → http://{host}:{port}   ({'DEMO' if cfg.demo else 'live'})\n", flush=True)

    # Bind immediately. The bootstrap app defers all DB, collector and ranker
    # imports/initialization until after this listener is accepting HTTP traffic.
    uvicorn.run(
        app,
        host=host,
        port=port,
        access_log=False,
        log_level="info",
        proxy_headers=cfg.trust_proxy,
        forwarded_allow_ips="*" if cfg.trust_proxy else None,
    )


if __name__ == "__main__":
    main()
