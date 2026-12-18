"""The synthetic data must be deterministic, physically sensible and correctly cleaned."""
import numpy as np
import pytest

from forge.cleaning import clean
from forge.simulator import FAULTS, simulate_press_day


@pytest.fixture(scope="module")
def days():
    rng = np.random.default_rng(3)
    return [simulate_press_day("P-201", i, rng) for i in (0, 10)]


def test_deterministic():
    a = simulate_press_day("P-101", 2, np.random.default_rng(1))
    b = simulate_press_day("P-101", 2, np.random.default_rng(1))
    assert np.array_equal(np.nan_to_num(a.force), np.nan_to_num(b.force))


def test_cleaning_removes_every_defect(days):
    for raw in days:
        c = clean(raw)
        assert c.report["duplicates_removed"] == raw.defects["duplicates"]
        assert c.report["spikes_repaired"] <= raw.defects["spikes"] + 2
        assert not np.isnan(c.force).any() and not np.isnan(c.die_temp).any()
        assert len(np.unique(c.stroke_id)) == len(c.stroke_id)
        assert c.force.max() < 1.6 * 16000            # no spike survives


def test_colder_billets_need_more_force(days):
    c = clean(days[0])
    normal = c.label == 0
    slope = np.polyfit(c.billet_temp[normal], c.force.max(1)[normal], 1)[0]
    assert slope < 0                                  # physically expected sign


def test_die_wear_raises_force(days):
    early, late = clean(days[0]), clean(days[1])
    assert np.median(late.force.max(1)) > 1.03 * np.median(early.force.max(1))
    assert (late.label == FAULTS.index("die_wear")).mean() > 0.5
