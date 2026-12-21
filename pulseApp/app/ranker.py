"""Ranking Engine: ინკრემენტულად ითვლის სიჩქარეს snapshot-ებიდან და აგებს ორ დაფას (hot, day).

ყოველ გაშვებაზე მუშავდება მხოლოდ ახალი კადრები (მდგომარეობა scores ცხრილშია), ამიტომ ფასი
არ იზრდება ისტორიასთან ერთად."""
from __future__ import annotations

import itertools
import logging
import math
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .perf import timed_call
from .config import Config
from .db import DB
from .metrics import Metrics
from .ranking import VelState, advance, apply_author_cap, raw_score, zscores

log = logging.getLogger("pulsefeed.ranker")

RATE_BASE_S = 3600
RATE_MIN_DT_S = 300


@dataclass
class Boards:
    hot: list[dict] = field(default_factory=list)
    day: list[dict] = field(default_factory=list)
    latest: list[dict] = field(default_factory=list)
    provisional: bool = False



def _with_platform_floor(sorted_items, size: int, floor: int):
    """Select a score-ranked board while reserving a feasible minimum per platform.

    Items are (row, score) pairs sorted by score descending. The per-platform
    floor is reduced when necessary so all guaranteed slots fit in the board.
    If there are more platforms than slots, one item is reserved for each of
    the highest-ranked platforms that can fit.
    """
    if size <= 0 or not sorted_items:
        return []

    by_platform: dict[str, list[tuple]] = {}
    platform_order: list[str] = []
    for item in sorted_items:
        platform = item[0]["platform"]
        if platform not in by_platform:
            by_platform[platform] = []
            platform_order.append(platform)
        by_platform[platform].append(item)

    platform_count = len(platform_order)
    effective_floor = min(max(0, floor), size // platform_count)
    if effective_floor == 0 and platform_count > size:
        effective_floor = 1

    chosen = []
    chosen_ids = set()
    # Reserve platform slots in rounds, rather than exhausting one platform.
    for round_index in range(effective_floor):
        for platform in platform_order:
            candidates = by_platform[platform]
            if round_index < len(candidates) and len(chosen) < size:
                item = candidates[round_index]
                item_id = item[0]["id"]
                if item_id not in chosen_ids:
                    chosen.append(item)
                    chosen_ids.add(item_id)

    # Fill all remaining slots globally by score.
    for item in sorted_items:
        if len(chosen) >= size:
            break
        item_id = item[0]["id"]
        if item_id not in chosen_ids:
            chosen.append(item)
            chosen_ids.add(item_id)

    return sorted(chosen, key=lambda item: item[1], reverse=True)

class Ranker:
    def __init__(self, db: DB, cfg: Config, metrics: Metrics):
        self.db = db
        self.cfg = cfg
        self.metrics = metrics
        self._ever_listed: set[int] = set()     # discovery→feed ლატენტურობის გასაზომად

    # ------------------------------------------------------------------
    def run_once(self, now: int | None = None) -> Boards:
        now = now or int(time.time())
        self._advance_states(now)
        boards = self._build_boards(now)
        self._track_latency(boards, now)
        self.metrics.gauge("board_size_hot", len(boards.hot))
        self.metrics.gauge("board_size_day", len(boards.day))
        return boards

    # ------------------------------------------------------------------
    @timed_call("rank", warn_wall=1.0)
    def run_multilingual_once(self, now: int | None = None) -> Boards:
        """Build the shared multilingual feed from all sources and story clusters."""
        now = now or int(time.time())
        legacy = self.run_once(now)
        rows = self.db.query(
            """
            SELECT i.*, src.name AS source_name, src.lang AS source_lang, src.feed_url AS source_feed_url,
                   src.reliability AS source_reliability, src.rights AS source_rights,
                   snap.e AS engagement, snap.views, snap.likes, snap.comments, snap.shares
            FROM items i
            LEFT JOIN sources src ON src.id=i.source_id
            LEFT JOIN snapshots snap ON snap.item_id=i.id AND snap.taken_at=(
                SELECT MAX(s2.taken_at) FROM snapshots s2 WHERE s2.item_id=i.id
            )
            WHERE i.published_at>=? AND i.is_nsfw=0
            ORDER BY i.published_at DESC
            """,
            (now - 7 * 86400,),
        )
        def source_key_for(row) -> str:
            if row["source_id"] is not None:
                return f"source:{row['source_id']}"
            if row["platform"] == "x" and (
                row["venue"] == "Civil.ge RSS" or str(row["external_id"]).startswith("civilge:")
            ):
                return "legacy-source:civilge"
            return f"platform:{row['platform']}"

        def is_legacy_civilge(row) -> bool:
            return row["venue"] == "Civil.ge RSS" or str(row["external_id"]).startswith("civilge:")

        by_source: dict[str, list[float]] = {}
        for row in rows:
            source_key = source_key_for(row)
            engagement = float(row["engagement"] or 0)
            if engagement > 0:
                by_source.setdefault(source_key, []).append(engagement)
        percentiles: dict[int, float] = {}
        for row in rows:
            source_key = source_key_for(row)
            values = sorted(by_source.get(source_key, []))
            engagement = float(row["engagement"] or 0)
            percentiles[row["id"]] = (
                sum(1 for value in values if value <= engagement) / len(values)
                if engagement > 0 and values else 0.0
            )

        grouped: dict[object, list[tuple[object, float]]] = {}
        duplicate_roots = {int(row["dup_of"]) for row in rows if row["dup_of"] is not None}
        for row in rows:
            if row["cluster_id"] is not None:
                key = ("cluster", int(row["cluster_id"]))
            elif row["dup_of"] is not None:
                key = ("duplicate", int(row["dup_of"]))
            elif int(row["id"]) in duplicate_roots:
                key = ("duplicate", int(row["id"]))
            else:
                key = ("item", int(row["id"]))
            age_s = max(0, now - int(row["published_at"]))
            age_h = age_s / 3600.0
            decay = 0.5 ** (age_h / 12.0)
            freshness = max(0.0, 1.0 - age_s / (7 * 86400.0))
            reliability = row["source_reliability"]
            if reliability is None:
                reliability = 0.95 if is_legacy_civilge(row) else {
                    "youtube": 0.70, "reddit": 0.60, "x": 0.65, "instagram": 0.55
                }.get(row["platform"], 0.70)
            genre = row["genre"] or "other"
            topic = 1.0 if genre == "news" else 0.95 if genre == "business" else 0.9 if genre in {"tech", "science", "education"} else 0.75
            score = decay * (
                0.35 * percentiles.get(row["id"], 0.0)
                + 0.30 * freshness
                + 0.20 * max(0.0, min(1.0, float(reliability)))
                + 0.15 * topic
            )
            # ქართული კონტენტი იღებს ფიქსირებულ პრიორიტეტს, რათა საერთო მრავალენოვან
            # ფიდში ინგლისურმა მოცულობამ ადგილობრივი პოსტები არ ჩაახშოს.
            language = (row["lang_detected"] or row["lang"] or "").split("-", 1)[0].lower()
            if language == "ka":
                score += 0.35
            grouped.setdefault(key, []).append((row, score))

        score_updates: list[tuple] = []
        cards: list[dict] = []
        for key, members in grouped.items():
            representative, max_score = max(members, key=lambda pair: pair[1])
            source_map: dict[str, dict] = {}
            for item, _score in members:
                legacy_civilge = is_legacy_civilge(item)
                if item["source_id"] is not None:
                    # Topic feeds from one publisher count as one source, not extra corroboration.
                    publisher_url = item["source_feed_url"] or item["canonical_url"] or item["url"]
                    publisher_host = urlsplit(publisher_url).hostname if publisher_url else None
                    source_key = f"domain:{publisher_host}" if publisher_host else f"id:{item['source_id']}"
                elif legacy_civilge:
                    source_key = "legacy:civilge"
                else:
                    source_key = f"{item['platform']}:{item['venue'] or item['author'] or item['id']}"
                source_map.setdefault(source_key, {
                    "name": "Civil.ge" if legacy_civilge else item["source_name"] or item["venue"] or item["platform"],
                    "lang": item["lang_detected"] or item["source_lang"] or item["lang"],
                    "url": (item["canonical_url"] or item["url"]) if legacy_civilge else item["url"],
                    "rights": item["source_rights"] or ("excerpt" if legacy_civilge else "full_ok"),
                })
            cluster_bonus = 0.08 * math.log2(1 + len(source_map))
            card_score = max_score + cluster_bonus
            if representative["cluster_id"] is not None:
                score_updates.append((card_score, representative["cluster_id"]))
            legacy_civilge = is_legacy_civilge(representative)
            rights = representative["source_rights"] or ("excerpt" if legacy_civilge else "full_ok")
            body_limit = 600 if rights == "excerpt" else 280 if rights == "summary_only" else 12000
            body = (representative["body"] or "")[:body_limit] or None
            cards.append({
                "id": representative["id"],
                "cluster_id": representative["cluster_id"],
                "platform": "rss" if legacy_civilge else representative["platform"],
                "type": representative["type"],
                "url": representative["canonical_url"] or representative["url"] if legacy_civilge else representative["url"],
                "title": representative["title"],
                "body": body,
                "author": representative["author"],
                "author_url": representative["author_url"],
                "venue": "Civil.ge" if legacy_civilge else representative["source_name"] or representative["venue"],
                "source_name": "Civil.ge" if legacy_civilge else representative["source_name"] or representative["venue"] or representative["platform"],
                "lang": representative["lang_detected"] or representative["source_lang"] or representative["lang"],
                "genre": representative["genre"] or "other",
                "thumb_url": representative["thumb_url"],
                "embed_url": representative["embed_url"],
                "hls_url": representative["hls_url"],
                "published_at": max(int(item["published_at"]) for item, _ in members),
                "first_seen_at": representative["first_seen_at"],
                "stats": {"views": representative["views"], "likes": representative["likes"],
                          "comments": representative["comments"], "shares": representative["shares"]},
                "rate": None,
                "score": round(card_score, 6),
                "also": [{
                    "id": item["id"], "platform": item["platform"], "type": item["type"],
                    "url": item["url"], "title": item["title"], "body": item["body"],
                    "author": item["author"], "author_url": item["author_url"],
                    "venue": item["source_name"] or item["venue"],
                    "source_name": item["source_name"] or item["venue"] or item["platform"],
                    "lang": item["lang_detected"] or item["source_lang"] or item["lang"],
                    "genre": item["genre"] or "other", "thumb_url": item["thumb_url"],
                    "embed_url": item["embed_url"], "hls_url": item["hls_url"],
                    "published_at": int(item["published_at"]), "first_seen_at": int(item["first_seen_at"]),
                    "stats": {"views": item["views"], "likes": item["likes"],
                              "comments": item["comments"], "shares": item["shares"]},
                } for item, _ in members if item["id"] != representative["id"]],
                "sources": list(source_map.values()),
                "source_count": len(source_map),
                "provisional": False,
            })
        if score_updates:
            # One transaction for all cluster score updates (one remote commit, not one per cluster).
            self.db.executemany("UPDATE clusters SET score=? WHERE id=?", score_updates)
        # The legacy ranker applies a platform floor, but the multilingual
        # feed is what the API publishes. Apply the same balancing here;
        # otherwise high-volume YouTube/RSS sources can crowd Reddit out.
        floor = max(1, self.cfg.board_size // 10)

        def balanced_board(candidates, sort_key):
            ordered = sorted(candidates, key=sort_key, reverse=True)
            selected = _with_platform_floor(
                [(card, float(card["score"])) for card in ordered],
                self.cfg.board_size,
                floor,
            )
            return [card for card, _score in selected]

        hot = balanced_board(
            (card for card in cards if card["published_at"] >= now - 72 * 3600),
            lambda card: card["score"],
        )
        day = balanced_board(
            (card for card in cards if card["published_at"] >= now - 24 * 3600),
            lambda card: card["score"],
        )
        latest = balanced_board(cards, lambda card: card["published_at"])
        self._track_latency(Boards(hot=hot), now)
        self.metrics.gauge("board_size_hot", len(hot))
        self.metrics.gauge("board_size_day", len(day))
        return Boards(hot=hot, day=day, latest=latest, provisional=legacy.provisional)

    # ------------------------------------------------------------------
    def _advance_states(self, now: int) -> None:
        rows = self.db.query(
            """
            SELECT s.item_id, s.taken_at, s.views, s.likes, s.comments, s.shares, s.e,
                   sc.velocity, sc.n, sc.last_ts, sc.last_e, sc.last_views
            FROM snapshots s LEFT JOIN scores sc ON sc.item_id = s.item_id
            WHERE s.taken_at >= ? AND s.taken_at > COALESCE(sc.seen_ts, -1)
            ORDER BY s.item_id, s.taken_at
            """,
            (now - self.cfg.snapshot_retention_days * 86400,),
        )
        upserts = []
        for item_id, grp in itertools.groupby(rows, key=lambda r: r["item_id"]):
            grp = list(grp)
            first = grp[0]
            state = (
                VelState(first["n"], first["last_ts"], first["last_e"], first["last_views"], first["velocity"])
                if first["n"] is not None
                else None
            )
            for r in grp:
                state = advance(state, r["taken_at"], r["views"], r["e"], self.cfg.ema_alpha)
            last = grp[-1]
            assert state is not None
            upserts.append((
                item_id, state.velocity, state.n, state.last_ts, state.last_e, state.last_views,
                last["taken_at"], last["views"], last["likes"], last["comments"], last["shares"], now,
            ))
        if upserts:
            self.db.executemany(
                """
                INSERT INTO scores (item_id, velocity, n, last_ts, last_e, last_views, seen_ts,
                                    views, likes, comments, shares, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(item_id) DO UPDATE SET
                  velocity=excluded.velocity, n=excluded.n, last_ts=excluded.last_ts, last_e=excluded.last_e,
                  last_views=excluded.last_views, seen_ts=excluded.seen_ts, views=excluded.views,
                  likes=excluded.likes, comments=excluded.comments, shares=excluded.shares,
                  updated_at=excluded.updated_at
                """,
                upserts,
            )

    # ------------------------------------------------------------------
    def _candidates(self, now: int):
        cfg = self.cfg
        sql = """
            SELECT i.id, i.platform, i.author, i.published_at, i.first_seen_at,
                   sc.velocity, sc.n, sc.last_e, sc.seen_ts, sc.views, sc.likes, sc.comments, sc.shares
            FROM scores sc JOIN items i ON i.id = sc.item_id
            WHERE i.dup_of IS NULL
              AND (i.published_at >= ? OR (i.platform IN ('x','civilge') AND i.published_at >= ?))
              AND sc.seen_ts >= ?
        """
        if cfg.nsfw_filter:
            sql += " AND i.is_nsfw = 0"
        rows = self.db.query(sql, (now - cfg.max_age_h * 3600, now - cfg.x_max_age_days * 86400,
                                   now - cfg.hot_ttl_h * 3600))
        try:
            per_platform = self.db.query(
                """
                SELECT i.platform AS platform,
                       COUNT(*) AS items,
                       SUM(CASE WHEN i.dup_of IS NULL THEN 1 ELSE 0 END) AS not_dup,
                       SUM(CASE WHEN i.published_at >= ? THEN 1 ELSE 0 END) AS in_window,
                       SUM(CASE WHEN sc.item_id IS NOT NULL THEN 1 ELSE 0 END) AS scored,
                       MAX(i.published_at) AS newest,
                       MIN(i.published_at) AS oldest
                FROM items i LEFT JOIN scores sc ON sc.item_id = i.id
                GROUP BY i.platform
                """,
                (now - cfg.max_age_h * 3600,),
            )
            log.info("ranker: per-platform funnel now=%s max_age_h=%s cutoff=%s rows=%s",
                     now, cfg.max_age_h, now - cfg.max_age_h * 3600,
                     [tuple(r) for r in per_platform])
        except Exception:
            log.exception("ranker: per-platform diagnostic failed")
        try:
            from collections import Counter
            per = Counter(r["platform"] for r in rows)
            fresh_cut = now - cfg.hot_ttl_h * 3600
            log.info("ranker: candidates per platform=%s (scores seen within %sh: %s)",
                     dict(per), cfg.hot_ttl_h,
                     dict(Counter(r["platform"] for r in rows if r["seen_ts"] >= fresh_cut)))
        except Exception:
            log.exception("ranker: candidate count diagnostic failed")
        if not rows:
            # Diagnostic: explain why no candidates were found (logged once per empty pass).
            def one(q, *a):
                r = self.db.one(q, a)
                return tuple(r) if r is not None else None
            log.warning(
                "ranker: no candidates. items=%s items_recent=%s scores=%s scores_fresh=%s "
                "max_published=%s min_published=%s max_seen=%s now=%s",
                one("SELECT COUNT(*) FROM items")[0],
                one("SELECT COUNT(*) FROM items WHERE published_at>=?", now - cfg.max_age_h * 3600)[0],
                one("SELECT COUNT(*) FROM scores")[0],
                one("SELECT COUNT(*) FROM scores WHERE seen_ts>=?", now - cfg.hot_ttl_h * 3600)[0],
                one("SELECT MAX(published_at) FROM items")[0],
                one("SELECT MIN(published_at) FROM items")[0],
                one("SELECT MAX(seen_ts) FROM scores")[0],
                now,
            )
        return rows

    def _build_boards(self, now: int) -> Boards:
        cfg = self.cfg
        cands = self._candidates(now)
        fresh_cut = now - cfg.hot_fresh_min * 60
        ready = [c for c in cands if c["n"] >= cfg.min_samples]

        # --- hot -------------------------------------------------------
        hot_c = [c for c in ready if c["seen_ts"] >= fresh_cut]
        hot_scored = self._score_by_platform(
            hot_c,
            lambda c: raw_score(c["velocity"], (now - c["published_at"]) / 3600.0, cfg.gravity),
            weighted=True,
        )
        # --- day -------------------------------------------------------
        day_vals = {c["id"]: self._day_delta(c, now) for c in ready}
        day_scored = self._score_by_platform(ready, lambda c: day_vals[c["id"]], weighted=False)

        hot_sorted = sorted(hot_scored, key=lambda t: t[1], reverse=True)
        day_sorted = sorted(day_scored, key=lambda t: t[1], reverse=True)

        # ცივი სტარტი: რეიტინგს 2 კადრი სჭირდება. სანამ დაფა ერთ გვერდს არ შეივსებს, ბოლოში ემატება
        # 1-კადრიანი ელემენტები (მონიშნული "new"-ით). სრულ დაფაზე ეს არაფერს ცვლის.
        young = [c for c in cands if c["n"] < cfg.min_samples]
        prov: list[tuple] = []
        prov_day: list[tuple] = []
        need_hot, need_day = cfg.board_size - len(hot_sorted), cfg.board_size - len(day_sorted)
        if need_hot > 0:
            fresh_young = [c for c in young if c["seen_ts"] >= fresh_cut]
            prov = sorted(
                self._score_by_platform(
                    fresh_young,
                    lambda c: c["last_e"] / (max((now - c["published_at"]) / 3600.0, 0.0) + 2.0) ** cfg.gravity,
                    weighted=False,
                ),
                key=lambda t: t[1], reverse=True,
            )
        if need_day > 0:
            dv = {c["id"]: self._day_delta(c, now) for c in young}
            prov_day = sorted(
                self._score_by_platform(young, lambda c: dv[c["id"]], weighted=False),
                key=lambda t: t[1], reverse=True,
            )

        # Apply the platform floor to the complete board, including cold-start
        # provisional entries. A final score-only slice would discard the floor.
        provisional_ids = {t[0]["id"] for t in prov}
        provisional_day_ids = {t[0]["id"] for t in prov_day}

        def select_board(ready_items, provisional_items):
            combined = sorted([*ready_items, *provisional_items], key=lambda t: t[1], reverse=True)
            capped = apply_author_cap(
                combined,
                lambda t: f"{t[0]['platform']}:{t[0]['author']}" if t[0]["author"] else None,
                cfg.author_cap,
                cfg.author_cap_window,
            )
            selected = _with_platform_floor(
                capped, cfg.board_size, max(1, cfg.board_size // 10)
            )
            # Preserve the cold-start contract: scored/ready entries always
            # precede provisional entries, while both groups share one floor.
            provisional_item_ids = {t[0]["id"] for t in provisional_items}
            ready_selected = [t for t in selected if t[0]["id"] not in provisional_item_ids]
            provisional_selected = [t for t in selected if t[0]["id"] in provisional_item_ids]
            ready_selected.sort(key=lambda t: t[1], reverse=True)
            provisional_selected.sort(key=lambda t: t[1], reverse=True)
            return ready_selected + provisional_selected

        hot_sorted = select_board(hot_sorted, prov)
        day_sorted = select_board(day_sorted, prov_day)
        provisional = any(t[0]["id"] in provisional_ids for t in hot_sorted)

        ids = {t[0]["id"] for t in hot_sorted} | {t[0]["id"] for t in day_sorted} | {t[0]["id"] for t in prov} | {t[0]["id"] for t in prov_day}
        meta = self._load_items(ids)
        also = self._load_also(ids)
        rates = {i: self._rate(i, now) for i in ids}

        def payload(t, prov_flag=False) -> dict:
            c, score = t
            m = meta[c["id"]]
            return {
                "id": c["id"], "platform": c["platform"], "type": m["type"], "url": m["url"],
                "title": m["title"], "body": m["body"], "author": m["author"], "author_url": m["author_url"],
                "venue": m["venue"], "lang": m["lang"], "genre": m["genre"] or "other", "thumb_url": m["thumb_url"],
                "embed_url": m["embed_url"], "hls_url": m["hls_url"], "published_at": m["published_at"],
                "first_seen_at": m["first_seen_at"],
                "stats": {"views": c["views"], "likes": c["likes"], "comments": c["comments"], "shares": c["shares"]},
                "rate": rates[c["id"]], "score": round(score, 4),
                "also": also.get(c["id"], []), "provisional": prov_flag,
            }

        boards = Boards()
        boards.hot = [payload(t, t[0]["id"] in provisional_ids) for t in hot_sorted]
        boards.day = [payload(t, t[0]["id"] in provisional_day_ids) for t in day_sorted]
        boards.provisional = provisional

        self._persist_scores(hot_scored, day_scored, day_vals, now)
        return boards

    # ------------------------------------------------------------------
    def _score_by_platform(self, cands, raw_fn, weighted: bool):
        """raw → z (თითო პლატფორმაზე ცალკე) → score. აბრუნებს [(row, score)]."""
        by_platform: dict[str, list] = {}
        for c in cands:
            by_platform.setdefault(c["platform"], []).append(c)
        out = []
        for platform, rows in by_platform.items():
            raws = [raw_fn(c) for c in rows]
            zs = zscores(raws)
            w = self.cfg.weights.get(platform, 1.0) if weighted else 1.0
            for c, r, z in zip(rows, raws, zs):
                out.append((_Scored(c, r, z), z * w))
        return [(s.row_proxy(), sc) for s, sc in out]

    def _day_delta(self, c, now: int) -> float:
        """დღის ზრდა: ბოლო 24 სთ-ში გამოქვეყნებულისთვის — მთელი E; ძველისთვის — E-ს ნამატი 24 სთ-ში."""
        if c["published_at"] >= now - 86400:
            return float(c["last_e"])
        cut = now - 86400
        base = self.db.one(
            "SELECT e FROM snapshots WHERE item_id=? AND taken_at<=? ORDER BY taken_at DESC LIMIT 1", (c["id"], cut)
        ) or self.db.one("SELECT e FROM snapshots WHERE item_id=? ORDER BY taken_at ASC LIMIT 1", (c["id"],))
        return max(0.0, float(c["last_e"]) - float(base["e"])) if base else 0.0

    def _rate(self, item_id: int, now: int) -> dict | None:
        latest = self.db.one(
            "SELECT taken_at, views, likes, comments, shares FROM snapshots WHERE item_id=? "
            "ORDER BY taken_at DESC LIMIT 1", (item_id,))
        if not latest:
            return None
        base = self.db.one(
            "SELECT taken_at, views, likes, comments, shares FROM snapshots WHERE item_id=? AND taken_at<=? "
            "ORDER BY taken_at DESC LIMIT 1", (item_id, latest["taken_at"] - RATE_BASE_S),
        ) or self.db.one(
            "SELECT taken_at, views, likes, comments, shares FROM snapshots WHERE item_id=? "
            "ORDER BY taken_at ASC LIMIT 1", (item_id,))
        dt = latest["taken_at"] - base["taken_at"]
        if dt < RATE_MIN_DT_S:
            return None
        hours = dt / 3600.0
        out = {}
        for k in ("views", "likes", "comments", "shares"):
            a, b = base[k], latest[k]
            out[k] = round(max(b - a, 0) / hours, 1) if a is not None and b is not None else None
        return out

    def _load_items(self, ids: set[int]) -> dict[int, dict]:
        out: dict[int, dict] = {}
        idl = list(ids)
        for i in range(0, len(idl), 500):
            chunk = idl[i:i + 500]
            q = ",".join("?" * len(chunk))
            for r in self.db.query(
                f"SELECT id, type, url, title, body, author, author_url, venue, lang, genre, thumb_url, embed_url, hls_url, "
                f"published_at, first_seen_at FROM items WHERE id IN ({q})", chunk):
                out[r["id"]] = dict(r)
        return out

    def _load_also(self, ids: set[int]) -> dict[int, list[dict]]:
        out: dict[int, list[dict]] = {}
        idl = list(ids)
        for i in range(0, len(idl), 500):
            chunk = idl[i:i + 500]
            q = ",".join("?" * len(chunk))
            for r in self.db.query(f"SELECT dup_of, platform, url FROM items WHERE dup_of IN ({q})", chunk):
                lst = out.setdefault(r["dup_of"], [])
                if len(lst) < 5 and all(x["platform"] != r["platform"] or x["url"] != r["url"] for x in lst):
                    lst.append({"platform": r["platform"], "url": r["url"]})
        return out

    def _persist_scores(self, hot_scored, day_scored, day_vals, now: int) -> None:
        z = {}
        for c, _score in hot_scored:
            z[c["id"]] = [c["_raw"], c["_z"], _score, 0.0, 0.0]
        for c, _score in day_scored:
            row = z.setdefault(c["id"], [0.0, 0.0, 0.0, 0.0, 0.0])
            row[3], row[4] = day_vals.get(c["id"], 0.0), c["_z"]
        if z:
            self.db.executemany(
                "UPDATE scores SET raw=?, z=?, score=?, day_delta=?, day_z=?, updated_at=? WHERE item_id=?",
                [(v[0], v[1], v[2], v[3], v[4], now, k) for k, v in z.items()],
            )

    def _track_latency(self, boards: Boards, now: int) -> None:
        for e in boards.hot:
            if e["id"] not in self._ever_listed:
                self._ever_listed.add(e["id"])
                self.metrics.observe_latency(now - e["first_seen_at"])
        if len(self._ever_listed) > 50_000:
            self._ever_listed.clear()


class _Scored:
    """sqlite3.Row უცვლელია — z/raw-ს ვამატებთ ლექსიკონის ასლზე."""
    def __init__(self, row, raw: float, z: float):
        self._d = dict(row)
        self._d["_raw"], self._d["_z"] = raw, z

    def row_proxy(self) -> dict:
        return self._d
