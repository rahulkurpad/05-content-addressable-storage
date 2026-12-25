"""Statistics used by the revised analysis: size-matched interpolation and a stratified permutation test."""

import math

import numpy as np


def auc(pos, neg) -> float:
    """P(pos > neg) with ties counted half."""
    pos, neg = np.asarray(pos, float), np.asarray(neg, float)
    sn = np.sort(neg)
    below = np.searchsorted(sn, pos, side="left")
    upto = np.searchsorted(sn, pos, side="right")
    return float((below.sum() + 0.5 * (upto - below).sum()) / (len(pos) * len(neg)))


def interp_at(points, target: float):
    """Linear interpolation in log(size) of a value at `target` size.

    points: iterable of (size, value). Returns (value, lower_size, upper_size, weight_on_lower) or None when the
    target is outside the measured range (no extrapolation).
    """
    pts = sorted(points)
    for (s0, v0), (s1, v1) in zip(pts, pts[1:]):
        if s0 <= target <= s1:
            if s0 == s1:
                return v0, s0, s1, 1.0
            w = (math.log(s1) - math.log(target)) / (math.log(s1) - math.log(s0))
            return w * v0 + (1 - w) * v1, s0, s1, w
    return None


def direction_neutral(a: float) -> float:
    """max(AUC, 1 - AUC): the pairwise ranking accuracy of the better fixed rule ("faster means present" or "slower means present")."""
    return max(a, 1.0 - a)


def pooled_auc(cell_pairs) -> float:
    h = np.concatenate([c[0] for c in cell_pairs])
    m = np.concatenate([c[1] for c in cell_pairs])
    return auc(h, m)


def stratified_perm_test(cells: dict, n_perm: int, rng) -> dict:
    """Two-sided permutation test of the mean over strata of the pooled AUC.

    cells: {stratum: [(present_values, absent_values), ...]} where every inner pair is one exchangeable unit
    (here: one run at one object size). Labels are shuffled only inside a unit, so run-level drift in load
    cannot create a difference between the classes. Larger values must mean "present is faster".
    Returns the observed statistic, the two-sided p-value (add-one correction), the null mean and the null mean of
    the direction-neutral statistic max(AUC, 1 - AUC), the value that statistic takes on average with no signal.
    The p-value tests |AUC - 0.5| and so applies to the direction-neutral statistic as well.
    """
    strata = list(cells.values())
    obs = float(np.mean([pooled_auc(c) for c in strata]))
    dev = abs(obs - 0.5)
    count = 0
    null = np.empty(n_perm)
    for i in range(n_perm):
        vals = []
        for c in strata:
            pairs = []
            for h, m in c:
                allv = rng.permutation(np.concatenate([h, m]))
                pairs.append((allv[: len(h)], allv[len(h) :]))
            vals.append(pooled_auc(pairs))
        null[i] = np.mean(vals)
        if abs(null[i] - 0.5) >= dev - 1e-12:
            count += 1
    return {"stat": obs, "p": (count + 1) / (n_perm + 1), "null_mean": float(null.mean()),
            "null_neutral_mean": float(np.maximum(null, 1.0 - null).mean()), "n_perm": n_perm}
