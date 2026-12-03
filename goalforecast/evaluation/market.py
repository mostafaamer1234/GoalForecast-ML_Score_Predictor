"""Bookmaker odds -> probabilities with the margin removed.

A bookmaker's implied probabilities (1 / decimal odds) sum to more than 1;
the excess is the margin ("overround", typically 2-6%). We remove it by
proportional normalisation, the simplest standard method. (Shin's method or
the power method treat the favourite-longshot bias better; the difference is
small for the purpose of a benchmark.)
"""

from __future__ import annotations

import numpy as np


def implied_from_decimal(odds: np.ndarray) -> np.ndarray:
    """(n, k) decimal odds -> (n, k) de-margined probabilities. Rows with NaN stay NaN."""
    inv = 1.0 / np.asarray(odds, dtype=float)
    return inv / inv.sum(axis=1, keepdims=True)


def overround(odds: np.ndarray) -> np.ndarray:
    return (1.0 / np.asarray(odds, dtype=float)).sum(axis=1) - 1.0


def american_to_decimal(ml: np.ndarray) -> np.ndarray:
    ml = np.asarray(ml, dtype=float)
    return np.where(ml > 0, 1.0 + ml / 100.0, 1.0 + 100.0 / np.abs(ml))


def implied_from_moneylines(home_ml: np.ndarray, away_ml: np.ndarray) -> np.ndarray:
    """De-margined P(home win) from American moneylines."""
    dec = np.column_stack([american_to_decimal(away_ml), american_to_decimal(home_ml)])
    return implied_from_decimal(dec)[:, 1]
