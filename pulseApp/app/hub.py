"""Hub: ranker-ის უახლესი დაფები მეხსიერებაში + გაღვიძება SSE კლიენტებისთვის."""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from dataclasses import dataclass
import json

ALIASES = {"yt": "youtube", "rd": "reddit", "ig": "instagram", "tw": "x", "x": "x",
           "youtube": "youtube", "reddit": "reddit", "instagram": "instagram",
           "civilge": "x", "civil.ge": "x", "rss": "x", "news": "x"}


def parse_platforms(value: str | None) -> set[str] | None:
    if value is None:
        return None
    out = {ALIASES[p.strip().lower()] for p in value.split(",") if p.strip().lower() in ALIASES}
    return out   # ცარიელი სიმრავლე = არცერთი ცნობილი პლატფორმა


@dataclass(frozen=True)
class Snapshot:
    lst: list
    base_json: str      # JSON ობიექტი "}"-ის გარეშე; კლიენტი ამას ამატებს "new"-ს


class Hub:
    def __init__(self) -> None:
        self.gen = 0
        self.generated_at = 0
        self.entries: dict[str, list[dict]] = {"hot": [], "day": [], "latest": []}
        self.provisional = False
        self._event = asyncio.Event()
        self.sse_count: dict[str, int] = defaultdict(int)
        self._hits: dict[str, deque] = defaultdict(deque)
        # ერთი გენერაციის ზუსტად ერთხელ გამოთვლილი სნეპშოტები (ფილტრის მიხედვით).
        # SSE კლიენტები ამას იზიარებენ: ფილტრი/facets/JSON არ ითვლება კლიენტზე ცალკე.
        self._snap_gen = -1
        self._snaps: dict[tuple, "Snapshot"] = {}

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
    @staticmethod
    def _members(entry: dict) -> list[dict]:
        primary = {
            key: entry.get(key) for key in (
                "id", "platform", "type", "url", "title", "body", "author", "author_url",
                "venue", "source_name", "lang", "genre", "thumb_url", "embed_url", "hls_url",
                "published_at", "first_seen_at", "stats",
            )
        }
        primary["_primary"] = True
        return [primary, *[
            {**member, "_primary": False}
            for member in entry.get("also", []) if isinstance(member, dict)
        ]]

    @staticmethod
    def _matches_member(entry: dict, member: dict, platforms: set[str] | None,
                        itype: str | None, lang: str | None, genre: str | None,
                        skip: str | None = None) -> bool:
        platform = "x" if member.get("platform") in {"rss", "civilge"} else member.get("platform")
        if skip != "platform" and platforms is not None and platform not in platforms:
            return False
        if skip != "type" and itype and member.get("type") != itype:
            return False
        if skip != "lang" and lang:
            # Match each clustered member on its own language. RSS/X source-only
            # aggregates retain publisher-language matching for legacy feed records.
            languages = {(member.get("lang") or "none").split("-", 1)[0].lower()}
            if member.get("_primary") and platform in {"rss", "x"}:
                languages.update(
                    (source.get("lang") or "none").split("-", 1)[0].lower()
                    for source in entry.get("sources", [])
                )
            requested_lang = lang.split("-", 1)[0].lower()
            if requested_lang not in languages:
                return False
        if skip != "genre" and genre and member.get("genre") != genre:
            return False
        return True

    @staticmethod
    def _project_member(entry: dict, member: dict, members: list[dict]) -> dict:
        if member.get("_primary"):
            return entry
        projected = dict(entry)
        for key in (
            "id", "platform", "type", "url", "title", "body", "author", "author_url",
            "venue", "source_name", "lang", "genre", "thumb_url", "embed_url", "hls_url",
            "published_at", "first_seen_at", "stats",
        ):
            projected[key] = member.get(key)
        projected["also"] = [
            {key: value for key, value in other.items() if key != "_primary"}
            for other in members if other.get("id") != member.get("id")
        ]
        return projected

    def filtered(self, board: str, platforms: set[str] | None, itype: str | None, lang: str | None,
                 genre: str | None = None) -> list[dict]:
        out = []
        for entry in self.entries.get(board, []):
            members = self._members(entry)
            matches = [
                member for member in members
                if self._matches_member(entry, member, platforms, itype, lang, genre)
            ]
            if matches:
                # ქართულ ვერსიას ვანიჭებთ უპირატესობას, როცა ამბავი რამდენიმე ენაზეა
                # დაჯგუფებული და მომხმარებელს ენა პირდაპირ არ აურჩევია.
                chosen = None
                if lang is None and board != "latest":
                    chosen = next(
                        (m for m in matches if (m.get("lang") or "").split("-", 1)[0].lower() == "ka"),
                        None,
                    )
                # If a platform/language filter selects a non-primary cluster member,
                # project that member into the card so its own media/detail endpoint is used.
                if chosen is None:
                    chosen = next((m for m in matches if m.get("_primary")), matches[0])
                out.append(self._project_member(entry, chosen, members))

        # YouTube-ის შერჩეული ვიდეოები ერთმანეთში ნახვების რაოდენობით დავალაგოთ.
        # სხვა პლატფორმების პოზიციები უცვლელი რჩება; Latest დაფა ქრონოლოგიურია.
        if board != "latest":
            positions = [i for i, card in enumerate(out) if card.get("platform") == "youtube"]
            youtube_cards = sorted(
                (out[i] for i in positions),
                key=lambda card: (card.get("stats") or {}).get("views") or 0,
                reverse=True,
            )
            for position, card in zip(positions, youtube_cards):
                out[position] = card
        return out

    def facets(self, board: str, platforms: set[str] | None, itype: str | None, lang: str | None,
               genre: str | None) -> dict[str, dict[str, int]]:
        """Count facet values across every member of a clustered story."""
        out: dict[str, dict[str, int]] = {"type": {}, "genre": {}, "lang": {}, "platform": {}}
        for entry in self.entries.get(board, []):
            members = self._members(entry)
            for dim in out:
                for member in members:
                    if not self._matches_member(entry, member, platforms, itype, lang, genre, skip=dim):
                        continue
                    if dim == "platform":
                        values = {"x" if member.get("platform") in {"rss", "civilge"} else member.get("platform")}
                    elif dim == "type":
                        values = {member.get("type")}
                    elif dim == "genre":
                        values = {member.get("genre") or "other"}
                    else:
                        values = {member.get("lang") or "none"}
                        if member.get("_primary"):
                            values.update(source.get("lang") or "none" for source in entry.get("sources", []))
                    for value in values:
                        if value:
                            out[dim][value] = out[dim].get(value, 0) + 1
        return out

    SNAP_CACHE_MAX = 64

    def snapshot(self, board: str, platforms: set[str] | None, itype: str | None, lang: str | None,
                 genre: str | None, page_size: int) -> "Snapshot":
        """ერთი გენერაციისთვის (gen) სნეპშოტი ფილტრზე. ახალი გენერაციისას ქეში ცარიელდება."""
        if self._snap_gen != self.gen:
            self._snap_gen = self.gen
            self._snaps = {}
        key = (board, None if platforms is None else tuple(sorted(platforms)), itype, lang, genre, page_size)
        snap = self._snaps.get(key)
        if snap is None:
            if len(self._snaps) >= self.SNAP_CACHE_MAX:
                self._snaps.clear()          # მეხსიერების ზღვარი: იშვიათი ფილტრების კომბინაციებისთვის
            matches = self.filtered(board, platforms, itype, lang, genre)
            lst = matches[:page_size]
            base = {
                "gen": self.gen, "generated_at": self.generated_at,
                "ids": [e["id"] for e in lst],
                "stats": {str(e["id"]): {"stats": e["stats"], "rate": e["rate"]} for e in lst},
                "provisional": any(e["provisional"] for e in lst),
                "facets": self.facets(board, platforms, itype, lang, genre),
                "total": len(matches),
            }
            snap = Snapshot(lst=lst, base_json=json.dumps(base, separators=(",", ":"))[:-1])
            self._snaps[key] = snap
        return snap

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
