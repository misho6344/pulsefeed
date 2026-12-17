import asyncio
import json

import httpx
from app import probe


def test_parsers():
    page = {"props": {"pageProps": {"timeline": {"entries": [{"content": {"tweet": {"favorite_count": 5, "reply_count": 1, "created_at": "x"}}}]}}}}
    html = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(page) + "</script>"
    assert probe._x_synd(html) == "1 tweets; fields: created_at,favorite_count,reply_count"
    assert probe._x_synd("<html></html>") == "no __NEXT_DATA__"
    assert probe._ig_profile("not json") == "unexpected json shape"
    assert probe._json_len("[1,2]").startswith("json list/obj ok (2")


def test_run_probe_records_failures(monkeypatch):
    async def fake_get(self, url, headers=None):
        if "instagram" in url:
            raise httpx.ConnectError("boom")
        return httpx.Response(403 if "facebook" in url else 200, text="[]", request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    out = asyncio.run(probe.run_probe(pause_s=0))
    rows = {(r["platform"], r["target"]): r for r in out["results"]}
    assert len(out["results"]) == len(probe.TARGETS)
    assert all(r["status"] is None and "ConnectError" in r["error"] for r in out["results"] if r["platform"] == "instagram")
    assert all(r["status"] == 403 for r in out["results"] if r["platform"] == "facebook")
    assert any(r["status"] == 200 for r in rows.values())


def test_peek_and_targets():
    out = probe._peek("<html><title>Log in</title><script>x=1</script><body>Hello <b>world</b></body></html>")
    assert "title='Log in'" in out and "login_words=True" in out and "x=1" not in out and "Hello world" in out
    assert not any(t[0].startswith("ref-") for t in probe.TARGETS)
