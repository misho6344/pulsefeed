"""კოლექტორების ციკლები ყალბი HTTP სერვერის წინააღმდეგ (რეალურ API-ზე წვდომა ტესტებში არ გვაქვს)."""
import asyncio
import time
from dataclasses import replace

import httpx
import pytest

from app.collectors.base import BaseCollector, CycleFailed
from app.collectors.reddit import RedditCollector
from app.collectors.youtube import Quota, YouTubeCollector
from app.http import RATE
from app.services import Services
from tests.test_parsers_http import REDDIT, YT


def make_svc(cfg, handler, **over):
    svc = Services(replace(cfg, **over))
    svc.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return svc


def run(coro):
    return asyncio.run(coro)


def test_youtube_cycle_discovers_refreshes_and_spends_quota(cfg):
    calls = []

    def handler(req):
        calls.append(dict(req.url.params))
        assert req.url.params["key"] == "test-key"
        return httpx.Response(200, json=YT)

    svc = make_svc(cfg, handler, yt_regions=("US", "GE"))

    async def go():
        RATE.configure("youtube", 0)
        col = YouTubeCollector(svc)
        col._next_refresh = 0
        n = await col.cycle()
        return col, n

    col, n = run(go())
    assert [c.get("regionCode") for c in calls[:2]] == ["US", "GE"] and "chart" in calls[0]
    assert "maxResults" not in calls[2]            # videos.list: maxResults + id → 400
    assert "id" in calls[2] and set(calls[2]["id"].split(",")) == {"abc123XYZ_-", "noLikes0001"}
    assert len(calls) == 3 and svc.quota.used() == 3
    assert svc.db.one("SELECT COUNT(*) c FROM items")["c"] == 2          # ორი რეგიონი, იგივე ვიდეოები → დუბლი არ არის
    assert svc.db.one("SELECT COUNT(*) c FROM snapshots")["c"] >= 2
    assert n == 6 and col.status.extra["quota_used"] == 3


def test_youtube_respects_budget(cfg):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, json=YT)

    svc = make_svc(cfg, handler, yt_regions=("US", "GE", "DE"), yt_daily_budget=2)

    async def go():
        RATE.configure("youtube", 0)
        col = YouTubeCollector(svc)
        col._next_refresh = time.time() + 999
        await col.cycle()
        return col

    col = run(go())
    assert len(calls) == 2 and svc.quota.used() == 2
    assert "ბიუჯეტი" in col.status.note


def test_youtube_403_marks_quota_exhausted(cfg):
    svc = make_svc(cfg, lambda req: httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}}),
                   yt_regions=("US", "GE"))

    async def go():
        RATE.configure("youtube", 0)
        col = YouTubeCollector(svc)
        col._next_refresh = time.time() + 999
        await col.cycle()
        return col

    col = run(go())
    assert svc.quota.used() >= svc.quota.budget            # შემდეგი ზარები აღარ გავა
    assert col._err >= 1 and "403" in col.status.last_error


def test_youtube_without_key_is_disabled(cfg):
    svc = make_svc(cfg, lambda r: httpx.Response(200, json=YT), yt_api_key="")
    col = YouTubeCollector(svc)
    assert col.available() is False and "YT_API_KEY" in col.status.note
    run(col.run_forever())                      # მაშინვე სრულდება და არ ეკიდება
    assert col.status.enabled is False


def test_quota_resets_on_new_pacific_day(db):
    q = Quota(db, 100)
    d1 = 1_800_000_000
    assert q.spend(60, now=d1) and not q.spend(60, now=d1)
    assert q.used(now=d1 + 2 * 86400) == 0
    assert q.spend(60, now=d1 + 2 * 86400)


def test_reddit_cycle_ingests_then_uses_etag(cfg):
    seen_headers = []

    def handler(req):
        seen_headers.append(req.headers.get("if-none-match"))
        assert "pulsefeed" in req.headers["user-agent"]
        if req.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, json=REDDIT, headers={"ETag": '"v1"'})

    svc = make_svc(cfg, handler, reddit_sources=("aww/hot",), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        n1 = await col.cycle()
        n2 = await col.cycle()
        return col, n1, n2

    col, n1, n2 = run(go())
    assert seen_headers == [None, '"v1"'] and n1 == 2 and n2 == 0
    assert svc.db.one("SELECT COUNT(*) c FROM items")["c"] == 2
    assert col._err == 0 and col._ok == 2
    src = svc.db.one("SELECT etag, last_polled FROM sources WHERE platform='reddit'")
    assert src["etag"] == '"v1"' and src["last_polled"] > 0


def test_reddit_only_polls_due_sources(cfg):
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, json={"data": {"children": []}})    # ცარიელი პასუხი ≠ შეცდომა

    svc = make_svc(cfg, handler, reddit_sources=("a/hot", "b/hot"), reddit_poll_s=3600)
    svc.db.execute("UPDATE sources SET last_polled=? WHERE external_id='a/hot'", (int(time.time()),))

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        await col.cycle()
        return col

    col = run(go())
    assert calls == ["/r/b/hot.json"] and col._err == 0 and col._ok == 1


def test_reddit_failures_are_counted_not_raised(cfg):
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(403)

    svc = make_svc(cfg, handler, reddit_sources=("a/hot", "b/hot"), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        await col.cycle()
        return col

    col = run(go())
    # 403-ზე ციკლი წყდება პირველივე წყაროზე — დანარჩენებს აღარ ვაწვებით
    assert len(calls) == 1 and col._err == 1 and col._ok == 0 and "403" in col.status.last_error
    assert "REDDIT_CLIENT_ID" in col.status.note
    assert col.status.paused_until > time.time() + 5 * 3600        # მკაცრი ბლოკი → 6 სთ პაუზა


def test_reddit_uses_oauth_when_configured(cfg):
    seen = []

    def handler(req):
        seen.append((req.url.host, req.headers.get("authorization")))
        if req.url.path == "/api/v1/access_token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(200, json={"data": {"children": []}})

    svc = make_svc(cfg, handler, reddit_sources=("a/hot",), reddit_poll_s=0,
                   reddit_client_id="id", reddit_client_secret="sec")

    async def go():
        RATE.configure("reddit", 0)
        await RedditCollector(svc).cycle()

    run(go())
    assert seen[-1] == ("oauth.reddit.com", "bearer tok")


def test_sources_seeding_is_idempotent_and_deactivates_removed(cfg):
    svc = Services(replace(cfg, reddit_sources=("a/hot", "b/hot"), yt_regions=("US",)))
    svc.seed_sources()
    assert svc.db.one("SELECT COUNT(*) c FROM sources WHERE active=1")["c"] == 3
    svc.cfg = replace(svc.cfg, reddit_sources=("a/hot",))
    svc.seed_sources()
    assert svc.db.one("SELECT COUNT(*) c FROM sources WHERE active=1")["c"] == 2


# ----------------- circuit breaker -------------------------------------
class Boom(BaseCollector):
    platform = "boom"
    tick_s = 0.0

    def __init__(self, svc, fail=True):
        super().__init__(svc)
        self.fail, self.runs = fail, 0

    async def cycle(self):
        self.runs += 1
        if self.fail:
            raise RuntimeError("nope")
        self.mark(True)
        return 0


def test_three_failures_pause_the_collector_and_others_unaffected(cfg):
    svc = Services(cfg)

    async def go():
        bad, good = Boom(svc), Boom(svc, fail=False)
        good.platform = "fine"
        t1 = asyncio.create_task(bad.run_forever())
        t2 = asyncio.create_task(good.run_forever())
        await asyncio.sleep(0.3)
        t1.cancel(); t2.cancel()
        await asyncio.gather(t1, t2, return_exceptions=True)
        return bad, good

    bad, good = run(go())
    assert bad.runs == 3 and bad.status.paused_until > time.time() + 800     # 3 ცდა, მერე 15 წუთი პაუზა
    assert good.runs > 10 and good.status.last_ok > 0


def test_cycle_where_every_request_failed_counts_as_failure(cfg):
    svc = Services(cfg)

    class AllErr(Boom):
        async def cycle(self):
            self.mark(False, "http 500")
            return 0

    async def go():
        c = AllErr(svc)
        t = asyncio.create_task(c.run_forever())
        await asyncio.sleep(0.2)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        return c

    c = run(go())
    assert c.status.paused_until > 0 and "http 500" in c.status.last_error


def test_youtube_category_discovery_and_unsupported_charts(cfg):
    calls = []

    def handler(req):
        p = dict(req.url.params)
        calls.append(p)
        if p.get("videoCategoryId") == "25" and p.get("regionCode") == "GB":     # ამ რეგიონში ჩარტი არ არსებობს
            return httpx.Response(400, json={"error": {"errors": [{"reason": "videoChartNotFound"}]}})
        return httpx.Response(200, json=YT)

    svc = make_svc(cfg, handler, yt_regions=(), yt_categories=("10", "25"), yt_category_regions=("US", "GB"))

    async def go():
        RATE.configure("youtube", 0)
        col = YouTubeCollector(svc)
        col._next_category = 0
        col._next_discover = col._next_refresh = time.time() + 999
        await col.cycle()
        col._next_category = 0
        await col.cycle()                                   # მეორე ციკლზე ხელმიუწვდომელი ჩარტი აღარ იკითხება
        return col

    col = run(go())
    cats = [(c["regionCode"], c["videoCategoryId"]) for c in calls]
    assert cats[:4] == [("US", "10"), ("US", "25"), ("GB", "10"), ("GB", "25")]
    assert cats[4:] == [("US", "10"), ("US", "25"), ("GB", "10")]       # (GB,25) გამოტოვებულია
    assert all("maxResults" in c for c in calls)
    assert col._err == 0 and col.status.note == ""                    # 400 ჩარტზე შეცდომად არ ითვლება
    assert svc.db.one("SELECT COUNT(*) c FROM items")["c"] == 2


def test_discovery_pauses_at_80_percent_but_refresh_continues(cfg):
    calls = []

    def handler(req):
        calls.append(dict(req.url.params))
        return httpx.Response(200, json=YT)

    svc = make_svc(cfg, handler, yt_regions=("US",), yt_categories=("10",), yt_category_regions=("US",), yt_daily_budget=10)
    assert svc.quota.spend(9)                                   # 90% დახარჯულია

    async def go():
        RATE.configure("youtube", 0)
        col = YouTubeCollector(svc)
        col._next_discover = col._next_category = 0
        col._next_refresh = 0
        svc.db.execute("INSERT INTO items (platform, external_id, url, type, published_at, first_seen_at) VALUES ('youtube','abc','https://x.test','video',?,?)",
                       (int(time.time()) - 60, int(time.time()) - 60))
        await col.cycle()
        return col

    col = run(go())
    assert all("chart" not in c for c in calls) and any("id" in c for c in calls)     # აღმოჩენა არ იყო, განახლება იყო
    assert "80%" in col.status.note



def test_default_youtube_category_regions_include_georgia():
    from app.config import Config

    assert "GE" in Config().yt_regions
    assert "GE" in Config().yt_category_regions



def test_default_reddit_sources_include_georgian_communities(monkeypatch):
    from app.config import DEFAULT_REDDIT_SOURCES, load_config

    assert {"sakartvelo/hot", "sakartvelo_ge/hot", "tbilisi/hot", "batumi/hot"} <= set(DEFAULT_REDDIT_SOURCES)
    monkeypatch.setenv("REDDIT_SOURCES", "AskCaucasus/hot")
    assert set(DEFAULT_REDDIT_SOURCES) | {"AskCaucasus/hot"} == set(load_config().reddit_sources)
