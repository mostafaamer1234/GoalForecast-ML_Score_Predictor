"""Predictors: wrap a registered artifact and answer single-match requests.

Each predictor
* resolves team names to the data's canonical names;
* builds features with the *same* builder object used in training
  (``features_for`` is pure, so concurrent requests are safe);
* can ``refresh`` its state by replaying results that arrived after training,
  without retraining the classifiers (Elo/form/strengths move every matchday,
  model weights do not need to);
* memoises predictions per (model version, state version, inputs).
"""

from __future__ import annotations

import copy
import threading
from collections import OrderedDict
from datetime import date as Date

import numpy as np
import pandas as pd

from goalforecast.config import SOCCER_LEAGUES
from goalforecast.data.nfl import TEAM_NAMES as NFL_TEAM_NAMES
from goalforecast.data.soccer import current_season
from goalforecast.models.dixon_coles import DixonColes
from goalforecast.models.outcome import ENSEMBLE_MEMBERS, average_probs
from goalforecast.teams import resolve_nfl, resolve_soccer


class _LRU:
    def __init__(self, maxsize: int = 4096) -> None:
        self.maxsize = maxsize
        self.data: OrderedDict = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            if key in self.data:
                self.data.move_to_end(key)
                self.hits += 1
                return self.data[key]
            self.misses += 1
            return None

    def put(self, key, value) -> None:
        with self.lock:
            self.data[key] = value
            self.data.move_to_end(key)
            while len(self.data) > self.maxsize:
                self.data.popitem(last=False)

    def clear(self) -> None:
        with self.lock:
            self.data.clear()


def nfl_season(d: Date) -> int:
    return d.year if d.month >= 3 else d.year - 1  # Jan/Feb playoffs belong to the previous season


def _probs3(p: np.ndarray) -> dict[str, float]:
    return {"home_win": float(p[0]), "draw": float(p[1]), "away_win": float(p[2])}


class SoccerPredictor:
    sport = "soccer"

    def __init__(self, artifact: dict, metadata: dict) -> None:
        self.builder = artifact["builder"]
        self.models = artifact["models"]
        self.dc: dict[str, DixonColes] = artifact["dixon_coles"]
        self.metadata = metadata
        self.version = metadata["version"]
        self.state_version = 0
        self.cache = _LRU()
        self._lock = threading.Lock()

    @property
    def state_as_of(self) -> str:
        return str(self.builder.last_date.date())

    def teams(self, league: str) -> list[str]:
        return self.builder.known_teams(league)

    def refresh(self, results: pd.DataFrame) -> int:
        """Replay finished matches newer than the current state. Returns how many were applied."""
        new = results[results["date"] > self.builder.last_date]
        if new.empty:
            return 0
        builder = copy.deepcopy(self.builder)
        builder.transform(new)
        dc = dict(self.dc)
        for league in new["league"].unique():
            dc[league] = DixonColes().fit(results[results["league"] == league])
        with self._lock:  # swap atomically; in-flight requests keep the old consistent state
            self.builder, self.dc = builder, dc
            self.state_version += 1
            self.cache.clear()
        return len(new)

    def predict(self, league: str, home: str, away: str, on: Date | None = None) -> dict:
        on = on or Date.today()
        builder, dcs, state_version = self.builder, self.dc, self.state_version  # one consistent snapshot
        known = builder.known_teams(league)
        home_c, away_c = resolve_soccer(home, known), resolve_soccer(away, known)
        if home_c == away_c:
            raise ValueError("home and away team are the same")
        key = (self.version, state_version, league, home_c, away_c, on)
        cached = self.cache.get(key)
        if cached is not None:
            return cached

        dc = dcs[league]
        x = builder.features_for(league, home_c, away_c, pd.Timestamp(on), current_season(on))
        X = pd.DataFrame([x])
        probs = {k: v[0] for k, v in self.models.predict_proba(X).items()}
        mat = dc.score_matrix(home_c, away_c)
        probs["dixon_coles"] = DixonColes.outcome_from_matrix(mat)
        served = average_probs([probs[m][None, :] for m in ENSEMBLE_MEMBERS] + [probs["dixon_coles"][None, :]])[0]
        lam, mu = dc.rates(home_c, away_c)
        top = dc.top_scorelines(home_c, away_c, n=5)
        out = {
            "sport": "soccer",
            "league": league,
            "league_name": SOCCER_LEAGUES[league].name,
            "home_team": home_c,
            "away_team": away_c,
            "match_date": on.isoformat(),
            "model_version": self.version,
            "state_as_of": self.state_as_of,
            "probabilities": _probs3(served),
            "suggested": ["home", "draw", "away"][int(np.argmax(served))],
            "expected_goals": {"home": lam, "away": mu},
            "most_likely_score": top[0],
            "top_scorelines": top,
            "model_breakdown": {k: _probs3(v) for k, v in probs.items()},
            "features": {k: float(v) for k, v in x.items()},
        }
        self.cache.put(key, out)
        return out


class NFLPredictor:
    sport = "nfl"

    def __init__(self, artifact: dict, metadata: dict) -> None:
        self.builder = artifact["builder"]
        self.models = artifact["models"]
        self.score_model = artifact["score_model"]
        self.metadata = metadata
        self.version = metadata["version"]
        self.state_version = 0
        self.cache = _LRU()
        self._lock = threading.Lock()

    @property
    def state_as_of(self) -> str:
        return str(self.builder.last_date.date())

    def teams(self) -> list[dict]:
        return [{"code": c, "name": NFL_TEAM_NAMES[c]} for c in self.builder.known_teams()]

    def refresh(self, played: pd.DataFrame) -> int:
        new = played[played["date"] > self.builder.last_date]
        if new.empty:
            return 0
        builder = copy.deepcopy(self.builder)
        builder.transform(new)
        with self._lock:
            self.builder = builder
            self.state_version += 1
            self.cache.clear()
        return len(new)

    def predict(
        self,
        home: str,
        away: str,
        on: Date | None = None,
        neutral: bool = False,
        div_game: bool = False,
        playoff: bool = False,
    ) -> dict:
        on = on or Date.today()
        home_c, away_c = resolve_nfl(home), resolve_nfl(away)
        if home_c == away_c:
            raise ValueError("home and away team are the same")
        builder, state_version = self.builder, self.state_version
        key = (self.version, state_version, home_c, away_c, on, neutral, div_game, playoff)
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        x = builder.features_for(home_c, away_c, pd.Timestamp(on), nfl_season(on), neutral, div_game, playoff)
        X = pd.DataFrame([x])
        probs = {k: float(v[0, 1]) for k, v in self.models.predict_proba(X).items()}
        probs["margin_normal"] = float(self.score_model.win_prob(X)[0])
        probs["elo"] = float(x["elo_prob_home"])
        served = float(np.mean([probs[m] for m in ENSEMBLE_MEMBERS] + [probs["margin_normal"]]))
        sim = self.score_model.simulate(X, n=20000, seed=0)
        out = {
            "sport": "nfl",
            "home_team": NFL_TEAM_NAMES[home_c],
            "away_team": NFL_TEAM_NAMES[away_c],
            "home_code": home_c,
            "away_code": away_c,
            "match_date": on.isoformat(),
            "neutral_site": neutral,
            "model_version": self.version,
            "state_as_of": self.state_as_of,
            "probabilities": {"home_win": served, "away_win": 1.0 - served},
            "suggested": "home" if served >= 0.5 else "away",
            "predicted_spread": sim["expected_margin"],
            "predicted_total": sim["expected_total"],
            "expected_score": {"home": sim["expected_home_points"], "away": sim["expected_away_points"]},
            "intervals_80": {"home": sim["home_points_80"], "away": sim["away_points_80"], "margin": sim["margin_80"]},
            "model_breakdown": {k: {"home_win": v, "away_win": 1.0 - v} for k, v in probs.items()},
            "features": {k: float(v) for k, v in x.items()},
        }
        self.cache.put(key, out)
        return out


PREDICTORS = {"soccer": SoccerPredictor, "nfl": NFLPredictor}
