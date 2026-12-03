"""Fit the production models on all completed matches and register them.

Training is offline and explicit (``python -m goalforecast train``). The API
only ever loads an artifact; it never trains at import time (v1 did).
"""

from __future__ import annotations

import json
import logging

import pandas as pd

from goalforecast import config
from goalforecast.data.nfl import load_nfl
from goalforecast.data.soccer import load_soccer
from goalforecast.evaluation.backtest import SERVED
from goalforecast.features.nfl import FEATURES as NFL_FEATURES
from goalforecast.features.nfl import NFLFeatureBuilder
from goalforecast.features.soccer import FEATURES as SOCCER_FEATURES
from goalforecast.features.soccer import SoccerFeatureBuilder
from goalforecast.models.dixon_coles import DixonColes
from goalforecast.models.nfl_score import NFLScoreModel
from goalforecast.models.outcome import OutcomeModelSet
from goalforecast.registry import ModelRegistry

log = logging.getLogger(__name__)


def _backtest_headline(sport: str) -> dict | None:
    path = config.REPORT_DIR / f"{sport}_backtest.json"
    if not path.exists():
        return None
    rep = json.loads(path.read_text())
    keep = [SERVED, "logistic", "market_close"]
    return {
        "seasons": rep["seasons"],
        "n": rep.get("n_matches_common", rep.get("n_games_common")),
        "metrics": {k: v for k, v in rep["overall"].items() if k in keep},
    }


def _data_summary(df: pd.DataFrame) -> dict:
    return {
        "rows": int(len(df)),
        "first_date": str(df["date"].min().date()),
        "last_date": str(df["date"].max().date()),
        "seasons": sorted(int(s) for s in df["season"].unique()),
    }


def build_soccer_artifact(matches: pd.DataFrame, calibration: str = "sigmoid") -> tuple[dict, dict]:
    builder = SoccerFeatureBuilder()
    feats = builder.transform(matches)
    df = matches.join(feats)
    df["y"] = df["result"].map({"H": 0, "D": 1, "A": 2}).astype(int)
    train = df[df["season"] > df["season"].min()]  # first season is Elo burn-in
    models = OutcomeModelSet(n_classes=3, calibration=calibration, include_raw=False).fit(
        train[SOCCER_FEATURES], train["y"].to_numpy(), train["season"].to_numpy()
    )
    dc = {lg: DixonColes().fit(g) for lg, g in matches.groupby("league")}
    artifact = {
        "sport": "soccer",
        "builder": builder,
        "models": models,
        "dixon_coles": dc,
        "feature_names": SOCCER_FEATURES,
        "served_model": SERVED,
    }
    meta = {
        "training_data": _data_summary(train),
        "state_as_of": str(builder.last_date.date()),
        "leagues": sorted(matches["league"].unique().tolist()),
        "feature_names": SOCCER_FEATURES,
        "calibration": calibration,
        "served_model": SERVED,
        "backtest": _backtest_headline("soccer"),
    }
    return artifact, meta


def build_nfl_artifact(games: pd.DataFrame, calibration: str = "sigmoid") -> tuple[dict, dict]:
    builder = NFLFeatureBuilder()
    feats = builder.transform(games)
    df = games.join(feats)
    df["margin"] = df["home_score"] - df["away_score"]
    df["total"] = df["home_score"] + df["away_score"]
    df["y"] = (df["margin"] > 0).astype(int)
    train = df[df["season"] >= df["season"].min() + config.NFL_BURN_IN_SEASONS]
    cls = train[train["margin"] != 0]
    models = OutcomeModelSet(n_classes=2, calibration=calibration, include_raw=False).fit(
        cls[NFL_FEATURES], cls["y"].to_numpy(), cls["season"].to_numpy()
    )
    score_model = NFLScoreModel().fit(train[NFL_FEATURES], train["margin"].to_numpy(), train["total"].to_numpy())
    artifact = {
        "sport": "nfl",
        "builder": builder,
        "models": models,
        "score_model": score_model,
        "feature_names": NFL_FEATURES,
        "served_model": SERVED,
    }
    meta = {
        "training_data": _data_summary(train),
        "state_as_of": str(builder.last_date.date()),
        "feature_names": NFL_FEATURES,
        "calibration": calibration,
        "served_model": SERVED,
        "score_model": {"sd_margin": score_model.sd_margin, "sd_total": score_model.sd_total, "corr": score_model.corr},
        "backtest": _backtest_headline("nfl"),
    }
    return artifact, meta


def train_and_register(sport: str, registry: ModelRegistry | None = None, download: bool = True) -> str:
    registry = registry or ModelRegistry()
    if sport == "soccer":
        artifact, meta = build_soccer_artifact(load_soccer(download=download))
    elif sport == "nfl":
        artifact, meta = build_nfl_artifact(load_nfl(download=download))
    else:
        raise ValueError(f"unknown sport {sport!r}")
    return registry.save(sport, artifact, meta)
