"""Request/response contracts. Pydantic validates input (bad input -> 422, not a 500)
and FastAPI turns these into the OpenAPI docs at /docs."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Teams(BaseModel):
    home_team: str = Field(min_length=1, max_length=80, examples=["Arsenal"])
    away_team: str = Field(min_length=1, max_length=80, examples=["Chelsea"])
    date: dt.date | None = Field(default=None, description="Match date; defaults to today (affects rest days and season).")

    @field_validator("home_team", "away_team")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("team name is empty")
        return v


class SoccerPredictRequest(_Teams):
    league: str = Field(default="E0", examples=["E0", "EPL", "LaLiga"])


class NFLPredictRequest(_Teams):
    home_team: str = Field(min_length=1, max_length=80, examples=["Kansas City Chiefs"])
    away_team: str = Field(min_length=1, max_length=80, examples=["BUF"])
    neutral_site: bool = False
    div_game: bool = False
    playoff: bool = False


class LegacyPredictRequest(_Teams):
    """Shape the React pages already send: {home_team, away_team, league}."""

    league: str = Field(default="EPL", examples=["EPL", "LaLiga", "NFL"])


class OutcomeProbs(BaseModel):
    home_win: float
    draw: float = 0.0
    away_win: float


class Scoreline(BaseModel):
    home: int
    away: int
    prob: float


class SoccerPrediction(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    sport: Literal["soccer"]
    league: str
    league_name: str
    home_team: str
    away_team: str
    match_date: dt.date
    model_version: str
    state_as_of: dt.date
    probabilities: OutcomeProbs
    suggested: Literal["home", "draw", "away"]
    expected_goals: dict[str, float]
    most_likely_score: Scoreline
    top_scorelines: list[Scoreline]
    model_breakdown: dict[str, OutcomeProbs]
    features: dict[str, float]


class NFLPrediction(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    sport: Literal["nfl"]
    home_team: str
    away_team: str
    home_code: str
    away_code: str
    match_date: dt.date
    neutral_site: bool
    model_version: str
    state_as_of: dt.date
    probabilities: OutcomeProbs
    suggested: Literal["home", "away"]
    predicted_spread: float = Field(description="Expected home minus away points.")
    predicted_total: float
    expected_score: dict[str, float]
    intervals_80: dict[str, list[float]]
    model_breakdown: dict[str, OutcomeProbs]
    features: dict[str, float]


class LegacyPrediction(BaseModel):
    """Backwards-compatible summary for the React pages, plus the full detail."""

    model_config = ConfigDict(protected_namespaces=())
    sport: Literal["soccer", "nfl"]
    league: str
    model_version: str
    probs: OutcomeProbs
    suggested: str
    home_score: int
    away_score: int
    detail: SoccerPrediction | NFLPrediction


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    models: dict[str, str | None]
    state_as_of: dict[str, str | None]
    live_data: bool
    cache: dict[str, dict[str, int]]
