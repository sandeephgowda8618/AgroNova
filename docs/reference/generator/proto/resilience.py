"""Resilience primitives for gRPC clients (AGN-DOC-19), clock-injectable for deterministic tests.
Breaker values are those of AGN-DOC-05 §6.1: open after 5 consecutive failures or ≥ 50% failures over 20 calls,
stay open 30 s, then half-open with one trial call."""
import random, threading
from collections import deque

CONSECUTIVE, RATE, WINDOW, OPEN_S = 5, 0.50, 20, 30.0
BACKOFF_BASE, BACKOFF_CAP = 0.1, 1.0
MIN_ATTEMPT_S = 0.05            # do not start an attempt with less budget than this


class Unavailable(Exception): code = "UNAVAILABLE"
class DeadlineExceeded(Exception): code = "DEADLINE_EXCEEDED"
class InvalidArgument(Exception): code = "INVALID_ARGUMENT"
RETRYABLE = (Unavailable, DeadlineExceeded)
GRPC_TO_PLT = {"UNAVAILABLE": "PLT_SERVICE_UNAVAILABLE", "DEADLINE_EXCEEDED": "PLT_TIMEOUT", "CIRCUIT_OPEN": "PLT_SERVICE_UNAVAILABLE",
               "BULKHEAD_FULL": "PLT_SERVICE_UNAVAILABLE", "INVALID_ARGUMENT": "PLT_VALIDATION_FAILED"}


class Clock:
    def __init__(self, t=0.0): self.t = t
    def now(self): return self.t
    def sleep(self, s): self.t += s


class Deadline:
    """The caller's request budget, propagated as the gRPC deadline of every downstream attempt."""
    def __init__(self, clock, seconds): self.clock, self.end = clock, clock.now() + seconds
    def remaining(self): return max(0.0, self.end - self.clock.now())


class CircuitBreaker:
    def __init__(self, clock, consecutive=CONSECUTIVE, rate=RATE, window=WINDOW, open_s=OPEN_S):
        self.clock, self.consecutive, self.rate, self.window, self.open_s = clock, consecutive, rate, window, open_s
        self.state, self.fails_in_row, self.results, self.opened_at, self.trial = "CLOSED", 0, deque(maxlen=window), 0.0, False
        self.transitions = []

    def _to(self, s): self.state = s; self.transitions.append((round(self.clock.now(), 2), s))

    def allow(self):
        if self.state == "OPEN" and self.clock.now() - self.opened_at >= self.open_s:
            self._to("HALF_OPEN"); self.trial = False
        if self.state == "CLOSED": return True
        if self.state == "HALF_OPEN" and not self.trial:
            self.trial = True; return True
        return False

    def record(self, ok):
        if self.state == "HALF_OPEN":
            if ok: self._to("CLOSED"); self.fails_in_row = 0; self.results.clear()
            else: self._to("OPEN"); self.opened_at = self.clock.now()
            return
        self.results.append(ok); self.fails_in_row = 0 if ok else self.fails_in_row + 1
        full = len(self.results) == self.window
        if self.fails_in_row >= self.consecutive or (full and self.results.count(False) / self.window >= self.rate):
            self._to("OPEN"); self.opened_at = self.clock.now()


class Bulkhead:
    """Caps concurrent calls to one dependency; excess calls fail immediately instead of queueing."""
    def __init__(self, limit): self.sem = threading.BoundedSemaphore(limit)
    def acquire(self): return self.sem.acquire(blocking=False)
    def release(self): self.sem.release()


class CallResult:
    def __init__(self, value=None, error=None, attempts=0, fallback=False, elapsed=0.0):
        self.value, self.error, self.attempts, self.fallback, self.elapsed = value, error, attempts, fallback, elapsed
    @property
    def plt_code(self): return GRPC_TO_PLT.get(self.error) if self.error else None


def call(fn, *, clock, deadline, attempt_timeout, retries, idempotent, breaker=None, bulkhead=None, fallback=None, rng=None):
    """fn(timeout) performs one attempt and advances the clock. Retries only retryable errors of idempotent calls,
    with full-jitter exponential backoff, and only while the remaining deadline allows a useful attempt."""
    rng = rng or random.Random(0); start = clock.now(); attempts = 0; err = None
    if bulkhead and not bulkhead.acquire():
        return _done(fallback, "BULKHEAD_FULL", 0, start, clock)
    try:
        for i in range(retries + 1 if idempotent else 1):
            if breaker and not breaker.allow():
                err = "CIRCUIT_OPEN"; break
            budget = deadline.remaining()
            if budget < MIN_ATTEMPT_S:
                err = err or "DEADLINE_EXCEEDED"; break
            attempts += 1
            try:
                v = fn(min(attempt_timeout, budget))
                if breaker: breaker.record(True)
                return CallResult(v, None, attempts, False, clock.now() - start)
            except InvalidArgument:
                return CallResult(None, "INVALID_ARGUMENT", attempts, False, clock.now() - start)   # caller's fault: no retry, no breaker count
            except RETRYABLE as e:
                err = e.code
                if breaker: breaker.record(False)
            if i < retries:
                pause = rng.uniform(0, min(BACKOFF_CAP, BACKOFF_BASE * 2 ** i))
                if deadline.remaining() - pause < MIN_ATTEMPT_S: break
                clock.sleep(pause)
        return _done(fallback, err, attempts, start, clock)
    finally:
        if bulkhead: bulkhead.release()


def _done(fallback, err, attempts, start, clock):
    if fallback is not None:
        return CallResult(fallback(), err, attempts, True, clock.now() - start)
    return CallResult(None, err, attempts, False, clock.now() - start)
