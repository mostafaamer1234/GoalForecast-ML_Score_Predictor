from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from goalforecast.evaluation.backtest import nfl_training_table, soccer_training_table
from goalforecast.features.nfl import FEATURES as NFL_FEATURES
from goalforecast.features.soccer import FEATURES as SOCCER_FEATURES
from goalforecast.models.dixon_coles import DixonColes, tau, walk_forward_dixon_coles
from goalforecast.models.nfl_score import NFLScoreModel
from goalforecast.models.outcome import ENSEMBLE, ENSEMBLE_MEMBERS, OutcomeModelSet, average_probs


def test_tau_only_touches_low_scores():
    x = np.array([0, 0, 1, 1, 2, 3])
    y = np.array([0, 1, 0, 1, 2, 0])
    t = tau(x, y, np.full(6, 1.5), np.full(6, 1.1), 0.1)
    assert t[0] == pytest.approx(1 - 1.5 * 1.1 * 0.1)
    assert t[3] == pytest.approx(0.9)
    assert np.all(t[4:] == 1.0)


def test_dixon_coles_recovers_team_ordering(soccer_matches):
    league = soccer_matches[soccer_matches["league"] == "E0"]
    dc = DixonColes(xi=0.0).fit(league)
    # synthetic strengths increase with the team index
    strongest, weakest = "E0_team_9", "E0_team_0"
    assert dc.attack[strongest] > dc.attack[weakest]
    assert dc.defence[strongest] < dc.defence[weakest]
    assert dc.home_adv > 0
    p = dc.outcome_probs(strongest, weakest)
    assert p.sum() == pytest.approx(1.0)
    assert p[0] > p[2]
    mat = dc.score_matrix(strongest, weakest)
    assert mat.sum() == pytest.approx(1.0)
    assert (mat >= 0).all()
    top = dc.top_scorelines(strongest, weakest, n=3)
    assert top[0]["prob"] >= top[1]["prob"] >= top[2]["prob"]


def test_dixon_coles_unknown_team_gets_weak_prior(soccer_matches):
    dc = DixonColes().fit(soccer_matches[soccer_matches["league"] == "E0"])
    att, deff = dc.params("promoted_fc")
    assert att < np.mean(list(dc.attack.values()))
    assert deff > np.mean(list(dc.defence.values()))


def test_walk_forward_dixon_coles_shapes(soccer_matches):
    league = soccer_matches[soccer_matches["league"] == "E0"]
    targets = league[league["season"] == 2021]
    probs = walk_forward_dixon_coles(league, targets)
    assert probs.shape == (len(targets), 3)
    np.testing.assert_allclose(probs.sum(axis=1), 1.0)


def test_outcome_model_set_soccer(soccer_matches):
    df = soccer_training_table(soccer_matches)
    train, test = df[df["season"] < 2021], df[df["season"] == 2021]
    ms = OutcomeModelSet(n_classes=3).fit(train[SOCCER_FEATURES], train["y"].to_numpy(), train["season"].to_numpy())
    probs = ms.predict_proba(test[SOCCER_FEATURES])
    for name in (*ENSEMBLE_MEMBERS, ENSEMBLE, "random_forest", "xgboost"):
        assert probs[name].shape == (len(test), 3)
        np.testing.assert_allclose(probs[name].sum(axis=1), 1.0, atol=1e-6)


def test_outcome_model_set_binary_and_score_model(nfl_games):
    df = nfl_training_table(nfl_games)
    df = df[~df["tie"]]
    train, test = df[df["season"] < 2023], df[df["season"] == 2023]
    ms = OutcomeModelSet(n_classes=2, include_raw=False).fit(
        train[NFL_FEATURES], train["y"].to_numpy(), train["season"].to_numpy()
    )
    p = ms.predict_proba(test[NFL_FEATURES])[ENSEMBLE]
    assert p.shape == (len(test), 2)
    sm = NFLScoreModel().fit(train[NFL_FEATURES], train["margin"].to_numpy(), train["total"].to_numpy())
    wp = sm.win_prob(test[NFL_FEATURES])
    assert ((wp > 0) & (wp < 1)).all()
    assert 5 < sm.sd_margin < 25
    sim = sm.simulate(test[NFL_FEATURES].iloc[[0]], n=5000)
    assert sim["home_points_80"][0] <= sim["expected_home_points"] <= sim["home_points_80"][1] + 1
    assert abs(sim["p_home_win_sim"] - wp[0]) < 0.05


def test_average_probs_weights_and_normalises():
    a = np.array([[0.5, 0.3, 0.2]])
    b = np.array([[0.1, 0.1, 0.8]])
    np.testing.assert_allclose(average_probs([a, b]), [[0.3, 0.2, 0.5]])
    np.testing.assert_allclose(average_probs([a, b], [3, 1]), [[0.4, 0.25, 0.35]])


def test_calibration_needs_enough_seasons():
    X = pd.DataFrame({"x": np.arange(20.0)})
    with pytest.raises(ValueError):
        OutcomeModelSet(n_classes=2).fit(X, np.arange(20) % 2, np.repeat([2020, 2021], 10))
