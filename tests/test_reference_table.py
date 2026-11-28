"""Phase 2 acceptance: reproduce the reference (lower, upper) table from spec Section 5.4 exactly."""
import pytest
from conftest import OBS_SETS, run

# (lower, upper) for complete, partial, sparse — copied from AGENT_INSTRUCTIONS.md Section 5.4.
REFERENCE = {
    "S01": [(19, 19), (11, 59), (2, 196)],
    "S02": [(21, 21), (12, 65), (3, 178)],
    "S03": [(17, 17), (9, 78), (4, 208)],
    "S04": [(5, 5), (5, 79), (3, 231)],
    "S05": [(54, 54), (33, 94), (9, 227)],
    "S06": [(63, 63), (37, 227), (17, 426)],
    "S07": [(38, 38), (20, 159), (12, 360)],
    "S08": [(38, 38), (20, 159), (12, 360)],
    "S09": [(51, 51), (27, 161), (11, 350)],
    "S10": [(113, 113), (68, 200), (21, 361)],
    "S11": [(6, 6), (3, 42), (2, 176)],
    "S12": [(0, 0), (0, 0), (0, 0)],
}


@pytest.mark.parametrize("sid", sorted(REFERENCE))
@pytest.mark.parametrize("i, obs", list(enumerate(OBS_SETS)))
def test_reference_numbers(sid, i, obs):
    r = run(sid, obs)
    assert r["status"] == "SUCCESS"
    assert (r["lower"], r["upper"]) == REFERENCE[sid][i]
