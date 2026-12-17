"""სრული ბილიკი რეალურ სერვერზე (დემო კოლექტორი → ingest → ranker → hub → SSE/HTTP)."""
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from app.collectors.demo import DemoCollector
from app.main import create_app


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(cfg, monkeypatch):
    from dataclasses import replace
    monkeypatch.setattr("app.ranking.MIN_DT_S", 1)
    monkeypatch.setattr(DemoCollector, "tick_s", 1.0)
    port = free_port()
    c = replace(cfg, demo=True, rank_interval_s=1, sse_max_per_ip=3, port=port)
    app = create_app(c)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(base + "/healthz", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield base
    srv.should_exit = True
    t.join(timeout=10)


def wait_for_items(base, timeout=25):
    end = time.time() + timeout
    while time.time() < end:
        d = httpx.get(base + "/api/v1/feed").json()
        if d["items"] and not d["provisional"]:
            return d
        time.sleep(0.5)
    raise AssertionError("დაფა ვერ შეივსო")


def read_events(resp, count, timeout=20):
    events, name, end = [], None, time.time() + timeout
    for line in resp.iter_lines():
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and name:
            events.append((name, json.loads(line.split(":", 1)[1])))
            name = None
            if len(events) >= count:
                return events
        if time.time() > end:
            break
    return events


def test_full_pipeline_and_sse(server):
    feed = wait_for_items(server)
    assert feed["total"] >= 3 and all(e["title"].startswith("[DEMO]") for e in feed["items"])

    with httpx.stream("GET", server + "/api/v1/stream", timeout=30) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = read_events(r, 2)
    assert len(events) == 2 and all(n == "rank" for n, _ in events)
    first, second = events[0][1], events[1][1]
    assert first["ids"] and len(first["new"]) == len(first["ids"])          # პირველი შეტყობინება სრულია
    assert second["gen"] > first["gen"]
    assert set(first["stats"]) == {str(i) for i in first["ids"]}


def test_sse_filter_and_connection_cap(server):
    wait_for_items(server)
    opened = []
    try:
        for _ in range(3):
            cm = httpx.stream("GET", server + "/api/v1/stream?platforms=reddit", timeout=30)
            resp = cm.__enter__()
            opened.append((cm, resp))
            assert resp.status_code == 200
        with httpx.stream("GET", server + "/api/v1/stream", timeout=10) as r4:
            assert r4.status_code == 429
        ev = read_events(opened[0][1], 1)
        assert ev and all(i for i in ev[0][1]["ids"])
        assert all(e["platform"] == "reddit" for e in ev[0][1]["new"])
    finally:
        for cm, _ in opened:
            cm.__exit__(None, None, None)
    # კავშირების დახურვის შემდეგ ადგილი თავისუფლდება
    time.sleep(1.5)
    with httpx.stream("GET", server + "/api/v1/stream", timeout=10) as r5:
        assert r5.status_code == 200


def test_platform_status_shows_demo(server):
    wait_for_items(server)
    p = httpx.get(server + "/api/v1/platforms").json()
    names = {x["platform"] for x in p["platforms"]}
    assert {"youtube", "reddit"} <= names
    m = httpx.get(server + "/metrics").text
    assert "pulsefeed_items_ingested_total" in m and "discovery_to_feed_latency" in m
