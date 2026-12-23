"""კოლექტორების ციკლები ყალბი HTTP სერვერის წინააღმდეგ (რეალურ API-ზე წვდომა ტესტებში არ გვაქვს)."""
import asyncio
import copy
import time
from datetime import datetime, timezone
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
    # The shared fixture has a fixed publishedAt, which ages out of the 7-day window over time.
    # Re-stamp it to "now" so the refresh path is exercised regardless of the current date.
    fresh = copy.deepcopy(YT)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for item in fresh["items"]:
        # Keep the deliberately malformed date as-is; only restamp the valid fixtures.
        if item["id"] != "badDate":
            item["snippet"]["publishedAt"] = now_iso

    def handler(req):
        calls.append(dict(req.url.params))
        assert req.url.params["key"] == "test-key"
        return httpx.Response(200, json=fresh)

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


def test_youtube_georgia_search_discovers_and_hydrates_targeted_videos(cfg):
    calls = []

    def handler(req):
        params = dict(req.url.params)
        calls.append((req.url.path, params))
        if req.url.path == "/youtube/v3/search":
            return httpx.Response(200, json={"items": [{"id": {"videoId": "abc123XYZ_-"}}]})
        if req.url.path == "/youtube/v3/videos":
            return httpx.Response(200, json={"items": [YT["items"][0]]})
        raise AssertionError(f"unexpected request: {req.url}")

    georgian = {**YT["items"][0], "id": "abc123XYZ_-",
                "snippet": {**YT["items"][0]["snippet"], "title": "ქართული ვიდეო", "description": "ტექსტი",
                            "defaultAudioLanguage": "ka"}}
    english = {**YT["items"][0], "id": "englishOnly1",
               "snippet": {**YT["items"][0]["snippet"], "title": "Big English video", "defaultAudioLanguage": "en"}}

    def handler(req):   # noqa: F811 — ჩანაცვლებული: ერთი ქართული და ერთი ინგლისური ვიდეო
        params = dict(req.url.params)
        calls.append((req.url.path, params))
        if req.url.path == "/youtube/v3/search":
            return httpx.Response(200, json={"items": [{"id": {"videoId": "abc123XYZ_-"}}, {"id": {"videoId": "englishOnly1"}}]})
        if req.url.path == "/youtube/v3/videos":
            return httpx.Response(200, json={"items": [georgian, english]})
        raise AssertionError(f"unexpected request: {req.url}")

    svc = make_svc(cfg, handler)

    async def go():
        RATE.configure("youtube", 0)
        col = YouTubeCollector(svc)
        return col, await col._search_georgia()

    col, n = run(go())
    assert n == 1 and len(calls) == 2                       # ინგლისური გაფილტრულია
    assert svc.db.one("SELECT COUNT(*) c FROM items WHERE external_id='englishOnly1'")["c"] == 0
    search_path, search = calls[0]
    assert search_path == "/youtube/v3/search"
    assert search["regionCode"] == "GE" and search["relevanceLanguage"] == "ka"
    assert search["order"] == "viewCount" and search["type"] == "video"
    from app.collectors.youtube import GEORGIA_GENRE_QUERIES
    assert search["q"] == GEORGIA_GENRE_QUERIES["news"][0]
    from app.collectors.youtube import GEORGIA_SEARCH_QUERIES
    assert len(GEORGIA_SEARCH_QUERIES) >= 25
    assert "ქართული ფეხბურთი" in GEORGIA_SEARCH_QUERIES
    assert "ქართული პოდკასტი" in GEORGIA_SEARCH_QUERIES
    assert "videoEmbeddable" not in search
    assert search["maxResults"] == "50"
    assert calls[1][0] == "/youtube/v3/videos" and calls[1][1]["id"] == "abc123XYZ_-,englishOnly1"
    row = svc.db.one("SELECT venue, views, likes, comments FROM items JOIN snapshots ON items.id=snapshots.item_id WHERE external_id='abc123XYZ_-'")
    assert row["venue"] == "საქართველო · YouTube პოპულარული"
    assert (row["views"], row["likes"], row["comments"]) == (1234567, 5000, 321)
    assert svc.db.get_meta("yt_search_quota_used") == "1"
    assert svc.quota.used() == 101                           # search 100 + videos.list 1 — იგივე ბიუჯეტიდან


def test_youtube_search_window_is_last_24_hours(cfg):
    import datetime as dt
    seen = {}

    def handler(req):
        if req.url.path == "/youtube/v3/search":
            seen.update(dict(req.url.params))
            return httpx.Response(200, json={"items": []})
        raise AssertionError("no hydrate expected for empty search")

    svc = make_svc(cfg, handler)

    async def go():
        RATE.configure("youtube", 0)
        return await YouTubeCollector(svc)._search_georgia()

    assert run(go()) == 0
    published_after = dt.datetime.fromisoformat(seen["publishedAfter"].replace("Z", "+00:00"))
    age = time.time() - published_after.timestamp()
    assert 24 * 3600 - 60 < age < 24 * 3600 + 60


def test_youtube_search_cost_counts_against_daily_budget(db):
    q = Quota(db, 250)
    assert q.spend_search() and q.spend_search()             # 200 ერთეული
    assert not q.spend_search()                              # 300 > 250 → უარი
    assert q.used() == 200
    assert db.get_meta("yt_search_quota_used") == "2"


def test_youtube_search_daily_call_limit(db):
    from app.collectors.youtube import SEARCH_DAILY_LIMIT
    q = Quota(db, 10_000_000)
    assert all(q.spend_search() for _ in range(SEARCH_DAILY_LIMIT))
    assert not q.spend_search()
    assert db.get_meta("yt_search_quota_used") == str(SEARCH_DAILY_LIMIT)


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


def test_youtube_quota_is_persisted_in_dedicated_table(db):
    q = Quota(db, 1000)
    now = 1_800_000_000
    assert q.spend(25, now=now)
    assert q.spend_search(now=now)
    daily = db.one("SELECT units FROM quota_usage WHERE service='youtube'")["units"]
    search = db.one("SELECT units FROM quota_usage WHERE service='youtube_search'")["units"]
    assert daily == 125                       # 25 + search 100 — ერთი ბიუჯეტი
    assert search == 1                        # ძიებების რაოდენობა ცალკე ითვლება
    # Legacy meta mirrors remain for backward compatibility with existing code/tests.
    assert db.get_meta("yt_quota_used") == "125"
    assert db.get_meta("yt_search_quota_used") == "1"


def test_reddit_cycle_fetches_arctic_shift_and_deduplicates(cfg):
    calls = []

    def handler(req):
        calls.append((req.url.host, req.url.path, dict(req.url.params), req.headers.get("authorization")))
        assert "pulsefeed" in req.headers["user-agent"]
        return httpx.Response(200, json={"data": [
            {"id": "post1", "title": "ქართული ამბები", "selftext": "თბილისის ამბავი",
             "author": "writer", "subreddit": "sakartvelo", "created_utc": 1781604000,
             "score": 12, "num_comments": 3, "over_18": False},
            {"id": "post2", "title": "Second post", "selftext": "",
             "author": "writer2", "subreddit": "sakartvelo", "created_utc": 1781604100,
             "score": 5, "num_comments": 1, "over_18": False},
        ]})

    svc = make_svc(cfg, handler, reddit_sources=("sakartvelo/hot",), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        n1 = await col.cycle()
        n2 = await col.cycle()
        return col, n1, n2

    col, n1, n2 = run(go())
    assert len(calls) == 2
    assert all(x[0] == "arctic-shift.photon-reddit.com" and x[1] == "/api/posts/search" for x in calls)
    assert calls[0][2]["subreddit"] == "sakartvelo" and calls[0][2]["limit"] == "50"
    assert calls[0][3] is None
    assert n1 == 2 and n2 == 2
    assert svc.db.one("SELECT COUNT(*) c FROM items")["c"] == 2
    assert col._err == 0 and col._ok == 2
    src = svc.db.one("SELECT last_polled FROM sources WHERE platform='reddit'")
    assert src["last_polled"] > 0



def test_additional_georgian_subreddits_use_the_deeper_archive_window(cfg):
    calls = []

    def handler(req):
        calls.append(dict(req.url.params))
        return httpx.Response(200, json={"data": []})

    svc = make_svc(cfg, handler, reddit_sources=("kartvelian/hot",), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        await col.cycle()
        return col

    col = run(go())
    assert len(calls) == 1
    assert calls[0]["subreddit"] == "kartvelian"
    assert calls[0]["limit"] == "50"
    assert int(calls[0]["after"]) <= int(time.time()) - 6 * 86400
    assert col._err == 0 and col._ok == 1

def test_reddit_422_retries_with_smaller_window(cfg):
    calls = []

    def handler(req):
        calls.append(dict(req.url.params))
        if len(calls) == 1:
            return httpx.Response(422, json={"data": None, "error": "Timeout. Maybe slow down a bit"})
        return httpx.Response(200, json={"data": []})

    svc = make_svc(cfg, handler, reddit_sources=("sakartvelo/hot",), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        await col.cycle()
        return col

    col = run(go())
    assert len(calls) == 2
    assert calls[0]["limit"] == "50"
    assert calls[1]["limit"] == "25"
    assert int(calls[1]["after"]) > int(calls[0]["after"])
    assert col._err == 0 and col._ok == 1


def test_reddit_only_polls_due_sources(cfg):
    calls = []

    def handler(req):
        calls.append((req.url.path, dict(req.url.params)))
        return httpx.Response(200, json={"data": []})

    svc = make_svc(cfg, handler, reddit_sources=("a/hot", "b/hot"), reddit_poll_s=3600)
    svc.db.execute("UPDATE sources SET last_polled=? WHERE external_id='a/hot'", (int(time.time()),))

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        await col.cycle()
        return col

    col = run(go())
    assert len(calls) == 1 and calls[0][0] == "/api/posts/search"
    assert calls[0][1]["subreddit"] == "b"
    assert col._err == 0 and col._ok == 1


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
    # Archive 403 is counted once; PullPush and the hot RSS fallbacks are tried, both fail, and nothing counts as ok.
    assert calls == ["/api/posts/search", "/reddit/search/submission/", "/r/a/hot.rss"] and col._err == 1 and col._ok == 0
    assert "403" in col.status.last_error
    assert "Arctic Shift" in col.status.note
    assert col.status.paused_until == 0


def test_reddit_uses_arctic_shift_without_auth(cfg):
    seen = []

    def handler(req):
        seen.append((req.url.host, req.url.path, req.headers.get("authorization")))
        return httpx.Response(200, json={"data": []})

    svc = make_svc(cfg, handler, reddit_sources=("a/hot",), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        await RedditCollector(svc).cycle()

    run(go())
    assert seen == [("arctic-shift.photon-reddit.com", "/api/posts/search", None)]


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

    assert {
        "sakartvelo/hot", "sakartvelo_ge/hot", "tbilisi/hot", "batumi/hot",
        "kartvelian/hot", "georgia_sakartvelo/hot", "realgeorgia/hot",
    } <= set(DEFAULT_REDDIT_SOURCES)
    monkeypatch.setenv("REDDIT_SOURCES", "AskCaucasus/hot")
    assert set(DEFAULT_REDDIT_SOURCES) | {"AskCaucasus/hot"} == set(load_config().reddit_sources)


def test_reddit_video_metadata_enrichment_stores_signed_streams_and_thumbnail(cfg):
    calls = []

    def handler(req):
        calls.append((req.url.host, req.url.path, req.headers.get("authorization")))
        if req.url.host == "arctic-shift.photon-reddit.com" and req.url.path == "/api/posts/search":
            return httpx.Response(200, json={"data": [{
                "id": "vid123", "title": "Reddit hosted video", "selftext": "description",
                "author": "creator", "subreddit": "sakartvelo",
                "created_utc": int(time.time()) - 120, "score": 42,
                "num_comments": 8, "over_18": False,
                "post_hint": "hosted:video", "url": "https://v.redd.it/vid123",
            }]})
        if req.url.host == "arctic-shift.photon-reddit.com" and req.url.path == "/api/posts/ids":
            return httpx.Response(200, json={"data": [{
                "id": "vid123", "post_hint": "hosted:video",
                "thumbnail": "https://b.thumbs.redditmedia.com/poster.jpg",
                "secure_media": {"reddit_video": {
                    "dash_url": "https://v.redd.it/vid123/DASHPlaylist.mpd?token=abc&amp;v=1",
                    "hls_url": "https://v.redd.it/vid123/HLSPlaylist.m3u8?token=xyz&amp;v=1",
                    "fallback_url": "https://v.redd.it/vid123/DASH_720.mp4?source=fallback",
                }},
            }]})
        raise AssertionError(f"unexpected request: {req.url}")

    svc = make_svc(cfg, handler, reddit_sources=("sakartvelo/hot",), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        await col.cycle()
        return col

    col = run(go())
    row = svc.db.one("SELECT type, thumb_url, embed_url, hls_url FROM items WHERE external_id='vid123'")
    assert row["type"] == "video"
    assert row["thumb_url"] == "https://b.thumbs.redditmedia.com/poster.jpg"
    assert row["embed_url"] == "https://v.redd.it/vid123/DASHPlaylist.mpd?token=abc&v=1"
    assert row["hls_url"] == "https://v.redd.it/vid123/HLSPlaylist.m3u8?token=xyz&v=1"
    assert len(calls) == 2 and calls[1][1] == "/api/posts/ids" and all(call[2] is None for call in calls)
    assert col._err == 0 and col._ok == 1


def test_reddit_external_link_post_uses_archive_preview_without_extra_search(cfg):
    calls = []

    def handler(req):
        calls.append((req.url.path, dict(req.url.params)))
        if req.url.path == "/api/posts/search":
            return httpx.Response(200, json={"data": [
                {"id": "article123", "title": "Tabletop Simulator update", "selftext": "",
                 "author": "writer", "subreddit": "gaming", "created_utc": int(time.time()) - 60,
                 "post_hint": "link", "url": "https://www.wargamer.com/tabletop-simulator/new-build"},
                {"id": "text123", "title": "Plain text linkless post", "selftext": "",
                 "author": "writer2", "subreddit": "gaming", "created_utc": int(time.time()) - 30},
            ]})
        if req.url.path == "/api/posts/ids":
            assert req.url.params["ids"] == "article123"
            return httpx.Response(200, json={"data": [{
                "id": "article123", "thumbnail": "https://www.wargamer.com/wp-content/sites/wargamer/2026/12/tabletop-simulator-550x309.jpg",
            }]})
        raise AssertionError(f"unexpected request: {req.url}")

    svc = make_svc(cfg, handler, reddit_sources=("gaming/hot",), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        await col.cycle()
        return col

    col = run(go())
    row = svc.db.one("SELECT thumb_url FROM items WHERE external_id='article123'")
    assert row["thumb_url"] == "https://www.wargamer.com/wp-content/sites/wargamer/2026/12/tabletop-simulator-550x309.jpg"
    assert [path for path, _ in calls] == ["/api/posts/search", "/api/posts/ids"]
    assert col._err == 0 and col._ok == 1


def test_georgia_search_covers_every_genre_once_per_day(cfg):
    from app.collectors.youtube import GEORGIA_GENRES, GEORGIA_GENRE_QUERIES
    queries = []

    def handler(req):
        if req.url.path == "/youtube/v3/search":
            queries.append(req.url.params["q"])
            return httpx.Response(200, json={"items": []})
        raise AssertionError("no hydrate for empty search")

    svc = make_svc(cfg, handler)

    async def go():
        RATE.configure("youtube", 0)
        col = YouTubeCollector(svc)
        for _ in range(len(GEORGIA_GENRES)):
            await col._search_georgia()

    run(go())
    owner = {q: g for g, qs in GEORGIA_GENRE_QUERIES.items() for q in qs}
    assert sorted(owner[q] for q in queries) == sorted(GEORGIA_GENRES)


def test_georgia_item_takes_search_genre_when_category_is_generic(cfg):
    from app.collectors.youtube import GEORGIA_GENRES
    video = {**YT["items"][0], "id": "sciVid00001",
             "snippet": {**YT["items"][0]["snippet"], "title": "ქართული მეცნიერება", "defaultAudioLanguage": "ka",
                         "categoryId": "24"}}

    def handler(req):
        if req.url.path == "/youtube/v3/search":
            return httpx.Response(200, json={"items": [{"id": {"videoId": "sciVid00001"}}]})
        return httpx.Response(200, json={"items": [video]})

    svc = make_svc(cfg, handler)

    async def go():
        RATE.configure("youtube", 0)
        col = YouTubeCollector(svc)
        col._georgia_query_index = GEORGIA_GENRES.index("science")
        await col._search_georgia()

    run(go())
    assert svc.db.one("SELECT genre FROM items WHERE external_id='sciVid00001'")["genre"] == "science"


def test_business_has_reddit_sources():
    from app.genres import genre_for_subreddit
    assert genre_for_subreddit("wallstreetbets") == "business"
    assert genre_for_subreddit("economics") == "business"


def test_reddit_uses_pullpush_when_archive_fails(cfg):
    seen = []

    def handler(req):
        seen.append(req.url.path)
        if req.url.path == "/api/posts/search":
            return httpx.Response(500)
        return httpx.Response(200, json={"data": [{
            "id": "pp1", "title": "Hello", "selftext": "", "score": 3, "created_utc": 1797000000,
            "author": "someone", "num_comments": 1, "subreddit": "a", "over_18": False,
            "url": "https://www.reddit.com/r/a/comments/pp1/hello/",
        }]})

    svc = make_svc(cfg, handler, reddit_sources=("a/hot",), reddit_poll_s=0)

    async def go():
        RATE.configure("reddit", 0)
        col = RedditCollector(svc)
        await col.cycle()
        return col

    col = run(go())
    assert seen[0] == "/api/posts/search" and "/reddit/search/submission/" in seen
    assert "/r/a/hot.rss" not in seen
    assert col._ok == 1
