"""კოლექტორის ბაზა: იზოლირებული ციკლი, წარუმატებლობის ათვლა, 15-წუთიანი პაუზა 3 ზედიზედ ჩავარდნისას."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

log = logging.getLogger("pulsefeed.collector")

PAUSE_AFTER_FAILURES = 3
PAUSE_SECONDS = 15 * 60


@dataclass
class PlatformStatus:
    platform: str
    enabled: bool = True
    note: str = ""                     # მაგ. "YT_API_KEY არ არის"
    last_ok: int = 0
    last_error: str = ""
    consecutive_failures: int = 0
    paused_until: int = 0
    items_total: int = 0
    last_fetch_at: int = 0             # ბოლო HTTP მოთხოვნა (ინდიკატორისთვის)
    extra: dict = field(default_factory=dict)


class CycleFailed(Exception):
    """ციკლში ყველა მოთხოვნა ჩავარდა."""


class BaseCollector:
    pause_seconds = PAUSE_SECONDS
    platform = ""
    tick_s = 5.0

    def __init__(self, svc) -> None:
        self.svc = svc
        self.status = PlatformStatus(self.platform)
        svc.status[self.platform] = self.status
        self._ok = 0
        self._err = 0
        self._cycle_lock = asyncio.Lock()

    # --- წყობის წერტილები ------------------------------------------
    async def cycle(self) -> int:
        raise NotImplementedError

    def available(self) -> bool:
        return True

    # --- დამხმარეები ------------------------------------------------
    def count_request(self, status: str) -> None:
        self.status.last_fetch_at = int(time.time())
        self.svc.metrics.inc("collector_requests_total", platform=self.platform, status=status)

    def mark(self, ok: bool, err: str = "") -> None:
        if ok:
            self._ok += 1
        else:
            self._err += 1
            self.status.last_error = err[:200]

    async def run_forever(self) -> None:
        if not self.available():
            self.status.enabled = False
            log.warning("%s: გამორთულია — %s", self.platform, self.status.note)
            return
        while True:
            now = int(time.time())
            if self.status.paused_until > now:
                await asyncio.sleep(min(self.status.paused_until - now, 30))
                continue
            self._ok = self._err = 0
            try:
                async with self._cycle_lock:
                    await self.cycle()
                if self._ok == 0 and self._err > 0:
                    raise CycleFailed(self.status.last_error or "all requests failed")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.status.consecutive_failures += 1
                self.status.last_error = f"{type(exc).__name__}: {exc}"[:200]
                log.warning("%s: ციკლი ჩავარდა (%d): %s", self.platform,
                            self.status.consecutive_failures, self.status.last_error)
                if self.status.consecutive_failures >= PAUSE_AFTER_FAILURES:
                    self.status.paused_until = int(time.time()) + self.pause_seconds
                    self.status.consecutive_failures = 0
                    log.error("ALERT %s: %d ზედიზედ ჩავარდნა, პაუზა %d წთ", self.platform,
                              PAUSE_AFTER_FAILURES, self.pause_seconds // 60)
            else:
                self.status.consecutive_failures = 0
                if self._ok:
                    self.status.last_ok = int(time.time())
            await asyncio.sleep(self.tick_s)
