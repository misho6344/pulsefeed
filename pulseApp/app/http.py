"""ყველა გარე ზარი გადის fetch_with_policy-ში: ტაიმაუტი, retry, backoff, Retry-After, rate limit."""
from __future__ import annotations

import asyncio
import logging
import time
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger("pulsefeed.http")

MAX_RETRY_AFTER_S = 60.0


class FetchError(Exception):
    def __init__(self, status: int | None, message: str, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class RateLimiter:
    """მინიმალური ინტერვალი ერთსა და იმავე rate_key-ის ზარებს შორის."""

    def __init__(self) -> None:
        self._next: dict[str, float] = {}
        self._intervals: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def configure(self, key: str, min_interval_s: float) -> None:
        self._intervals[key] = min_interval_s

    async def wait(self, key: str) -> None:
        interval = self._intervals.get(key, 0.0)
        if interval <= 0:
            return
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            nxt = self._next.get(key, 0.0)
            if nxt > now:
                await asyncio.sleep(nxt - now)
            self._next[key] = time.monotonic() + interval


RATE = RateLimiter()


def _retry_after(resp: httpx.Response) -> float | None:
    v = resp.headers.get("Retry-After")
    if not v:
        return None
    try:
        return min(float(v), MAX_RETRY_AFTER_S)
    except ValueError:
        try:
            dt = parsedate_to_datetime(v)
            return min(max(dt.timestamp() - time.time(), 0.0), MAX_RETRY_AFTER_S)
        except (TypeError, ValueError):
            return None


def _safe(url: str) -> str:
    """ლოგში query-ს (API გასაღები!) არასდროს ვწერთ."""
    return url.split("?", 1)[0]


async def fetch_with_policy(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    retries: int = 2,
    backoff: float = 1.5,
    rate_key: str = "default",
    timeout: float = 15.0,
    on_attempt=None,
    method: str = "GET",
    json_body: dict | None = None,
) -> httpx.Response:
    """აბრუნებს 200 ან 304 პასუხს. სხვა შემთხვევაში FetchError.
    429/5xx/ქსელის შეცდომა → ხელახლა (exp. backoff, Retry-After-ის პატივისცემით). 4xx → მაშინვე შეცდომა."""
    last_status: int | None = None
    last_msg = "unknown"
    for attempt in range(retries + 1):
        await RATE.wait(rate_key)
        try:
            resp = await client.request(method, url, params=params, headers=headers, json=json_body, timeout=timeout)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_status, last_msg = None, f"network:{type(exc).__name__}"
            if on_attempt:
                on_attempt("network_error")
            delay = backoff * (2 ** attempt)
        else:
            if on_attempt:
                on_attempt(str(resp.status_code))
            if resp.status_code in (200, 201, 304):
                return resp
            detail = " ".join((resp.text or "").split())[:300] if resp.status_code == 422 else ""
            last_status = resp.status_code
            last_msg = f"http {resp.status_code}" + (f": {detail}" if detail else "")
            if resp.status_code == 429 or resp.status_code >= 500:
                delay = _retry_after(resp) or backoff * (2 ** attempt)
            else:
                raise FetchError(resp.status_code, f"{last_msg} {_safe(url)}", retryable=False)
        if attempt < retries:
            log.info("retry %d %s (%s) %.1fs", attempt + 1, _safe(url), last_msg, delay)
            await asyncio.sleep(delay)
    raise FetchError(last_status, f"{last_msg} {_safe(url)}", retryable=True)
