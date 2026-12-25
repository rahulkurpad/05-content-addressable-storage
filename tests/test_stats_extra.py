import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
from stats_extra import auc, direction_neutral, interp_at, stratified_perm_test  # noqa: E402


def test_auc_basic():
    assert auc([3, 4], [1, 2]) == 1.0
    assert auc([1, 2], [3, 4]) == 0.0
    assert auc([1, 1], [1, 1]) == 0.5


def test_interp_exact_and_log_midpoint():
    pts = [(4.0, 10.0), (16.0, 20.0)]
    v, lo, hi, w = interp_at(pts, 8.0)
    assert (lo, hi) == (4.0, 16.0)
    assert w == pytest.approx(0.5)
    assert v == pytest.approx(15.0)
    assert interp_at(pts, 4.0)[0] == pytest.approx(10.0)
    assert interp_at(pts, 16.0)[0] == pytest.approx(20.0)


def test_interp_refuses_to_extrapolate():
    assert interp_at([(4.0, 1.0), (8.0, 2.0)], 9.0) is None
    assert interp_at([(4.0, 1.0), (8.0, 2.0)], 3.0) is None


def test_perm_detects_separation_and_accepts_noise():
    rng = np.random.default_rng(1)
    sep = {s: [(rng.normal(1.0, 0.3, 20), rng.normal(0.0, 0.3, 20)) for _ in range(3)] for s in range(2)}
    r = stratified_perm_test(sep, 200, np.random.default_rng(2))
    assert r["stat"] > 0.95
    assert r["p"] < 0.02
    noise = {s: [(rng.normal(0, 1, 20), rng.normal(0, 1, 20)) for _ in range(3)] for s in range(2)}
    r = stratified_perm_test(noise, 200, np.random.default_rng(3))
    assert r["p"] > 0.05


def test_perm_p_is_never_zero():
    sep = {0: [(np.arange(20.0) + 100, np.arange(20.0))]}
    r = stratified_perm_test(sep, 50, np.random.default_rng(0))
    assert r["p"] == pytest.approx(1 / 51)


def test_direction_neutral_is_symmetric_and_keeps_strength():
    assert direction_neutral(0.36) == pytest.approx(0.64)
    assert direction_neutral(0.64) == pytest.approx(0.64)
    assert direction_neutral(0.5) == 0.5
    assert direction_neutral(auc([1, 2], [3, 4])) == 1.0


def test_perm_is_two_sided_and_reports_neutral_null():
    rng = np.random.default_rng(4)
    cells = {s: [(rng.normal(0.0, 1, 20), rng.normal(0.4, 1, 20)) for _ in range(3)] for s in range(2)}
    r = stratified_perm_test(cells, 300, np.random.default_rng(5))
    flipped = {s: [(m, h) for h, m in c] for s, c in cells.items()}
    f = stratified_perm_test(flipped, 300, np.random.default_rng(5))
    assert r["stat"] < 0.5 and f["stat"] == pytest.approx(1 - r["stat"])
    assert r["p"] < 0.05 and f["p"] < 0.05
    assert 0.5 <= r["null_neutral_mean"] < direction_neutral(r["stat"])
