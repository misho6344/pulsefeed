"""გაშვება: python -m app"""
import logging

import uvicorn

from .config import load_config
from .main import create_app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)      # URL-ები (API გასაღებით) ლოგში არ უნდა მოხვდეს
    cfg = load_config()
    app = create_app(cfg)
    print(f"\n  PulseFeed → http://{cfg.host}:{cfg.port}   ({'DEMO' if cfg.demo else 'live'})\n", flush=True)
    # access_log გამორთულია: IP-ები არასდროს იწერება
    uvicorn.run(app, host=cfg.host, port=cfg.port, access_log=False, log_level="info",
                proxy_headers=cfg.trust_proxy, forwarded_allow_ips="*" if cfg.trust_proxy else None)


if __name__ == "__main__":
    main()
