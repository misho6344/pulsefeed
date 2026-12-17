"""ჰოსტინგზე (Render) ყველა მომხმარებელი ერთი პროქსის IP-დან მოდის. X-Forwarded-For-ის გარეშე rate limit საერთო იქნებოდა."""
import socket
import threading
import time
from dataclasses import replace

import httpx
import uvicorn

from app.config import load_config
from app.main import create_app


def test_rate_limit_is_per_forwarded_client(cfg):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(replace(cfg, rate_ip_per_min=3), start_background=False)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", access_log=False,
                                        proxy_headers=True, forwarded_allow_ips="*"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(base + "/healthz", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    try:
        def hit(ip):
            return httpx.get(base + "/api/v1/feed", headers={"X-Forwarded-For": ip}).status_code
        assert [hit("203.0.113.1") for _ in range(4)] == [200, 200, 200, 429]
        assert hit("203.0.113.2") == 200                      # სხვა მომხმარებელი ლიმიტს არ იზიარებს
    finally:
        srv.should_exit = True
        t.join(timeout=10)


def test_empty_env_var_does_not_override_dotenv(monkeypatch, tmp_path):
    monkeypatch.setenv("YT_API_KEY", "")
    monkeypatch.setenv("TRUST_PROXY", "1")
    assert load_config().trust_proxy is True
    monkeypatch.setenv("YT_API_KEY", "from-env")
    assert load_config().yt_api_key == "from-env"


def test_render_defaults_are_applied_automatically(monkeypatch):
    for k in ("HOST", "TRUST_PROXY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("RENDER", "true")
    c = load_config()
    assert c.host == "0.0.0.0" and c.trust_proxy is True
    monkeypatch.delenv("RENDER")
    c = load_config()
    assert c.host == "127.0.0.1" and c.trust_proxy is False
