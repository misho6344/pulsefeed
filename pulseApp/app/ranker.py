"""Ranking Engine: ინკრემენტულად ითვლის სიჩქარეს snapshot-ებიდან და აგებს ორ დაფას (hot, day).

ყოველ გაშვებაზე მუშავდება მხოლოდ ახალი კადრები (მდგომარეობა scores ცხრილშია), ამიტომ ფასი
არ იზრდება ისტორიასთან ერთად."""
from __future__ import annotations

import itertools
import logging
import time
from dataclasses import dataclass, field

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
    provisional: bool = False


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
        return self.db.query(sql, (now - cfg.max_age_h * 3600, now - cfg.x_max_age_days * 86400,
                                   now - cfg.hot_ttl_h * 3600))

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

        cap = lambda lst: apply_author_cap(  # noqa: E731
            lst, lambda t: f"{t[0]['platform']}:{t[0]['author']}" if t[0]["author"] else None,
            cfg.author_cap, cfg.author_cap_window,
        )[: cfg.board_size]
        hot_sorted, day_sorted = cap(hot_sorted), cap(day_sorted)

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
            )[:need_hot]
        if need_day > 0:
            dv = {c["id"]: self._day_delta(c, now) for c in young}
            prov_day = sorted(self._score_by_platform(young, lambda c: dv[c["id"]], weighted=False),
                              key=lambda t: t[1], reverse=True)[:need_day]
        provisional = bool(prov)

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
        boards.hot = [payload(t) for t in hot_sorted] + [payload(t, True) for t in prov]
        boards.day = [payload(t) for t in day_sorted] + [payload(t, True) for t in prov_day]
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
