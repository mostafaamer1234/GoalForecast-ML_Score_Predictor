"""Look-ahead (leakage) tests: the property the whole evaluation rests on.

The core test is a perturbation test: if we change every result from a cutoff
date onward, no feature for a match played on or before that date may change.
That catches both "used its own result" and "used a same-day result" bugs.
"""

from __future__ import annotations

import copy
import pickle

import numpy as np
import pandas as pd
import pytest

from goalforecast.evaluation.backtest import season_split
from goalforecast.features.nfl import FEATURES as NFL_FEATURES
from goalforecast.features.nfl import NFLFeatureBuilder, build_nfl_features
from goalforecast.features.soccer import FEATURES as SOCCER_FEATURES
from goalforecast.features.soccer import SoccerFeatureBuilder, build_soccer_features
from goalforecast.models.dixon_coles import DixonColes
from goalforecast.models.outcome import season_calibration_splits


def _scramble_soccer(df: pd.DataFrame, from_date: pd.Timestamp, seed: int = 99) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    out = df.copy()
    mask = out["date"] >= from_date
    out.loc[mask, "home_goals"] = rng.integers(0, 6, mask.sum())
    out.loc[mask, "away_goals"] = rng.integers(0, 6, mask.sum())
    hg, ag = out["home_goals"], out["away_goals"]
    out["result"] = np.where(hg > ag, "H", np.where(hg == ag, "D", "A"))
    out.loc[mask, "home_sot"] = rng.integers(0, 15, mask.sum()).astype(float)
    out.loc[mask, "away_sot"] = rng.integers(0, 15, mask.sum()).astype(float)
    return out


@pytest.mark.parametrize("quantile", [0.3, 0.6, 0.9])
def test_soccer_features_ignore_results_from_the_same_day_onward(soccer_matches, quantile):
    cutoff = soccer_matches["date"].quantile(quantile).normalize()
    cutoff = soccer_matches.loc[soccer_matches["date"] >= cutoff, "date"].min()  # a real match day
    original = build_soccer_features(soccer_matches)
    perturbed = build_soccer_features(_scramble_soccer(soccer_matches, cutoff))
    upto = soccer_matches["date"] <= cutoff
    pd.testing.assert_frame_equal(original.loc[upto, SOCCER_FEATURES], perturbed.loc[upto, SOCCER_FEATURES])
    # sanity: the perturbation does change later features, so the test has teeth
    later = soccer_matches["date"] > cutoff
    if later.any():
        assert not original.loc[later, SOCCER_FEATURES].equals(perturbed.loc[later, SOCCER_FEATURES])


def test_nfl_features_ignore_results_from_the_same_day_onward(nfl_games):
    cutoff = nfl_games["date"].iloc[len(nfl_games) // 2]
    rng = np.random.default_rng(5)
    perturbed = nfl_games.copy()
    mask = perturbed["date"] >= cutoff
    perturbed.loc[mask, "home_score"] = rng.integers(0, 50, mask.sum())
    perturbed.loc[mask, "away_score"] = rng.integers(0, 50, mask.sum())
    a = build_nfl_features(nfl_games)
    b = build_nfl_features(perturbed)
    upto = nfl_games["date"] <= cutoff
    pd.testing.assert_frame_equal(a.loc[upto, NFL_FEATURES], b.loc[upto, NFL_FEATURES])
    assert not a.loc[~upto, NFL_FEATURES].equals(b.loc[~upto, NFL_FEATURES])


def test_soccer_features_for_is_pure(soccer_matches):
    builder = SoccerFeatureBuilder()
    builder.transform(soccer_matches.iloc[:200])
    before = pickle.dumps(builder)
    builder.features_for("E0", "E0_team_0", "E0_team_1", pd.Timestamp("2030-01-01"), 2030)
    builder.features_for("E0", "brand_new_team", "E0_team_1", pd.Timestamp("2030-01-01"), 2030)
    assert pickle.dumps(builder) == before


def test_nfl_features_for_is_pure(nfl_games):
    builder = NFLFeatureBuilder()
    builder.transform(nfl_games.iloc[:100])
    before = pickle.dumps(builder)
    builder.features_for("BUF", "MIA", pd.Timestamp("2030-01-01"), 2030, neutral=True)
    assert pickle.dumps(builder) == before


def test_train_serve_parity_soccer(soccer_matches):
    """Serving features (features_for on the live state) equal the training-table features."""
    last_day = soccer_matches["date"].max()
    table = build_soccer_features(soccer_matches)
    builder = SoccerFeatureBuilder()
    builder.transform(soccer_matches[soccer_matches["date"] < last_day])
    for m in soccer_matches[soccer_matches["date"] == last_day].itertuples():
        served = builder.features_for(m.league, m.home_team, m.away_team, m.date, m.season)
        expected = table.loc[m.Index, SOCCER_FEATURES].astype(float).to_dict()
        assert served == pytest.approx(expected)


def test_train_serve_parity_nfl(nfl_games):
    last_day = nfl_games["date"].max()
    table = build_nfl_features(nfl_games)
    builder = NFLFeatureBuilder()
    builder.transform(nfl_games[nfl_games["date"] < last_day])
    for g in nfl_games[nfl_games["date"] == last_day].itertuples():
        served = builder.features_for(g.home_team, g.away_team, g.date, g.season, g.neutral, g.div_game, g.playoff)
        assert served == pytest.approx(table.loc[g.Index, NFL_FEATURES].astype(float).to_dict())


def test_no_market_information_in_features():
    for name in SOCCER_FEATURES + NFL_FEATURES:
        assert not any(tok in name for tok in ("odds", "moneyline", "spread", "total_line", "result", "score"))


def test_season_split_never_trains_on_test_or_later_seasons(soccer_matches):
    train, test = season_split(soccer_matches, 2021, first_train_season=2020)
    assert set(train["season"]) == {2020}  # 2018-2019 excluded as burn-in
    assert set(test["season"]) == {2021}
    assert train["date"].max() < test["date"].min()


def test_calibration_folds_are_time_ordered():
    seasons = np.repeat([2015, 2016, 2017, 2018], 10)
    for train_idx, cal_idx in season_calibration_splits(seasons, n_folds=2):
        assert seasons[train_idx].max() < seasons[cal_idx].min()
        assert len(set(seasons[cal_idx])) == 1


def test_dixon_coles_ignores_matches_on_or_after_fit_date(soccer_matches):
    league = soccer_matches[soccer_matches["league"] == "E0"]
    as_of = league["date"].iloc[len(league) * 2 // 3]
    a = DixonColes().fit(league, as_of=as_of)
    b = DixonColes().fit(_scramble_soccer(league, as_of), as_of=as_of)
    assert a.attack == pytest.approx(b.attack)
    assert a.rho == pytest.approx(b.rho)


def test_new_season_regression_is_consistent_between_features_and_update(soccer_matches):
    """features_for applies a pending summer regression virtually; update makes it real with the same values."""
    builder = SoccerFeatureBuilder()
    first_season = soccer_matches[soccer_matches["season"] == 2019]
    builder.transform(first_season)
    nxt = soccer_matches[soccer_matches["season"] == 2020].iloc[0]
    virtual = builder.features_for(nxt.league, nxt.home_team, nxt.away_team, nxt.date, 2020)
    real = copy.deepcopy(builder)
    real.update(nxt)
    lg = real.leagues[nxt.league]
    # ratings of teams not in this match equal the virtually regressed values
    other = next(t for t in lg.ratings if t not in (nxt.home_team, nxt.away_team))
    view = builder._ratings_view(nxt.league, 2020)
    assert lg.ratings[other] == pytest.approx(view[other])
    assert virtual["home_elo"] == pytest.approx(view[nxt.home_team])
