"""Lightweight performance diagnostics for the single-process Render Free deploy.

- ``timed_call`` logs wall time and process CPU time of a slow function, so the
  logs show which job burns CPU (the free instance has a very small CPU share).
- ``loop_lag_monitor`` logs when the asyncio event loop stops answering on time,
  which is what makes HTTP requests hang.
- ``heartbeat`` logs memory and total CPU every minute.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import resource
import time

log = logging.getLogger("pulsefeed.perf")


def timed_call(label: str, warn_wall: float = 1.0, warn_cpu: float = 0.5):
    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            wall0 = time.perf_counter()
            cpu0 = time.process_time()
            try:
                return fn(*args, **kwargs)
            finally:
                wall = time.perf_counter() - wall0
                cpu = time.process_time() - cpu0
                if wall >= warn_wall or cpu >= warn_cpu:
                    log.info("perf %s wall=%.2fs cpu=%.2fs (process cpu, shared by threads)", label, wall, cpu)
        return wrapper
    return decorate


async def loop_lag_monitor(interval: float = 5.0, threshold: float = 0.5) -> None:
    while True:
        started = time.perf_counter()
        await asyncio.sleep(interval)
        lag = time.perf_counter() - started - interval
        if lag >= threshold:
            log.warning("event loop lag %.2fs (requests were delayed by this much)", lag)


async def heartbeat(interval: float = 60.0) -> None:
    while True:
        await asyncio.sleep(interval)
        usage = resource.getrusage(resource.RUSAGE_SELF)
        log.info("perf heartbeat rss_mb=%.0f cpu_total=%.1fs", usage.ru_maxrss / 1024, time.process_time())
