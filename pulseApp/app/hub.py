"""Hub: ranker-ის უახლესი დაფები მეხსიერებაში + გაღვიძება SSE კლიენტებისთვის."""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque

ALIASES = {"yt": "youtube", "rd": "reddit", "ig": "instagram", "tw": "x", "x": "x",
           "youtube": "youtube", "reddit": "reddit", "instagram": "instagram",
           "civilge": "x", "civil.ge": "x", "rss": "x", "news": "x"}


def parse_platforms(value: str | None) -> set[str] | None:
    if value is None:
        return None
    out = {ALIASES[p.strip().lower()] for p in value.split(",") if p.strip().lower() in ALIASES}
    return out   # ცარიელი სიმრავლე = არცერთი ცნობილი პლატფორმა


class Hub:
    def __init__(self) -> None:
        self.gen = 0
        self.generated_at = 0
        self.entries: dict[str, list[dict]] = {"hot": [], "day": [], "latest": []}
        self.provisional = False
        self._event = asyncio.Event()
        self.sse_count: dict[str, int] = defaultdict(int)
        self._hits: dict[str, deque] = defaultdict(deque)

    # --- გამოქვეყნება / ლოდინი --------------------------------------
    def publish(self, hot: list[dict], day: list[dict], provisional: bool,
                latest: list[dict] | None = None) -> None:
        self.entries = {"hot": hot, "day": day, "latest": latest if latest is not None else day}
        self.provisional = provisional
        self.gen += 1
        self.generated_at = int(time.time())
        old, self._event = self._event, asyncio.Event()
        old.set()

    @property
    def event(self) -> asyncio.Event:
        return self._event

    # --- ფილტრები ----------------------------------------------------
    def filtered(self, board: str, platforms: set[str] | None, itype: str | None, lang: str | None,
                 genre: str | None = None) -> list[dict]:
        lst = self.entries.get(board, [])
        if platforms is None and not itype and not lang and not genre:
            return lst
        out = []
        for e in lst:
            if platforms is not None and e["platform"] not in platforms and not (
                "x" in platforms and e["platform"] == "rss"
            ):
                continue
            if itype and e["type"] != itype:
                continue
            if lang:
                languages = {e.get("lang") or "none"} | {
                    source.get("lang") or "none" for source in e.get("sources", [])
                }
                if lang not in languages:
                    continue
            if genre and e.get("genre") != genre:
                continue
            out.append(e)
        return out

    def facets(self, board: str, platforms: set[str] | None, itype: str | None, lang: str | None,
               genre: str | None) -> dict[str, dict[str, int]]:
        """რამდენი ელემენტი დარჩება თითოეული ვარიანტის არჩევისას (დანარჩენი ფილტრები ძალაში რჩება)."""
        out: dict[str, dict[str, int]] = {"type": {}, "genre": {}, "lang": {}, "platform": {}}
        for e in self.entries.get(board, []):
            languages = {e.get("lang") or "none"} | {
                source.get("lang") or "none" for source in e.get("sources", [])
            }
            checks = {
                "platform": platforms is None or e["platform"] in platforms or (
                    "x" in platforms and e["platform"] == "rss"
                ),
                "type": not itype or e["type"] == itype,
                "lang": not lang or lang in languages,
                "genre": not genre or e.get("genre") == genre,
            }
            values = {
                "platform": {"x" if e["platform"] == "rss" else e["platform"]}, "type": {e["type"]},
                "lang": languages, "genre": {e.get("genre") or "other"},
            }
            for dim in out:
                if all(ok for d, ok in checks.items() if d != dim):
                    for value in values[dim]:
                        if value:
                            out[dim][value] = out[dim].get(value, 0) + 1
        return out

    # --- IP rate limit (მხოლოდ მეხსიერებაში, დისკზე არასდროს) ----------
    def allow(self, ip: str, limit_per_min: int, now: float | None = None) -> bool:
        now = now if now is not None else time.monotonic()
        q = self._hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= limit_per_min:
            return False
        q.append(now)
        return True

    def cleanup(self, now: float | None = None) -> None:
        now = now if now is not None else time.monotonic()
        for ip in [ip for ip, q in self._hits.items() if not q or now - q[-1] > 60]:
            del self._hits[ip]
        for ip in [ip for ip, n in self.sse_count.items() if n <= 0]:
            del self.sse_count[ip]
