from __future__ import annotations

import pandas as pd
import pytest

from goalforecast.features.soccer import SoccerFeatureBuilder
from tests.conftest import make_soccer_league


def test_returning_club_restarts_at_relegation_level():
    """A club that comes back up years later gets the promoted-team prior, not its stale rating."""
    df = make_soccer_league("E0", n_teams=12, seasons=(2018, 2019, 2020), seed=3)
    gone = "E0_team_11"  # strongest synthetic team: high rating before it "leaves"
    away_2019 = df[(df["season"] == 2019) & ((df["home_team"] == gone) | (df["away_team"] == gone))]
    df = df.drop(away_2019.index)  # absent for a season, back in 2020
    b = SoccerFeatureBuilder()
    b.transform(df[df["season"] < 2020])
    stale = b.leagues["E0"].ratings[gone]
    first = df[(df["season"] == 2020) & (df["home_team"] == gone)].iloc[0]
    x = b.features_for("E0", gone, first.away_team, first.date, 2020)
    view = b._ratings_view("E0", 2020)
    bottom3 = sorted(v for t, v in view.items() if t not in (gone, first.away_team))[:3]
    assert x["home_elo"] == pytest.approx(sum(bottom3) / 3)
    assert x["home_elo"] < stale
    assert x["home_promoted"] == 1.0
    b.update(first)  # after its first match back, it is no longer "entering"
    nxt = df[(df["season"] == 2020) & (df["away_team"] == gone) & (df["date"] > first.date)].iloc[0]
    assert b.features_for("E0", nxt.home_team, gone, nxt.date, 2020)["away_season_games"] == 1.0


def test_rest_days_capped_and_computed():
    df = make_soccer_league("E0", n_teams=6, seasons=(2018,), seed=1)
    b = SoccerFeatureBuilder()
    feats = b.transform(df)
    assert feats["home_rest"].max() <= b.p.rest_cap_days
    assert (feats["home_rest"] >= 0).all()
    team = "E0_team_0"
    last = df[(df["home_team"] == team) | (df["away_team"] == team)]["date"].max()
    later = b.features_for("E0", team, "E0_team_1", last + pd.Timedelta(days=3), 2018)
    assert later["home_rest"] == 3.0
    much_later = b.features_for("E0", team, "E0_team_1", last + pd.Timedelta(days=60), 2018)
    assert much_later["home_rest"] == b.p.rest_cap_days
