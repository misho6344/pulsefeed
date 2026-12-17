"""რანჟირების წმინდა ფუნქციები (მონაცემთა ბაზის გარეშე) — ადვილად სატესტო.
ფორმულები იმეორებს სპეციფიკაციას: E, EMA-სიჩქარე, დროითი დაშლა, z-ქულა პლატფორმის შიგნით."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Sequence, TypeVar

MIN_DT_S = 60            # ამაზე ახლო ორი კადრი ერთ ნიმუშად ითვლება (ხმაურის ფილტრი)
SPIKE_WINDOW_S = 90      # ანტი-მანიპულაცია: ამ ფანჯარაში...
SPIKE_FACTOR = 8.0       # ...ნახვების 8×-ზე მეტი ნახტომი უგულებელყოფილია


def engagement(views: int | None, likes: int | None, comments: int | None, shares: int | None) -> float:
    """E = 1·log10(1+views)·1000 + 3·likes + 5·comments + 4·shares"""
    v = max(views or 0, 0)
    return (
        math.log10(1 + v) * 1000.0
        + 3.0 * max(likes or 0, 0)
        + 5.0 * max(comments or 0, 0)
        + 4.0 * max(shares or 0, 0)
    )


@dataclass(frozen=True)
class VelState:
    n: int = 0                 # მიღებული კადრების რაოდენობა
    last_ts: int = 0
    last_e: float = 0.0
    last_views: int | None = None
    velocity: float = 0.0      # EMA, E-ს ერთეული საათში


def advance(state: VelState | None, ts: int, views: int | None, e: float, alpha: float) -> VelState:
    """ერთი ახალი კადრის გათვალისწინება. უცვლელს აბრუნებს, თუ კადრი უგულებელყოფილია."""
    if state is None or state.n == 0:
        return VelState(n=1, last_ts=ts, last_e=e, last_views=views, velocity=0.0)
    dt = ts - state.last_ts
    if dt < MIN_DT_S:
        return state
    if (
        dt <= SPIKE_WINDOW_S
        and state.last_views
        and views is not None
        and views > SPIKE_FACTOR * state.last_views
    ):
        return state
    rate = max(0.0, e - state.last_e) / (dt / 3600.0)    # კლებადი მაჩვენებელი 0-ად ითვლება
    velocity = rate if state.n == 1 else alpha * rate + (1.0 - alpha) * state.velocity
    return VelState(n=state.n + 1, last_ts=ts, last_e=e, last_views=views, velocity=velocity)


def raw_score(velocity: float, age_h: float, gravity: float) -> float:
    """raw = (v+1)^0.8 / (age_h+2)^gravity"""
    return (velocity + 1.0) ** 0.8 / (max(age_h, 0.0) + 2.0) ** gravity


def zscores(values: Sequence[float]) -> list[float]:
    n = len(values)
    if n < 2:
        return [0.0] * n
    mu = sum(values) / n
    var = sum((x - mu) ** 2 for x in values) / n
    sigma = math.sqrt(var)
    if sigma < 1e-12:
        return [0.0] * n
    return [(x - mu) / sigma for x in values]


T = TypeVar("T")


def apply_author_cap(
    ordered: Sequence[T], author_of: Callable[[T], str | None], cap: int, window: int
) -> list[T]:
    """ტოპ-window-ში ერთი ავტორისგან მაქს. cap ელემენტი; ზედმეტი ელემენტები ამოღებულია."""
    out: list[T] = []
    counts: dict[str, int] = {}
    for item in ordered:
        if len(out) < window:
            a = author_of(item)
            if a:
                if counts.get(a, 0) >= cap:
                    continue
                counts[a] = counts.get(a, 0) + 1
        out.append(item)
    return out
