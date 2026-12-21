"""TS-01 property-based test of the intermittent-demand forecasts (FR-MKT-011; AGN-DOC-22 §14), 400 cases."""
import numpy as np
from app import pipeline as P
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

SET = settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@SET
@given(st.lists(st.one_of(st.just(0.0), st.floats(0.1, 1000)), min_size=8, max_size=120), st.floats(0.05, 0.5))
def test_croston_sba_tsb_are_non_negative_and_sba_shrinks(y, alpha):  # FR-MKT-011
    y = np.asarray(y)
    c, s, t = (P.croston(y, 4, alpha, v) for v in ("croston", "sba", "tsb"))
    assert (c >= 0).all() and (s >= 0).all() and (t >= 0).all()
    assert (s <= c + 1e-9).all()  # SBA applies the (1 - alpha/2) bias correction to Croston
    if y.max() == 0:
        assert c.sum() == 0 and t.sum() == 0
