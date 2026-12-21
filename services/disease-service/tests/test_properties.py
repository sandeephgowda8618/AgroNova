"""TS-01 property-based test of the BR-DIS-003 decision rule (AGN-DOC-22 §6, §14), 400 generated cases."""
import numpy as np
from app import vision
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.test_disease import CLASSES, THRESHOLDS

SET = settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
probs = st.lists(st.floats(0.0001, 1.0), min_size=len(CLASSES), max_size=len(CLASSES)).map(
    lambda v: np.array(v) / sum(v))
crops = sorted({c.split("__")[0].lower() for c in CLASSES})


@SET
@given(probs, st.sampled_from([None, *crops]), st.floats(0, 1))
def test_decision_rule_holds_for_any_probabilities(p, crop, leaf):  # BR-DIS-003, FR-DIS-004
    state, top3 = vision.decide(p, CLASSES, THRESHOLDS, crop, leaf, 0.5)
    if leaf < 0.5:
        assert (state, top3) == ("REJECTED", [])
        return
    assert len(top3) == 3
    assert [x[1] for x in top3] == sorted((x[1] for x in top3), reverse=True)
    if crop:
        assert all(x[0].startswith(crop.upper() + "__") for x in top3 if x[1] > 0), top3
    t1, t2 = top3[0][1], top3[1][1]
    unsure = t1 < THRESHOLDS["top1_min"] or round(t1 - t2, 6) < THRESHOLDS["margin_min"]
    assert (state == "UNSURE") == unsure, (state, t1, t2)
    if state == "HEALTHY":
        assert top3[0][0].endswith("__HEALTHY")
