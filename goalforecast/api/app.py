"""FastAPI service.

    uvicorn goalforecast.api.app:create_app --factory --port 8000

Startup loads the promoted model for each sport from the registry (it never
trains). If live data is enabled it replays results that arrived after
training, so Elo and form are current without retraining, and re-checks at
most every ``refresh_minutes``. Data endpoints are cached in memory with a
TTL; predictions are memoised per model and state version.

Routing fix vs v1: NFL requests go to the NFL model. v1 sent NFL team names to
the soccer model, which silently gave every NFL team the default rating.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from goalforecast import __version__, config
from goalforecast.api import views
from goalforecast.api.schemas import (
    Health,
    LegacyPrediction,
    LegacyPredictRequest,
    NFLPrediction,
    NFLPredictRequest,
    SoccerPrediction,
    SoccerPredictRequest,
)
from goalforecast.registry import ModelNotFound, ModelRegistry
from goalforecast.serving import PREDICTORS, NFLPredictor, SoccerPredictor
from goalforecast.teams import UnknownTeam, resolve_league

log = logging.getLogger(__name__)


class LiveDataProvider:
    """Reads the same cached public CSVs the training pipeline uses."""

    def soccer_results(self) -> pd.DataFrame:
        from goalforecast.data.soccer import current_season, load_soccer

        cur = current_season()
        return load_soccer(seasons=[cur - 1, cur])

    def soccer_fixtures(self) -> pd.DataFrame:
        from goalforecast.data.soccer import load_soccer_fixtures

        return load_soccer_fixtures()

    def nfl_schedule(self) -> pd.DataFrame:
        from goalforecast.data.nfl import load_nfl_schedule

        return load_nfl_schedule()


class TTLCache:
    def __init__(self) -> None:
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get_or_set(self, key: str, ttl_seconds: float, fn: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._data.get(key)
            if hit and hit[0] > now:
                self.hits += 1
                return hit[1]
            self.misses += 1
        value = fn()
        with self._lock:
            self._data[key] = (now + ttl_seconds, value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


@dataclass
class ServiceState:
    registry: ModelRegistry
    provider: Any
    live_data: bool
    refresh_minutes: float = 30.0
    data_ttl_seconds: float = 900.0
    predictors: dict[str, SoccerPredictor | NFLPredictor] = field(default_factory=dict)
    load_errors: dict[str, str] = field(default_factory=dict)
    last_refresh: dict[str, float] = field(default_factory=dict)
    cache: TTLCache = field(default_factory=TTLCache)
    refresh_lock: threading.Lock = field(default_factory=threading.Lock)

    def load_models(self) -> None:
        for sport, cls in PREDICTORS.items():
            try:
                artifact, meta = self.registry.load(sport)
                self.predictors[sport] = cls(artifact, meta)
                self.load_errors.pop(sport, None)
                log.info("loaded %s", meta["version"])
            except (ModelNotFound, RuntimeError, FileNotFoundError) as err:
                self.load_errors[sport] = str(err)
                log.warning("no %s model: %s", sport, err)

    def maybe_refresh(self, sport: str, force: bool = False) -> None:
        """Replay new results onto the predictor state, at most every refresh_minutes."""
        pred = self.predictors.get(sport)
        if not (self.live_data and pred):
            return
        due = time.monotonic() - self.last_refresh.get(sport, -1e9) > self.refresh_minutes * 60
        if not (force or due) or not self.refresh_lock.acquire(blocking=False):
            return
        try:
            if sport == "soccer":
                n = pred.refresh(self.soccer_results())
            else:
                n = pred.refresh(self.nfl_schedule().dropna(subset=["home_score"]))
            if n:
                log.info("%s state refreshed with %d new results", sport, n)
        except Exception as err:  # live data is best-effort; the trained state still serves
            log.warning("live refresh for %s failed: %s", sport, err)
        finally:
            self.last_refresh[sport] = time.monotonic()
            self.refresh_lock.release()

    # cached data accessors
    def soccer_results(self) -> pd.DataFrame:
        return self.cache.get_or_set("soccer_results", self.data_ttl_seconds, self.provider.soccer_results)

    def soccer_fixtures(self) -> pd.DataFrame:
        return self.cache.get_or_set("soccer_fixtures", self.data_ttl_seconds, self.provider.soccer_fixtures)

    def nfl_schedule(self) -> pd.DataFrame:
        return self.cache.get_or_set("nfl_schedule", self.data_ttl_seconds, self.provider.nfl_schedule)


def _cors_origins() -> list[str]:
    raw = os.environ.get("GOALFORECAST_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [o.strip() for o in raw.split(",") if o.strip()]


def create_app(
    registry: ModelRegistry | None = None,
    provider: Any | None = None,
    live_data: bool | None = None,
) -> FastAPI:
    if live_data is None:
        live_data = os.environ.get("GOALFORECAST_LIVE_DATA", "1") == "1" and not config.OFFLINE
    state = ServiceState(registry=registry or ModelRegistry(), provider=provider or LiveDataProvider(), live_data=live_data)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state.load_models()
        for sport in list(state.predictors):
            state.maybe_refresh(sport, force=True)
        yield

    app = FastAPI(
        title="GoalForecast API",
        version=__version__,
        description="Soccer (Premier League, La Liga) and NFL outcome probabilities and score forecasts.",
        lifespan=lifespan,
    )
    app.state.service = state
    # No cookies or auth, so credentials stay off; origins are an explicit list.
    app.add_middleware(CORSMiddleware, allow_origins=_cors_origins(), allow_methods=["GET", "POST"], allow_headers=["*"])

    def predictor(sport: str):
        pred = state.predictors.get(sport)
        if pred is None:
            raise HTTPException(503, detail={"error": "model_unavailable", "sport": sport,
                                             "reason": state.load_errors.get(sport, "not loaded")})
        state.maybe_refresh(sport)
        return state.predictors[sport]

    def league_or_422(name: str) -> str:
        try:
            return resolve_league(name)
        except KeyError:
            raise HTTPException(422, detail={"error": "unknown_league", "league": name, "supported": list(config.SOCCER_LEAGUES)}) from None

    def run(fn: Callable[[], dict]) -> dict:
        try:
            return fn()
        except UnknownTeam as err:
            raise HTTPException(404, detail={"error": "unknown_team", "team": err.name, "suggestions": err.suggestions}) from None
        except ValueError as err:
            raise HTTPException(422, detail={"error": "invalid_request", "message": str(err)}) from None

    # ------------------------------------------------------------------ meta
    @app.get("/health", response_model=Health)
    def health() -> dict:
        preds = state.predictors
        return {
            "status": "ok" if len(preds) == len(PREDICTORS) else "degraded",
            "version": __version__,
            "models": {s: (preds[s].version if s in preds else None) for s in PREDICTORS},
            "state_as_of": {s: (preds[s].state_as_of if s in preds else None) for s in PREDICTORS},
            "live_data": state.live_data,
            "cache": {
                "data": {"hits": state.cache.hits, "misses": state.cache.misses},
                **{f"predictions_{s}": {"hits": p.cache.hits, "misses": p.cache.misses} for s, p in preds.items()},
            },
        }

    @app.get("/models")
    def models() -> dict:
        return {
            "loaded": {s: p.version for s, p in state.predictors.items()},
            "registry": state.registry.list(),
        }

    @app.post("/models/reload")
    def reload_models() -> dict:
        state.load_models()
        return {"loaded": {s: p.version for s, p in state.predictors.items()}, "errors": state.load_errors}

    @app.get("/teams/{sport}")
    def teams(sport: str, league: str = "E0") -> dict:
        if sport == "soccer":
            code = league_or_422(league)
            return {"sport": sport, "league": code, "teams": predictor("soccer").teams(code)}
        if sport == "nfl":
            return {"sport": sport, "teams": predictor("nfl").teams()}
        raise HTTPException(404, detail={"error": "unknown_sport", "sport": sport})

    # ----------------------------------------------------------- predictions
    @app.post("/predict/soccer", response_model=SoccerPrediction)
    def predict_soccer(req: SoccerPredictRequest) -> dict:
        league = league_or_422(req.league)
        pred = predictor("soccer")
        return run(lambda: pred.predict(league, req.home_team, req.away_team, req.date))

    @app.post("/predict/nfl", response_model=NFLPrediction)
    def predict_nfl(req: NFLPredictRequest) -> dict:
        pred = predictor("nfl")
        return run(lambda: pred.predict(req.home_team, req.away_team, req.date, req.neutral_site, req.div_game, req.playoff))

    @app.post("/predict", response_model=LegacyPrediction)
    def predict_legacy(req: LegacyPredictRequest) -> dict:
        """Sport routing by ``league``: "NFL" goes to the NFL model, soccer leagues to the soccer model."""
        if req.league.strip().lower() in {"nfl", "american football"}:
            detail = predict_nfl(NFLPredictRequest(home_team=req.home_team, away_team=req.away_team, date=req.date))
            score = (round(detail["expected_score"]["home"]), round(detail["expected_score"]["away"]))
            league = "NFL"
        else:
            league = league_or_422(req.league)
            detail = predict_soccer(SoccerPredictRequest(home_team=req.home_team, away_team=req.away_team, league=league, date=req.date))
            score = (detail["most_likely_score"]["home"], detail["most_likely_score"]["away"])
        return {
            "sport": detail["sport"],
            "league": league,
            "model_version": detail["model_version"],
            "probs": detail["probabilities"],
            "suggested": detail["suggested"],
            "home_score": score[0],
            "away_score": score[1],
            "detail": detail,
        }

    # ------------------------------------------------------------ data views
    def soccer_fixtures_payload(code: str, include_recent: bool) -> dict:
        def build() -> dict:
            upcoming = views.soccer_upcoming(state.soccer_fixtures(), code)
            recent = views.soccer_recent(state.soccer_results(), code) if include_recent else []
            return {"league": code, "source": "football-data.co.uk", "response": upcoming + recent}

        return _data_or_503(state, f"fixtures:{code}:{include_recent}", build)

    @app.get("/soccer/{league}/fixtures")
    def soccer_fixtures(league: str) -> dict:
        return soccer_fixtures_payload(league_or_422(league), include_recent=True)

    @app.get("/soccer/{league}/table")
    def soccer_table(league: str) -> dict:
        code = league_or_422(league)
        return _data_or_503(state, f"table:{code}", lambda: {"league": code, "table": views.soccer_table(state.soccer_results(), code)})

    @app.get("/soccer/{league}/recent")
    def soccer_recent(league: str, n: int = Query(10, ge=1, le=50)) -> dict:
        code = league_or_422(league)
        return _data_or_503(state, f"recent:{code}:{n}", lambda: {"league": code, "response": views.soccer_recent(state.soccer_results(), code, n)})

    # Paths the existing React pages call (kept for compatibility).
    @app.get("/fixtures")
    def fixtures_epl() -> dict:
        return soccer_fixtures_payload("E0", include_recent=True)

    @app.get("/table")
    def table_epl() -> dict:
        return soccer_table("E0")

    @app.get("/laliga_fixtures")
    def fixtures_laliga() -> dict:
        return soccer_fixtures_payload("SP1", include_recent=False)

    @app.get("/laliga_table")
    def table_laliga() -> dict:
        return soccer_table("SP1")

    @app.get("/laliga_recent")
    def recent_laliga() -> dict:
        return soccer_recent("SP1", n=10)

    @app.get("/top_scorers")
    @app.get("/laliga_top_scorers")
    def top_scorers() -> dict:
        return {"scorers": [], "note": "Player statistics are not part of the free data sources this service uses."}

    @app.get("/nfl/fixtures")
    def nfl_fixtures(limit: int = Query(16, ge=1, le=64)) -> dict:
        return _data_or_503(state, f"nfl_fixtures:{limit}", lambda: {"source": "nflverse", "response": views.nfl_upcoming(state.nfl_schedule(), limit=limit)})

    @app.get("/nfl/standings")
    def nfl_standings() -> dict:
        def build() -> dict:
            played = state.nfl_schedule().dropna(subset=["home_score"])
            return {"season": int(played["season"].max()), "standings": views.nfl_standings(played)}

        return _data_or_503(state, "nfl_standings", build)

    @app.get("/nfl/recent")
    def nfl_recent(n: int = Query(10, ge=1, le=50)) -> dict:
        return _data_or_503(state, f"nfl_recent:{n}", lambda: {"response": views.nfl_recent(state.nfl_schedule().dropna(subset=["home_score"]), n)})

    return app


def _data_or_503(state: ServiceState, key: str, build: Callable[[], dict]) -> dict:
    try:
        return state.cache.get_or_set(f"view:{key}:{date.today()}", state.data_ttl_seconds, build)
    except Exception as err:  # upstream CSV down and nothing cached
        log.warning("data view %s failed: %s", key, err)
        raise HTTPException(503, detail={"error": "data_unavailable", "message": str(err)}) from err
