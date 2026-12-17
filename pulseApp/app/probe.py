"""ერთჯერადი დიაგნოსტიკა: რომელ გასაღებ-გარეშე საჯარო endpoint-ებზე აქვს ამ სერვერის IP-ს წვდომა.
გაშვება სტარტზე (Render-ზე), შედეგი: ლოგი + GET /api/v1/probe. შემდეგ კოლექტორების არჩევას ამ შედეგით ვწყვეტთ.
ყოველი მოთხოვნა ერთჯერადია, მცირე და თავაზიანი (პაუზა მოთხოვნებს შორის)."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time

import httpx

log = logging.getLogger("pulsefeed.probe")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
IG_APP_ID = "936619743392459"


def _x_synd(body: str) -> str:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', body, re.S)
    if not m:
        return "no __NEXT_DATA__"
    try:
        entries = json.loads(m.group(1))["props"]["pageProps"]["timeline"]["entries"]
    except (ValueError, KeyError, TypeError):
        return "unexpected json shape"
    tw = [e["content"]["tweet"] for e in entries if isinstance(e.get("content"), dict) and "tweet" in e["content"]]
    if not tw:
        return "0 tweets"
    keys = sorted(k for k in ("favorite_count", "reply_count", "retweet_count", "quote_count", "created_at") if k in tw[0])
    return f"{len(tw)} tweets; fields: {','.join(keys)}"


def _ig_profile(body: str) -> str:
    try:
        u = json.loads(body)["data"]["user"]
        edges = u["edge_owner_to_timeline_media"]["edges"]
        return f"{len(edges)} posts; followers={u['edge_followed_by']['count']}"
    except (ValueError, KeyError, TypeError):
        return "unexpected json shape"


def _count(pattern: str):
    return lambda body: f"{len(re.findall(pattern, body))} matches of /{pattern}/"


def _peek(body: str) -> str:
    """გვერდის დიაგნოზი: title, ლოგინის ნიშნები, ტექსტის დასაწყისი სკრიპტების გარეშე."""
    t = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", body, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()[:160]
    login = bool(re.search(r"log in|login|sign up|შესვლა", body[:200000], re.I))
    return f"title={t.group(1).strip()[:60] if t else None!r}; login_words={login}; text={text!r}"


def _json_len(body: str) -> str:
    try:
        d = json.loads(body)
        return f"json list/obj ok ({len(d) if hasattr(d, '__len__') else '?'} entries)"
    except ValueError:
        return "not json"


# (პლატფორმა, სახელი, url, headers, ანალიზატორი)
TARGETS = [
    ("x", "syndication timeline (NASA)", "https://syndication.twitter.com/srv/timeline-profile/screen-name/NASA", {}, _x_synd),
    ("x", "syndication timeline (BBCWorld)", "https://syndication.twitter.com/srv/timeline-profile/screen-name/BBCWorld", {}, _x_synd),
    ("instagram", "web_profile_info (nasa)", "https://i.instagram.com/api/v1/users/web_profile_info/?username=nasa",
     {"x-ig-app-id": IG_APP_ID}, _ig_profile),
    ("instagram", "profile embed page (nasa)", "https://www.instagram.com/nasa/embed/", {}, _count(r"edge_owner_to_timeline_media|Likes|likes")),
    ("facebook", "page plugin (NASA)", "https://www.facebook.com/plugins/page.php?href=https%3A%2F%2Fwww.facebook.com%2FNASA&tabs=timeline&width=340&height=500",
     {}, _count(r"/posts/|story_fbid|permalink")),
    ("facebook", "mbasic page (NASA)", "https://mbasic.facebook.com/NASA", {}, _count(r"story_fbid|/posts/")),
    ("x", "cdn tweet-result (single tweet id)", "https://cdn.syndication.twimg.com/tweet-result?id=20&token=a", {}, _json_len),
]


async def run_probe(pause_s: float = 2.0) -> dict:
    results = []
    async with httpx.AsyncClient(follow_redirects=True, timeout=15, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}) as c:
        for platform, name, url, headers, analyze in TARGETS:
            t0 = time.time()
            row = {"platform": platform, "target": name}
            try:
                r = await c.get(url, headers=headers)
                row.update(status=r.status_code, bytes=len(r.content), final_host=r.url.host)
                row["parsed"] = analyze(r.text) if r.status_code == 200 else (r.text[:80].replace("\n", " ") if r.text else "")
                if r.status_code == 200 and platform in ("instagram", "facebook"):
                    row["peek"] = _peek(r.text)
            except Exception as exc:  # noqa: BLE001 - დიაგნოსტიკა: ყველა შეცდომა ჩაიწერება
                row.update(status=None, error=f"{type(exc).__name__}: {exc}"[:160])
            row["ms"] = int((time.time() - t0) * 1000)
            log.info("PROBE %s | %s | %s", platform, name, {k: v for k, v in row.items() if k not in ("platform", "target")})
            results.append(row)
            await asyncio.sleep(pause_s)
    return {"ran_at": int(time.time()), "results": results}
