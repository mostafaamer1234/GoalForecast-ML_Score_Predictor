"""Pre-kickoff soccer features from results only.

One stateful object, :class:`SoccerFeatureBuilder`, is used both to build the
training table (``transform``) and to answer live requests (``features_for``).
That is deliberate: the v2 site had three copies of the Elo/form logic, and a
copy that drifts is a silent train/serve skew bug.

No look-ahead, by construction:
* matches are processed one *calendar day* at a time;
* for each day, features for every match are computed first, and only then
  is the state updated with that day's results. So a match never sees its own
  result, nor the result of another match played the same day (kick-off times
  are not reliable in older files, and league-wide averages would otherwise
  leak across same-day games).

Features (all computed from information available before kick-off):
    Elo ratings and difference (incl. home advantage), goal-margin weighted
    last-5 form: points, goals for/against, shots on target for/against
    attack/defence strength: EWMA goals for/against relative to league average
    expected goals from those strengths (multiplicative, Maher-style)
    rest days since the team's previous league match (cups are not in the data)
    promoted flag, games played this season, league home-goal edge
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

FEATURES = [
    "elo_diff",
    "home_elo",
    "away_elo",
    "home_pts5",
    "away_pts5",
    "home_gf5",
    "home_ga5",
    "away_gf5",
    "away_ga5",
    "home_sot_for5",
    "home_sot_against5",
    "away_sot_for5",
    "away_sot_against5",
    "home_att",
    "home_def",
    "away_att",
    "away_def",
    "exp_goals_home",
    "exp_goals_away",
    "home_rest",
    "away_rest",
    "home_promoted",
    "away_promoted",
    "home_season_games",
    "away_season_games",
    "league_home_edge",
]


@dataclass
class SoccerFeatureParams:
    elo_k: float = 20.0
    elo_home_adv: float = 60.0
    elo_start: float = 1500.0
    elo_season_regression: float = 0.2  # pull 20% toward 1500 each summer
    form_window: int = 5
    strength_alpha: float = 0.08  # EWMA weight of the newest match for attack/defence
    league_alpha: float = 0.01
    rest_cap_days: int = 14
    default_sot: float = 4.5


@dataclass
class _Team:
    gf: deque
    ga: deque
    pts: deque
    sot_for: deque
    sot_against: deque
    ewm_gf: float
    ewm_ga: float
    last_date: pd.Timestamp | None = None
    season: int | None = None
    season_games: int = 0


@dataclass
class _League:
    ratings: dict[str, float] = field(default_factory=dict)
    season: int | None = None
    avg_goals: float = 1.35  # goals per team per match
    home_edge: float = 0.35  # home goals minus away goals per match
    teams_by_season: dict[int, set] = field(default_factory=lambda: defaultdict(set))


def _goal_margin_multiplier(gd: int) -> float:
    gd = abs(gd)
    if gd <= 1:
        return 1.0
    if gd == 2:
        return 1.5
    return (11.0 + gd) / 8.0


class SoccerFeatureBuilder:
    feature_names = FEATURES

    def __init__(self, params: SoccerFeatureParams | None = None) -> None:
        self.p = params or SoccerFeatureParams()
        self.leagues: dict[str, _League] = defaultdict(_League)
        self.teams: dict[tuple[str, str], _Team] = {}
        self.last_date: pd.Timestamp | None = None
        self.n_updates = 0

    # ----------------------------------------------------------------- state
    def _entry_rating(self, ratings: dict[str, float], exclude: tuple[str, ...]) -> float:
        """Rating for a team entering the league: the level of the bottom three (relegation level)."""
        pool = [v for t, v in ratings.items() if t not in exclude]
        if len(pool) < 10:
            return self.p.elo_start
        return float(np.mean(sorted(pool)[:3]))

    def _ratings_view(self, league: str, season: int) -> dict[str, float]:
        """Ratings as they will be at kick-off, applying a pending summer regression.

        Regression is toward the fixed ``elo_start`` anchor, not the current mean:
        promoted sides enter at relegation level, so a mean-anchored scale drifted
        down ~7 points a season, a covariate shift for the absolute Elo features.
        """
        lg = self.leagues[league]
        if lg.season is not None and season > lg.season and lg.ratings:
            anchor, r = self.p.elo_start, self.p.elo_season_regression
            return {t: v + r * (anchor - v) for t, v in lg.ratings.items()}
        return lg.ratings

    def _enters_league(self, league: str, team: str, season: int) -> bool:
        """True for a team with no history, or one coming back up that has not played yet this season.

        A club relegated years ago (e.g. Hull, last in the EPL in 2016/17) must not
        keep its old rating, which would have drifted toward the league mean.
        """
        t = self._team(league, team)
        if t is None:
            return True
        return bool(self._is_promoted(league, team, season)) and t.season != season

    def _team(self, league: str, team: str) -> _Team | None:
        return self.teams.get((league, team))

    def _is_promoted(self, league: str, team: str, season: int) -> float:
        prev = self.leagues[league].teams_by_season.get(season - 1)
        return float(bool(prev) and team not in prev)

    def known_teams(self, league: str) -> list[str]:
        lg = self.leagues.get(league)
        if not lg or not lg.teams_by_season:
            return []
        latest = max(lg.teams_by_season)
        return sorted(lg.teams_by_season[latest])

    # -------------------------------------------------------------- features
    def features_for(self, league: str, home: str, away: str, date: pd.Timestamp, season: int) -> dict[str, float]:
        """Features for a match about to be played. Pure: does not change state."""
        date = pd.Timestamp(date)
        p = self.p
        lg = self.leagues[league]
        out: dict[str, float] = {}
        view = self._ratings_view(league, season)
        entry = self._entry_rating(view, (home, away))
        h_elo = entry if self._enters_league(league, home, season) else view[home]
        a_elo = entry if self._enters_league(league, away, season) else view[away]
        out["home_elo"], out["away_elo"] = h_elo, a_elo
        out["elo_diff"] = h_elo + p.elo_home_adv - a_elo
        home_avg = lg.avg_goals + lg.home_edge / 2
        away_avg = lg.avg_goals - lg.home_edge / 2
        for side, team in (("home", home), ("away", away)):
            t = self._team(league, team)
            promoted = self._is_promoted(league, team, season)
            if self._enters_league(league, team, season):
                # New or returning team: promoted sides score less and concede more than average.
                prior_gf = lg.avg_goals * (0.85 if lg.teams_by_season else 1.0)
                prior_ga = lg.avg_goals * (1.15 if lg.teams_by_season else 1.0)
                gf5, ga5, pts5 = prior_gf, prior_ga, 1.1 if lg.teams_by_season else 1.35
                sf5, sa5 = p.default_sot, p.default_sot
                ewm_gf, ewm_ga, rest, games = prior_gf, prior_ga, p.rest_cap_days, 0
            else:
                gf5 = float(np.mean(t.gf)) if t.gf else lg.avg_goals
                ga5 = float(np.mean(t.ga)) if t.ga else lg.avg_goals
                pts5 = float(np.mean(t.pts)) if t.pts else 1.35
                sf5 = float(np.mean(t.sot_for)) if t.sot_for else p.default_sot
                sa5 = float(np.mean(t.sot_against)) if t.sot_against else p.default_sot
                ewm_gf, ewm_ga = t.ewm_gf, t.ewm_ga
                rest = p.rest_cap_days if t.last_date is None else min((date - t.last_date).days, p.rest_cap_days)
                games = t.season_games if t.season == season else 0
            out[f"{side}_pts5"], out[f"{side}_gf5"], out[f"{side}_ga5"] = pts5, gf5, ga5
            out[f"{side}_sot_for5"], out[f"{side}_sot_against5"] = sf5, sa5
            out[f"{side}_att"] = ewm_gf / lg.avg_goals
            out[f"{side}_def"] = ewm_ga / lg.avg_goals
            out[f"{side}_rest"] = float(rest)
            out[f"{side}_promoted"] = promoted
            out[f"{side}_season_games"] = float(games)
        out["exp_goals_home"] = home_avg * out["home_att"] * out["away_def"]
        out["exp_goals_away"] = away_avg * out["away_att"] * out["home_def"]
        out["league_home_edge"] = lg.home_edge
        return out

    # ---------------------------------------------------------------- update
    def update(self, m) -> None:
        """Apply one finished match (any object with the canonical attributes)."""
        p = self.p
        league, season, date = m.league, int(m.season), pd.Timestamp(m.date)
        lg = self.leagues[league]
        if lg.season is not None and season > lg.season:
            lg.ratings = dict(self._ratings_view(league, season))  # make the summer regression real
        lg.season = season if lg.season is None else max(lg.season, season)

        hg, ag = int(m.home_goals), int(m.away_goals)
        entry = self._entry_rating(lg.ratings, (m.home_team, m.away_team))  # same value features_for used
        for team in (m.home_team, m.away_team):
            if self._enters_league(league, team, season):
                lg.ratings[team] = entry
                prior = 0.85 if lg.teams_by_season else 1.0
                w = p.form_window
                self.teams[(league, team)] = _Team(
                    deque(maxlen=w), deque(maxlen=w), deque(maxlen=w), deque(maxlen=w), deque(maxlen=w),
                    ewm_gf=lg.avg_goals * prior, ewm_ga=lg.avg_goals * (2 - prior),
                )
        # Elo with goal-margin multiplier (World Football Elo style)
        h, a = m.home_team, m.away_team
        expected = 1.0 / (1.0 + 10 ** ((lg.ratings[a] - lg.ratings[h] - p.elo_home_adv) / 400))
        actual = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
        delta = p.elo_k * _goal_margin_multiplier(hg - ag) * (actual - expected)
        lg.ratings[h] += delta
        lg.ratings[a] -= delta

        hs = getattr(m, "home_sot", np.nan)
        as_ = getattr(m, "away_sot", np.nan)
        for team, gf, ga, sf, sa, pts in (
            (h, hg, ag, hs, as_, 3 if hg > ag else 1 if hg == ag else 0),
            (a, ag, hg, as_, hs, 3 if ag > hg else 1 if hg == ag else 0),
        ):
            t = self.teams[(league, team)]
            t.gf.append(gf)
            t.ga.append(ga)
            t.pts.append(pts)
            if sf == sf and sa == sa:  # not NaN
                t.sot_for.append(float(sf))
                t.sot_against.append(float(sa))
            t.ewm_gf += p.strength_alpha * (gf - t.ewm_gf)
            t.ewm_ga += p.strength_alpha * (ga - t.ewm_ga)
            t.season_games = t.season_games + 1 if t.season == season else 1
            t.season = season
            t.last_date = date
            lg.teams_by_season[season].add(team)
        lg.avg_goals += p.league_alpha * ((hg + ag) / 2 - lg.avg_goals)
        lg.home_edge += p.league_alpha * ((hg - ag) - lg.home_edge)
        self.last_date = date if self.last_date is None else max(self.last_date, date)
        self.n_updates += 1

    # ------------------------------------------------------------- transform
    def transform(self, matches: pd.DataFrame) -> pd.DataFrame:
        """Feature table aligned with ``matches`` (must be finished matches)."""
        matches = matches.sort_values(["date", "league", "home_team"], kind="stable")
        rows: dict[object, dict[str, float]] = {}
        for _, day in matches.groupby("date", sort=True):
            for m in day.itertuples():
                rows[m.Index] = self.features_for(m.league, m.home_team, m.away_team, m.date, m.season)
            for m in day.itertuples():
                self.update(m)
        return pd.DataFrame.from_dict(rows, orient="index")[FEATURES]


def build_soccer_features(matches: pd.DataFrame, params: SoccerFeatureParams | None = None) -> pd.DataFrame:
    """Return ``matches`` joined with pre-match features (original order kept)."""
    feats = SoccerFeatureBuilder(params).transform(matches)
    return matches.join(feats)
