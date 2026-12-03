from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from goalforecast.data.schema import Column, SchemaError, TableSchema
from goalforecast.evaluation import metrics as M
from goalforecast.evaluation.market import (
    american_to_decimal,
    implied_from_decimal,
    implied_from_moneylines,
    overround,
)


def test_uniform_log_loss_is_ln3():
    y = np.array([0, 1, 2, 0])
    assert M.log_loss(y, np.full((4, 3), 1 / 3)) == pytest.approx(math.log(3))


def test_brier_perfect_and_worst():
    y = np.array([0, 2])
    assert M.brier(y, np.eye(3)[y]) == 0.0
    assert M.brier(y, np.eye(3)[[1, 0]]) == pytest.approx(2.0)


def test_rps_rewards_near_misses():
    y = np.array([0])  # home win happened
    draw_guess = M.rps(y, np.array([[0.0, 1.0, 0.0]]))
    away_guess = M.rps(y, np.array([[0.0, 0.0, 1.0]]))
    assert draw_guess == pytest.approx(0.5)
    assert away_guess == pytest.approx(1.0)
    assert M.rps(y, np.array([[1.0, 0.0, 0.0]])) == 0.0


def test_calibration_table_and_ece_on_perfectly_calibrated_data():
    rng = np.random.default_rng(0)
    p = rng.uniform(0, 1, 200_000)
    outcome = (rng.uniform(0, 1, p.size) < p).astype(float)
    t = M.calibration_table(p, outcome, n_bins=10)
    assert len(t) == 10 and t["n"].sum() == p.size
    assert M.expected_calibration_error(p, outcome) < 0.01


def test_paired_bootstrap_sign():
    a = np.full(500, 0.9)
    b = np.full(500, 1.0)
    r = M.paired_bootstrap(a, b)
    assert r["mean_diff"] == pytest.approx(-0.1)
    assert r["ci95"][1] < 0


def test_market_margin_removed():
    odds = np.array([[2.0, 3.4, 4.0], [1.5, 4.5, 7.0]])
    probs = implied_from_decimal(odds)
    np.testing.assert_allclose(probs.sum(axis=1), 1.0)
    assert (overround(odds) > 0).all()
    assert probs[1, 0] > probs[0, 0]


def test_american_odds():
    np.testing.assert_allclose(american_to_decimal(np.array([150, -200])), [2.5, 1.5])
    p = implied_from_moneylines(np.array([-200.0]), np.array([170.0]))
    assert 0.6 < p[0] < 0.7


def test_schema_validation_catches_problems():
    schema = TableSchema("t", (Column("a", "int", min=0), Column("b", "str", allowed=("x", "y"))), unique=("a",))
    schema.validate(pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}))
    with pytest.raises(SchemaError, match="missing"):
        schema.validate(pd.DataFrame({"a": [1]}))
    with pytest.raises(SchemaError, match="min"):
        schema.validate(pd.DataFrame({"a": [-1], "b": ["x"]}))
    with pytest.raises(SchemaError, match="unexpected"):
        schema.validate(pd.DataFrame({"a": [1], "b": ["z"]}))
    with pytest.raises(SchemaError, match="duplicate"):
        schema.validate(pd.DataFrame({"a": [1, 1], "b": ["x", "y"]}))
