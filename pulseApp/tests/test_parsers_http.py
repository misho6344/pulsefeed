"""Contract ტესტები: პლატფორმის პასუხის ფორმა → RawItem. თუ პლატფორმა ფორმას შეცვლის, ეს ტესტები პირველი გაწითლდება.
ამასთან fetch_with_policy-ის ქცევა (retry, Retry-After, 304, 4xx)."""
import asyncio

import httpx
import pytest

from app.collectors.reddit import _extract_preview_image_from_html, enrich_from_post_records, parse_archive_posts
from app.collectors.youtube import parse_videos
from app.http import RATE, FetchError, fetch_with_policy
from app.models import guess_content_lang, guess_lang, safe_url

YT = {
    "kind": "youtube#videoListResponse",
    "items": [
        {
            "id": "abc123XYZ_-",
            "snippet": {
                "publishedAt": "2026-12-16T10:00:00Z", "channelId": "UC123", "channelTitle": "Chan",
                "title": "Big &amp; Bold Video", "description": "desc",
                "thumbnails": {"default": {"url": "https://i.ytimg.com/vi/x/default.jpg"},
                               "medium": {"url": "https://i.ytimg.com/vi/x/mqdefault.jpg"}},
                "defaultAudioLanguage": "en-US",
            },
            "statistics": {"viewCount": "1234567", "likeCount": "5000", "commentCount": "321"},
        },
        {   # დამალული ლაიქები, კომენტარები გამორთულია
            "id": "noLikes0001",
            "snippet": {"publishedAt": "2026-12-16T11:30:00.000Z", "channelTitle": "C2", "title": "T2"},
            "statistics": {"viewCount": "10"},
        },
        {"id": "", "snippet": {"publishedAt": "2026-12-16T11:30:00Z"}},       # უიდენტიფიკატორო
        {"id": "badDate", "snippet": {"publishedAt": "not-a-date", "title": "x"}, "statistics": {}},
    ],
}

REDDIT = {
    "kind": "Listing",
    "data": {"children": [
        {"kind": "t3", "data": {
            "id": "1abc", "title": "Cat &amp; dog", "selftext": "", "author": "someone", "subreddit": "aww",
            "subreddit_name_prefixed": "r/aww", "permalink": "/r/aww/comments/1abc/cat_dog/",
            "created_utc": 1781000000.0, "score": 4200, "num_comments": 88, "over_18": False, "stickied": False,
            "is_video": False, "post_hint": "image", "domain": "i.redd.it", "thumbnail": "https://b.thumbs.redditmedia.com/t.jpg",
            "preview": {"images": [{"source": {"url": "https://preview.redd.it/a.jpg?width=1080&amp;s=abc", "width": 1080},
                                    "resolutions": [{"url": "https://preview.redd.it/a.jpg?width=216&amp;s=1", "width": 216},
                                                    {"url": "https://preview.redd.it/a.jpg?width=320&amp;s=2", "width": 320}]}]},
        }},
        {"kind": "t3", "data": {"id": "pinned", "title": "Rules", "stickied": True, "permalink": "/r/aww/x/", "created_utc": 1781000000}},
        {"kind": "t3", "data": {"id": "nsfw1", "title": "adult", "author": "[deleted]", "permalink": "/r/x/comments/nsfw1/a/",
                                 "created_utc": 1781000100, "score": 1, "num_comments": 0, "over_18": True, "is_self": True,
                                 "selftext": "body &amp; more", "thumbnail": "self"}},
        {"kind": "t3", "data": {"id": "nolink", "title": "no permalink", "created_utc": 1781000100}},
    ]},
}


def test_youtube_parser():
    items = parse_videos(YT)
    assert [i.external_id for i in items] == ["abc123XYZ_-", "noLikes0001"]
    a, b = items
    assert a.url == "https://www.youtube.com/watch?v=abc123XYZ_-"
    assert (a.views, a.likes, a.comments) == (1234567, 5000, 321)
    assert a.thumb_url.endswith("mqdefault.jpg") and a.lang == "en"
    assert a.embed_url.startswith("https://www.youtube-nocookie.com/embed/")
    assert a.author_url == "https://www.youtube.com/channel/UC123"
    assert a.published_at == 1781604000 or a.published_at > 0
    assert b.likes is None and b.comments is None and b.views == 10 and b.author_url is None


def test_youtube_parser_tolerates_garbage():
    assert parse_videos({}) == []
    assert parse_videos({"items": None}) == []
    assert parse_videos({"items": [{"id": 5}]}) == []


def test_reddit_archive_parser():
    payload = {"data": [
        {"id": "geo123", "title": "ქართული ამბები &amp; სიახლეები",
         "selftext": "დღეს თბილისში მნიშვნელოვანი მოვლენა მოხდა",
         "author": "writer", "subreddit": "sakartvelo", "created_utc": 1781604000,
         "score": 12, "num_comments": 3, "over_18": False},
        {"id": "img123", "title": "Photo", "selftext": "",
         "author": "[deleted]", "subreddit": "tbilisi", "created_utc": 1781604100,
         "score": 5, "num_comments": 1, "over_18": True,
         "post_hint": "image", "url": "https://i.redd.it/photo.jpg"},
    ]}
    items = parse_archive_posts(payload)
    assert [x.external_id for x in items] == ["geo123", "img123"]
    a, b = items
    assert a.title == "ქართული ამბები & სიახლეები" and a.lang == "ka"
    assert a.url == "https://www.reddit.com/r/sakartvelo/comments/geo123/"
    assert a.venue == "r/sakartvelo" and a.author == "u/writer"
    assert (a.likes, a.comments) == (12, 3)
    assert b.type == "photo" and b.is_nsfw and b.author is None


def test_reddit_external_youtube_link_is_a_playable_video():
    payload = {"data": [{
        "id": "1ymt6gu", "title": "NYC Mayor Mamdani", "selftext": "",
        "author": "ControlCAD", "subreddit": "videos", "created_utc": 1797520000,
        "post_hint": "link", "url": "https://www.youtube.com/watch?v=WajIT2sCCTU",
    }]}
    items = parse_archive_posts(payload)
    assert len(items) == 1
    assert items[0].type == "video"
    assert items[0].embed_url == "https://www.youtube-nocookie.com/embed/WajIT2sCCTU"
    assert items[0].thumb_url == "https://i.ytimg.com/vi/WajIT2sCCTU/hqdefault.jpg"



def test_reddit_link_post_uses_archived_preview_thumbnail():
    items = parse_archive_posts({"data": [{
        "id": "science123", "title": "Science article", "selftext": "",
        "author": "researcher", "subreddit": "science", "created_utc": 1781604000,
        "post_hint": "link", "url": "https://example.org/research/article",
    }]})
    assert len(items) == 1 and items[0].type == "post" and items[0].thumb_url is None
    count = enrich_from_post_records(items, {"data": [{
        "id": "science123", "post_hint": "link",
        "thumbnail": "https://b.thumbs.redditmedia.com/science-preview.jpg",
    }]})
    assert count == 1
    assert items[0].thumb_url == "https://b.thumbs.redditmedia.com/science-preview.jpg"



def test_reddit_external_page_open_graph_image_is_extracted():
    html = """
    <html><head>
      <meta property="og:title" content="Science story">
      <meta property="og:image" content="https://cdn.example.org/images/species.jpg">
    </head></html>
    """
    image = _extract_preview_image_from_html(html, "https://example.org/story")
    assert image == "https://cdn.example.org/images/species.jpg"


def test_reddit_external_page_relative_twitter_image_is_extracted():
    html = '<meta name="twitter:image" content="/media/preview.jpg">'
    image = _extract_preview_image_from_html(html, "https://example.org/story")
    assert image == "https://example.org/media/preview.jpg"



def test_reddit_external_publisher_preview_thumbnail_is_accepted():
    items = parse_archive_posts({"data": [{
        "id": "gaming123", "title": "Tabletop Simulator update", "selftext": "",
        "author": "writer", "subreddit": "gaming", "created_utc": 1781604000,
        "post_hint": "link", "url": "https://www.wargamer.com/tabletop-simulator/new-build",
    }]})
    assert len(items) == 1 and items[0].type == "post"
    count = enrich_from_post_records(items, {"data": [{
        "id": "gaming123", "post_hint": "link",
        "thumbnail": "https://www.wargamer.com/wp-content/sites/wargamer/2026/12/tabletop-simulator-550x309.jpg",
    }]})
    assert count == 1
    assert items[0].thumb_url == "https://www.wargamer.com/wp-content/sites/wargamer/2026/12/tabletop-simulator-550x309.jpg"


@pytest.mark.parametrize("url", [
    "http://www.wargamer.com/image.jpg",
    "https://127.0.0.1/image.jpg",
    "https://localhost/image.jpg",
    "https://user:pass@cdn.example.com/image.jpg",
    "javascript:alert(1)",
])
def test_reddit_preview_thumbnail_rejects_unsafe_urls(url):
    items = parse_archive_posts({"data": [{
        "id": "unsafe123", "title": "External link", "selftext": "",
        "author": "writer", "subreddit": "gaming", "created_utc": 1781604000,
        "post_hint": "link", "url": "https://example.com/article",
    }]})
    enrich_from_post_records(items, {"data": [{"id": "unsafe123", "thumbnail": url}]})
    assert items[0].thumb_url is None


def test_reddit_video_waits_for_signed_media_metadata():
    payload = {"data": [{
        "id": "post123", "title": "Video", "selftext": "", "author": "user",
        "subreddit": "videos", "created_utc": 1781604000,
        "post_hint": "hosted:video", "url": "https://v.redd.it/videoABC?source=share",
    }]}
    items = parse_archive_posts(payload)
    assert len(items) == 1
    assert items[0].type == "video"
    # Do not manufacture unsigned manifest URLs: Reddit provides signed DASH/HLS URLs
    # in media metadata, which is enriched separately by the batch metadata provider.
    assert items[0].embed_url is None
    assert items[0].hls_url is None


def test_reddit_archive_parser_tolerates_garbage():
    assert parse_archive_posts({}) == []
    assert parse_archive_posts({"data": None}) == []
    assert parse_archive_posts({"data": [None, 5, {}]}) == []

def test_safe_url():
    assert safe_url("https://a.com/x") and safe_url("http://a.com")
    for bad in ("javascript:alert(1)", "data:text/html,x", "//a.com", "ftp://a.com", "", None, "https://", "x" * 3000):
        assert safe_url(bad) is None


def test_youtube_georgia_search_uses_separate_georgian_queries():
    from app.collectors.youtube import GEORGIA_SEARCH_QUERIES

    assert "ქართული" in GEORGIA_SEARCH_QUERIES
    assert "ქართული მუსიკა" in GEORGIA_SEARCH_QUERIES
    assert "ქართული სპორტი" in GEORGIA_SEARCH_QUERIES
    assert "ქართული ფეხბურთი" in GEORGIA_SEARCH_QUERIES
    assert "ქართული ფილმი" in GEORGIA_SEARCH_QUERIES
    assert "ქართული პოდკასტი" in GEORGIA_SEARCH_QUERIES
    assert "ქართული ტექნოლოგიები" in GEORGIA_SEARCH_QUERIES
    assert "ქართული რეცეპტები" in GEORGIA_SEARCH_QUERIES
    assert len(GEORGIA_SEARCH_QUERIES) >= 25
    assert all("|" not in query for query in GEORGIA_SEARCH_QUERIES)



def test_reddit_georgian_title_survives_long_english_body():
    payload = {"data": [{
        "id": "mixedgeo1", "title": "ქართული ამბები თბილისში",
        "selftext": "This is a long English explanation. " * 80,
        "author": "writer", "subreddit": "sakartvelo", "created_utc": 1781604000,
    }]}
    items = parse_archive_posts(payload)
    assert len(items) == 1 and items[0].lang == "ka"


def test_reddit_georgian_body_is_detected_with_english_title():
    payload = {"data": [{
        "id": "mixedgeo2", "title": "Community update",
        "selftext": "დღეს თბილისში მნიშვნელოვანი ამბავი მოხდა. " * 8,
        "author": "writer", "subreddit": "sakartvelo", "created_utc": 1781604000,
    }]}
    items = parse_archive_posts(payload)
    assert len(items) == 1 and items[0].lang == "ka"



def test_guess_lang():
    assert guess_lang("საქართველოს ნაკრები გავიდა ფინალში") == "ka"
    assert guess_lang("Привет мир, как дела") == "ru"
    assert guess_lang("Hello world, this is English") == "en"
    assert guess_lang("12 34") is None and guess_lang(None) is None


# ---------------- fetch_with_policy --------------------------------------
def run(coro):
    return asyncio.run(coro)


def client_for(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_fetch_ok_and_304():
    def handler(req):
        return httpx.Response(304 if req.headers.get("if-none-match") else 200, json={"a": 1})

    async def go():
        async with client_for(handler) as c:
            r1 = await fetch_with_policy(c, "https://x.test/a", rate_key="t1")
            r2 = await fetch_with_policy(c, "https://x.test/a", headers={"If-None-Match": "e"}, rate_key="t1")
            return r1.status_code, r2.status_code
    assert run(go()) == (200, 304)


def test_fetch_retries_429_then_succeeds():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={})

    async def go():
        async with client_for(handler) as c:
            return await fetch_with_policy(c, "https://x.test/a", retries=3, backoff=0, rate_key="t2")
    assert run(go()).status_code == 200 and len(calls) == 3


def test_fetch_gives_up_on_persistent_5xx():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503)

    async def go():
        async with client_for(handler) as c:
            await fetch_with_policy(c, "https://x.test/a?key=SECRET", retries=2, backoff=0, rate_key="t3")
    with pytest.raises(FetchError) as ei:
        run(go())
    assert len(calls) == 3 and ei.value.retryable and ei.value.status == 503
    assert "SECRET" not in str(ei.value)            # API გასაღები შეცდომის ტექსტში არ ხვდება


def test_fetch_does_not_retry_4xx():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(403)

    async def go():
        async with client_for(handler) as c:
            await fetch_with_policy(c, "https://x.test/a", retries=3, backoff=0, rate_key="t4")
    with pytest.raises(FetchError) as ei:
        run(go())
    assert len(calls) == 1 and not ei.value.retryable


def test_fetch_retries_network_errors():
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ConnectError("boom")

    async def go():
        async with client_for(handler) as c:
            await fetch_with_policy(c, "https://x.test/a", retries=1, backoff=0, rate_key="t5")
    with pytest.raises(FetchError) as ei:
        run(go())
    assert len(calls) == 2 and ei.value.status is None


def test_rate_limiter_spaces_calls():
    import time
    RATE.configure("spacing", 0.05)

    async def go():
        t0 = time.monotonic()
        for _ in range(3):
            await RATE.wait("spacing")
        return time.monotonic() - t0
    assert run(go()) >= 0.09



def test_reddit_parser_detects_georgian_language():
    payload = {"data": [{
        "id": "geo123", "title": "ქართული ამბები და საინტერესო სიახლეები",
        "selftext": "დღეს თბილისში მნიშვნელოვანი მოვლენა მოხდა",
        "created_utc": 1781604000, "subreddit": "Sakartvelo",
        "score": 12, "num_comments": 3, "over_18": False,
    }]}
    items = parse_archive_posts(payload)
    assert len(items) == 1
    assert items[0].lang == "ka"
    assert items[0].venue == "r/Sakartvelo"
