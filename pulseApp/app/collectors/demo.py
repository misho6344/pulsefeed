"""დემო რეჟიმი (PULSEFEED_DEMO=1): ქმნის გამოგონილ ელემენტებს, რომ ინტერფეისი ინტერნეტისა და გასაღების გარეშე ნახო.
სათაურები იწყება "[DEMO]"-ით, ბმულები example.com-ზეა."""
from __future__ import annotations

import asyncio
import random
import time

from ..models import RawItem
from .base import BaseCollector

WORDS = ("rocket", "cat", "election", "festival", "robot", "storm", "goal", "album", "bridge", "glacier",
         "startup", "recipe", "marathon", "comet", "museum", "drone", "orchestra", "harvest", "tunnel", "satellite")
VERBS = ("launches", "surprises", "breaks record", "goes viral", "returns", "wins", "explained", "revealed")


class DemoCollector(BaseCollector):
    platform = "demo"
    tick_s = 15.0

    def __init__(self, svc) -> None:
        super().__init__(svc)
        self.rng = random.Random(42)
        self.pool: list[dict] = []
        self.counter = 0

    async def cycle(self) -> int:
        now = int(time.time())
        rng = self.rng
        for _ in range(rng.randint(3, 6)):
            self.counter += 1
            plat = rng.choice(["youtube", "reddit"])
            self.pool.append({
                "platform": plat, "id": f"demo{self.counter}", "published": now - rng.randint(60, 7200),
                "views": rng.randint(100, 50_000) if plat == "youtube" else None,
                "likes": rng.randint(5, 2000), "comments": rng.randint(0, 300),
                "growth": rng.choice([0.002, 0.01, 0.03, 0.08]),
                "genre": rng.choice(["news", "sports", "music", "gaming", "comedy", "tech", "other"]),
                "title": f"[DEMO] {rng.choice(WORDS).title()} {rng.choice(VERBS)} {rng.choice(WORDS)} #{self.counter}",
                "author": f"demo_author_{rng.randint(1, 12)}",
                "type": rng.choice(["video", "photo", "post", "text"]) if plat == "reddit" else "video",
            })
        self.pool = self.pool[-120:]
        batch: dict[str, list[RawItem]] = {}
        for p in self.pool:
            g = p["growth"] * rng.uniform(0.5, 1.5)
            for k in ("views", "likes", "comments"):
                if p[k] is not None:
                    p[k] = int(p[k] * (1 + g) + rng.randint(0, 3))
            batch.setdefault(p["platform"], []).append(RawItem(
                platform=p["platform"], external_id=p["id"], url=f"https://example.com/demo/{p['id']}",
                type=p["type"], published_at=p["published"], title=p["title"],
                author=p["author"], genre=p["genre"], author_url="https://example.com/demo/author",
                venue="r/demo" if p["platform"] == "reddit" else None,
                views=p["views"], likes=p["likes"], comments=p["comments"],
            ))
        self.count_request("200")
        for items in batch.values():
            await asyncio.to_thread(self.svc.ingestor.ingest, items)
        self.mark(True)
        return len(self.pool)
