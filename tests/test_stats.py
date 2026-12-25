import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import common  # noqa: E402
from run_security import auc  # noqa: E402


def test_t_ci_matches_manual():
    v = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    m, lo, hi = common.t_ci(v)
    h = 2.571 * np.std(v, ddof=1) / np.sqrt(6)
    assert abs(m - 3.5) < 1e-12 and abs(lo - (3.5 - h)) < 1e-9 and abs(hi - (3.5 + h)) < 1e-9


def test_paired_and_single_sample():
    assert abs(common.paired_ci([3, 4, 5], [1, 2, 3])[0] - 2.0) < 1e-12
    assert np.isnan(common.t_ci([1.0])[1])


def test_auc_extremes_and_ties():
    assert auc([5, 6, 7], [1, 2, 3]) == 1.0
    assert auc([1, 2, 3], [5, 6, 7]) == 0.0
    assert auc([1, 1], [1, 1]) == 0.5


def test_auc_matches_pairwise_definition_with_ties():
    rng = np.random.default_rng(3)
    a, b = rng.integers(0, 8, 40), rng.integers(0, 8, 55)
    ref = np.mean([(x > b).sum() + 0.5 * (x == b).sum() for x in a]) / len(b)
    assert abs(auc(a, b) - ref) < 1e-12


def test_strategy_labels():
    assert common.spec_from_label("cdc-8k").avg == 8192
    assert common.spec_from_label("whole").kind == "whole"
