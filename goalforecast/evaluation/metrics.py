"""Probabilistic forecast metrics, written out explicitly so each is easy to explain.

All functions take ``y`` as integer class labels and ``probs`` as an (n, k)
matrix whose rows sum to 1. For soccer the classes are ordered
0 = home win, 1 = draw, 2 = away win; for the NFL, 0 = away win, 1 = home win.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

EPS = 1e-15


def per_match_log_loss(y: np.ndarray, probs: np.ndarray) -> np.ndarray:
    p = np.clip(probs[np.arange(len(y)), y], EPS, 1.0)
    return -np.log(p)


def log_loss(y: np.ndarray, probs: np.ndarray) -> float:
    """Mean negative log probability given to what happened. Uniform 3-way = ln 3 = 1.099."""
    return float(np.mean(per_match_log_loss(y, probs)))


def brier(y: np.ndarray, probs: np.ndarray) -> float:
    """Multiclass Brier: mean squared distance between the probability vector and the one-hot outcome.

    For two classes this is 2x the usual binary Brier score; use ``binary_brier`` there.
    """
    onehot = np.eye(probs.shape[1])[y]
    return float(np.mean(np.sum((probs - onehot) ** 2, axis=1)))


def binary_brier(y: np.ndarray, p_positive: np.ndarray) -> float:
    return float(np.mean((p_positive - y) ** 2))


def accuracy(y: np.ndarray, probs: np.ndarray) -> float:
    return float(np.mean(probs.argmax(axis=1) == y))


def per_match_rps(y: np.ndarray, probs: np.ndarray) -> np.ndarray:
    """Ranked probability score for ordered outcomes (home win < draw < away win).

    Unlike log loss and Brier, RPS knows that predicting a draw when the home
    side won is "less wrong" than predicting an away win.
    """
    k = probs.shape[1]
    cum_p = np.cumsum(probs, axis=1)[:, :-1]
    cum_o = np.cumsum(np.eye(k)[y], axis=1)[:, :-1]
    return np.sum((cum_p - cum_o) ** 2, axis=1) / (k - 1)


def rps(y: np.ndarray, probs: np.ndarray) -> float:
    return float(np.mean(per_match_rps(y, probs)))


def calibration_table(p: np.ndarray, outcome: np.ndarray, n_bins: int = 10) -> pd.DataFrame:
    """Quantile-binned reliability table for one class: mean predicted vs observed frequency."""
    order = np.argsort(p, kind="stable")
    bins = np.array_split(order, n_bins)
    rows = [
        {"mean_predicted": float(p[b].mean()), "observed": float(outcome[b].mean()), "n": int(len(b))}
        for b in bins
        if len(b)
    ]
    return pd.DataFrame(rows)


def expected_calibration_error(p: np.ndarray, outcome: np.ndarray, n_bins: int = 10) -> float:
    t = calibration_table(p, outcome, n_bins)
    return float(np.sum(t["n"] * (t["mean_predicted"] - t["observed"]).abs()) / t["n"].sum())


def paired_bootstrap(loss_a: np.ndarray, loss_b: np.ndarray, n_boot: int = 2000, seed: int = 0) -> dict:
    """Mean of (a - b) per match with a 95% bootstrap interval.

    Negative means model a has lower loss than model b. Matches are resampled
    independently, which ignores correlation within a matchweek, so the
    interval is if anything a little too narrow.
    """
    d = np.asarray(loss_a) - np.asarray(loss_b)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(n_boot, len(d)))
    means = d[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean_diff": float(d.mean()), "ci95": [float(lo), float(hi)], "n": int(len(d))}
