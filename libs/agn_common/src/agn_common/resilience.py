"""Client-side resilience for internal calls (AGN-DOC-19 §3.1): deadline propagation, bounded retries with full
jitter, circuit breakers and bulkheads, with Prometheus counters for every refusal and fallback.

The request deadline is a context variable holding an absolute time on the monotonic clock. The HTTP middleware
sets it for each request (an ordinary request gets 2 s, an AI-backed one 15 s, AGN-DOC-19 §4), the gRPC server
interceptor sets it from the caller's deadline, and background workers leave it unset (only per-call deadlines).
"""
from __future__ import annotations

import asyncio
import contextvars
import random
import time
from collections import deque
from collections.abc import Callable

from prometheus_client import Counter, Gauge

from agn_common.errors import AgnError

ORDINARY_DEADLINE_S = 2.0
AI_DEADLINE_S = 15.0
MIN_ATTEMPT_S = 0.05      # no attempt with less than 50 ms left
BACKOFF_BASE_S = 0.1      # full jitter, base 100 ms, cap 1 s
BACKOFF_CAP_S = 1.0
BULKHEADS = {"llm-inference-service": 10, "speech-language-service": 4, "knowledge-service": 8}
DEFAULT_BULKHEAD = 16

request_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar("agn_request_deadline", default=None)

# AGN-DOC-19 §9.2 names; labels: service (the caller), dependency (the callee), method.
BREAKER_STATE = Gauge("resilience_breaker_state", "0 closed, 1 half-open, 2 open", ["service", "dependency", "method"])
REJECTED = Counter("resilience_rejected", "Calls refused before sending", ["service", "dependency", "method", "reason"])
RETRIES = Counter("resilience_retries", "Retried attempts", ["service", "dependency", "method"])
FALLBACKS = Counter("resilience_fallback", "Fallbacks used instead of a dependency's answer",
                    ["service", "dependency", "method"])


def remaining() -> float | None:
    """Seconds left in the current request, or None outside a request."""
    d = request_deadline.get()
    return None if d is None else d - time.monotonic()


def attempt_timeout(call_deadline_s: float) -> float:
    """Each attempt uses min(call deadline, remaining request time)."""
    left = remaining()
    return call_deadline_s if left is None else min(call_deadline_s, left)


def set_deadline(seconds: float) -> contextvars.Token:
    """Start (or tighten, never extend past an inherited deadline) the budget for the current request."""
    new = time.monotonic() + seconds
    current = request_deadline.get()
    return request_deadline.set(new if current is None else min(current, new))


async def extend_deadline_for_ai() -> None:
    """FastAPI dependency for AI-backed routes: the 15 s request budget instead of the ordinary 2 s. It runs in the
    endpoint's task, so the endpoint and everything it awaits see the longer deadline."""
    request_deadline.set(time.monotonic() + AI_DEADLINE_S)


def start_detached(coro) -> asyncio.Task:
    """Start background work from inside a request (a manual forecasting run, an ingestion replay). The task keeps
    the request's context (trace, request id for logs) but not its deadline: otherwise every call it makes fails
    with "no time left" once the 2 s request budget is spent, long after the 202 was sent."""
    ctx = contextvars.copy_context()
    ctx.run(request_deadline.set, None)
    return asyncio.create_task(coro, context=ctx)


def backoff(attempt: int, rng: Callable[[], float] = random.random) -> float:
    """Full-jitter delay before retry number `attempt` (1-based)."""
    return rng() * min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (attempt - 1))


def record_fallback(service: str, callee: str, method: str) -> None:
    FALLBACKS.labels(service, callee, method).inc()


def unavailable(callee: str, why: str, retry_after: int = 1) -> AgnError:
    """AGN-DOC-19 §3.2: an open breaker or a full bulkhead is PLT_SERVICE_UNAVAILABLE (503) with Retry-After."""
    return AgnError("PLT_SERVICE_UNAVAILABLE", f"{callee} is not available right now ({why}).", http_status=503,
                    headers={"Retry-After": str(retry_after)})


class CircuitBreaker:
    """Per caller, callee and method: opens after 5 consecutive failures or ≥ 50 % failures over the last 20 calls,
    stays open 30 s, then lets exactly one trial call through (half-open)."""

    CLOSED, HALF_OPEN, OPEN = 0, 1, 2

    def __init__(self, labels: tuple[str, str, str], consecutive: int = 5, window: int = 20, ratio: float = 0.5,
                 open_s: float = 30.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.labels, self.consecutive, self.ratio, self.open_s, self.clock = labels, consecutive, ratio, open_s, clock
        self.results: deque[bool] = deque(maxlen=window)
        self.fails_in_row = 0
        self.state = self.CLOSED
        self.opened_at = 0.0
        self.trial_out = False
        BREAKER_STATE.labels(*labels).set(self.CLOSED)

    def _set(self, state: int) -> None:
        self.state = state
        BREAKER_STATE.labels(*self.labels).set(state)

    def retry_after(self) -> int:
        return max(1, round(self.open_s - (self.clock() - self.opened_at)))

    def allow(self) -> bool:
        if self.state == self.OPEN and self.clock() - self.opened_at >= self.open_s:
            self._set(self.HALF_OPEN)
            self.trial_out = False
        if self.state == self.HALF_OPEN:
            if self.trial_out:
                return False
            self.trial_out = True
            return True
        return self.state == self.CLOSED

    def success(self) -> None:
        self.fails_in_row = 0
        if self.state == self.HALF_OPEN:
            self.results.clear()
            self._set(self.CLOSED)
        self.results.append(True)

    def abandon(self) -> None:
        """The admitted call ended without a verdict (cancelled, or no time left to send it)."""
        if self.state == self.HALF_OPEN:
            self.trial_out = False

    def failure(self) -> None:
        if self.state == self.HALF_OPEN:
            self._open()
            return
        self.fails_in_row += 1
        self.results.append(False)
        full = len(self.results) == self.results.maxlen
        if self.fails_in_row >= self.consecutive or (full and self.results.count(False) / len(self.results) >= self.ratio):
            self._open()

    def _open(self) -> None:
        self.opened_at = self.clock()
        self.fails_in_row = 0
        self.results.clear()
        self.trial_out = False
        self._set(self.OPEN)


class Bulkhead:
    """Caps concurrent calls to one dependency; excess calls are refused at once rather than queued."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.active = 0

    def try_acquire(self) -> bool:
        if self.active >= self.limit:
            return False
        self.active += 1
        return True

    def release(self) -> None:
        self.active = max(0, self.active - 1)


async def sleep_backoff(attempt: int) -> bool:
    """Sleep before a retry; False when the request has too little time left for another attempt."""
    delay = backoff(attempt)
    left = remaining()
    if left is not None and left - delay < MIN_ATTEMPT_S:
        return False
    await asyncio.sleep(delay)
    return True
