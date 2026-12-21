"""TS-01 property-based tests (AGN-DOC-22 §14), 400 generated cases each: the circuit breaker state machine
(AGN-DOC-19 §3.1) and log redaction (§9.1, AGN-DOC-20)."""
from agn_common import resilience as rz
from agn_common.logging import redact
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

SET = settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@SET
@given(st.lists(st.tuples(st.sampled_from(["ok", "fail", "abandon"]), st.floats(0, 40)), min_size=1, max_size=80))
def test_breaker_never_lets_calls_through_while_open(events):  # NFR-PLT-REL-003, AGN-DOC-19 §3.1
    clock = Clock()
    b = rz.CircuitBreaker(("a", "b", "M"), clock=clock)
    B = rz.CircuitBreaker
    for verdict, gap in events:
        clock.t += gap
        before, opened_at = b.state, b.opened_at
        if b.allow():
            if before == B.OPEN:  # admitted only once the open period is over, as the half-open trial
                assert clock.t - opened_at >= b.open_s and b.state == B.HALF_OPEN
            if b.state == B.HALF_OPEN:
                assert not b.allow()  # exactly one trial call while it is outstanding
            {"ok": b.success, "fail": b.failure, "abandon": b.abandon}[verdict]()
        else:
            assert b.state in (B.OPEN, B.HALF_OPEN)
            assert b.retry_after() >= 1


digits = st.text("0123456789", min_size=10, max_size=10).filter(lambda s: s[0] in "6789")
noise = st.text(st.characters(codec="utf-8", exclude_categories=("Cs",)), max_size=30)


@SET
@given(noise, digits, noise)
def test_mobile_numbers_never_survive_redaction(a, mobile, b):  # NFR-PLT-OBS-002, AGN-DOC-20
    out = redact(f"{a} {mobile} {b}")
    assert mobile not in out
    assert redact(out) == out  # idempotent
