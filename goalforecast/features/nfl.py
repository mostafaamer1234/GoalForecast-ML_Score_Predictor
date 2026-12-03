"""Pre-kickoff NFL features from scores and the public schedule.

Same contract as the soccer builder: one stateful object builds the training
table and serves live requests; games are processed one calendar day at a
time, features first, state update second.

Elo follows the well-documented FiveThirtyEight NFL recipe (K=20, ~48 Elo
points home advantage, margin-of-victory multiplier with autocorrelation
correction, one-third regression to the mean each offseason). Rest days come
from the schedule itself (published months ahead), so they are known before
kick-off.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

FEATURES = [
    "elo_diff",
    "home_elo",
    "away_elo",
    "elo_prob_home",
    "home_pf",
    "home_pa",
    "away_pf",
    "away_pa",
    "home_pd_l4",
    "away_pd_l4",
    "home_rest",
    "away_rest",
    "rest_diff",
    "home_win_pct",
    "away_win_pct",
    "is_neutral",
    "is_div_game",
    "is_playoff",
    "league_total",
]


@dataclass
class NFLFeatureParams:
    elo_k: float = 20.0
    elo_home_adv: float = 48.0
    elo_mean: float = 1505.0
    elo_season_regression: float = 1 / 3
    points_alpha: float = 0.25  # EWMA weight of the newest game for points for/against
    league_alpha: float = 0.02
    rest_cap_days: int = 21


@dataclass
class _Team:
    rating: float
    pf: float = 21.5
    pa: float = 21.5
    last_pd: deque = field(default_factory=lambda: deque(maxlen=4))
    last_date: pd.Timestamp | None = None
    season: int | None = None
    games: int = 0
    wins: float = 0.0


def mov_multiplier(margin: int, winner_elo_diff: float) -> float:
    if margin == 0:
        return 1.0
    return math.log(abs(margin) + 1) * 2.2 / (winner_elo_diff * 0.001 + 2.2)


class NFLFeatureBuilder:
    feature_names = FEATURES

    def __init__(self, params: NFLFeatureParams | None = None) -> None:
        self.p = params or NFLFeatureParams()
        self.teams: dict[str, _Team] = {}
        self.season: int | None = None
        self.league_total = 42.0
        self.last_date: pd.Timestamp | None = None
        self.n_updates = 0

    def _rating(self, team: str, season: int) -> float:
        t = self.teams.get(team)
        if t is None:
            return self.p.elo_mean
        if self.season is not None and season > self.season:
            return t.rating + self.p.elo_season_regression * (self.p.elo_mean - t.rating)
        return t.rating

    def known_teams(self) -> list[str]:
        return sorted(self.teams)

    def features_for(
        self,
        home: str,
        away: str,
        date: pd.Timestamp,
        season: int,
        neutral: bool = False,
        div_game: bool = False,
        playoff: bool = False,
    ) -> dict[str, float]:
        """Features for a game about to be played. Pure: does not change state."""
        date = pd.Timestamp(date)
        p = self.p
        h_elo, a_elo = self._rating(home, season), self._rating(away, season)
        diff = h_elo - a_elo + (0.0 if neutral else p.elo_home_adv)
        out = {
            "home_elo": h_elo,
            "away_elo": a_elo,
            "elo_diff": diff,
            "elo_prob_home": 1.0 / (1.0 + 10 ** (-diff / 400)),
        }
        for side, team in (("home", home), ("away", away)):
            t = self.teams.get(team)
            new_season = t is None or t.season != season
            half = self.league_total / 2
            out[f"{side}_pf"] = half if t is None else t.pf
            out[f"{side}_pa"] = half if t is None else t.pa
            out[f"{side}_pd_l4"] = float(np.mean(t.last_pd)) if t is not None and t.last_pd else 0.0
            if t is None or t.last_date is None:
                out[f"{side}_rest"] = float(p.rest_cap_days)
            else:
                out[f"{side}_rest"] = float(min((date - t.last_date).days, p.rest_cap_days))
            games, wins = (0, 0.0) if new_season else (t.games, t.wins)
            out[f"{side}_win_pct"] = (wins + 1.0) / (games + 2.0)  # Laplace prior at 0.5
        out["rest_diff"] = out["home_rest"] - out["away_rest"]
        out["is_neutral"] = float(neutral)
        out["is_div_game"] = float(div_game)
        out["is_playoff"] = float(playoff)
        out["league_total"] = self.league_total
        return out

    def update(self, g) -> None:
        p = self.p
        season, date = int(g.season), pd.Timestamp(g.date)
        if self.season is not None and season > self.season:
            for t in self.teams.values():
                t.rating += p.elo_season_regression * (p.elo_mean - t.rating)
        self.season = season if self.season is None else max(self.season, season)
        for team in (g.home_team, g.away_team):
            if team not in self.teams:
                self.teams[team] = _Team(rating=p.elo_mean, pf=self.league_total / 2, pa=self.league_total / 2)
        h, a = self.teams[g.home_team], self.teams[g.away_team]
        hs, as_ = int(g.home_score), int(g.away_score)
        diff = h.rating - a.rating + (0.0 if bool(g.neutral) else p.elo_home_adv)
        expected = 1.0 / (1.0 + 10 ** (-diff / 400))
        actual = 1.0 if hs > as_ else 0.5 if hs == as_ else 0.0
        winner_diff = diff if hs > as_ else -diff
        shift = p.elo_k * mov_multiplier(hs - as_, winner_diff) * (actual - expected)
        h.rating += shift
        a.rating -= shift
        for t, pf, pa, res in ((h, hs, as_, actual), (a, as_, hs, 1.0 - actual)):
            if t.season != season:
                t.games, t.wins = 0, 0.0
            t.pf += p.points_alpha * (pf - t.pf)
            t.pa += p.points_alpha * (pa - t.pa)
            t.last_pd.append(pf - pa)
            t.games += 1
            t.wins += res
            t.season = season
            t.last_date = date
        self.league_total += p.league_alpha * ((hs + as_) - self.league_total)
        self.last_date = date if self.last_date is None else max(self.last_date, date)
        self.n_updates += 1

    def transform(self, games: pd.DataFrame) -> pd.DataFrame:
        games = games.sort_values(["date"], kind="stable")
        rows: dict[object, dict[str, float]] = {}
        for _, day in games.groupby("date", sort=True):
            for g in day.itertuples():
                rows[g.Index] = self.features_for(
                    g.home_team, g.away_team, g.date, g.season, bool(g.neutral), bool(g.div_game), bool(g.playoff)
                )
            for g in day.itertuples():
                self.update(g)
        return pd.DataFrame.from_dict(rows, orient="index")[FEATURES]


def build_nfl_features(games: pd.DataFrame, params: NFLFeatureParams | None = None) -> pd.DataFrame:
    feats = NFLFeatureBuilder(params).transform(games)
    return games.join(feats)
