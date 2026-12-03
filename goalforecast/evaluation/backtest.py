"""Walk-forward (season-by-season) backtests for both sports.

For every test season S:
  * every model is trained only on seasons < S (after a burn-in season or
    three, so that Elo has converged);
  * features for each match come from the time-ordered builders, so in-season
    information arrives one matchday at a time, exactly as it would live;
  * the Dixon-Coles model is refitted weekly on matches strictly before the
    refit date;
  * the market (bookmaker) probabilities are scored on the same matches.

Models are compared on the *common subset* of matches where every model and
both market prices have a probability, so no model is flattered by skipping
hard matches.

Which ensemble is "the product" was fixed before running the backtest:
``ensemble_full`` (LR + calibrated RF + calibrated XGBoost + the sport's
structural model: Dixon-Coles for soccer, margin regression for the NFL).
"""

from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from goalforecast import config
from goalforecast.data.nfl import load_nfl
from goalforecast.data.soccer import load_soccer
from goalforecast.evaluation import metrics as M
from goalforecast.evaluation.market import implied_from_decimal, implied_from_moneylines
from goalforecast.features.nfl import FEATURES as NFL_FEATURES
from goalforecast.features.nfl import build_nfl_features
from goalforecast.features.soccer import FEATURES as SOCCER_FEATURES
from goalforecast.features.soccer import build_soccer_features
from goalforecast.models.dixon_coles import walk_forward_dixon_coles
from goalforecast.models.nfl_score import NFLScoreModel
from goalforecast.models.outcome import ENSEMBLE_MEMBERS, OutcomeModelSet, average_probs

log = logging.getLogger(__name__)

SOCCER_CLASSES = ["H", "D", "A"]
SOCCER_MODELS = [
    "base_rates",
    "logistic",
    "random_forest",
    "random_forest_calibrated",
    "xgboost",
    "xgboost_calibrated",
    "dixon_coles",
    "ensemble",
    "ensemble_full",
    "market_open",
    "market_close",
]
NFL_MODELS = [
    "base_rates",
    "elo",
    "logistic",
    "random_forest",
    "random_forest_calibrated",
    "xgboost",
    "xgboost_calibrated",
    "margin_normal",
    "ensemble",
    "ensemble_full",
    "market_close",
]
SERVED = "ensemble_full"


def season_split(df: pd.DataFrame, test_season: int, first_train_season: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Train on seasons in [first_train_season, test_season), test on test_season."""
    train = df[(df["season"] < test_season) & (df["season"] >= first_train_season)]
    test = df[df["season"] == test_season]
    return train, test.copy()


# ======================================================================= soccer
def soccer_training_table(matches: pd.DataFrame) -> pd.DataFrame:
    df = build_soccer_features(matches)
    df["y"] = df["result"].map({c: i for i, c in enumerate(SOCCER_CLASSES)}).astype(int)
    return df


def soccer_walk_forward(
    matches: pd.DataFrame | None = None,
    test_seasons: list[int] | None = None,
    calibration: str = "sigmoid",
) -> pd.DataFrame:
    test_seasons = test_seasons or config.SOCCER_BACKTEST_SEASONS
    matches = matches if matches is not None else load_soccer()
    matches = matches[matches["season"] <= max(test_seasons)]
    first = int(matches["season"].min())
    df = soccer_training_table(matches)
    out = []
    for season in test_seasons:
        t0 = time.time()
        train, test = season_split(df, season, first + 1)  # first season = Elo burn-in
        if test.empty:
            continue
        ms = OutcomeModelSet(n_classes=3, calibration=calibration).fit(
            train[SOCCER_FEATURES], train["y"].to_numpy(), train["season"].to_numpy()
        )
        probs = ms.predict_proba(test[SOCCER_FEATURES])
        base = np.bincount(train["y"], minlength=3) / len(train)
        probs["base_rates"] = np.tile(base, (len(test), 1))
        dc = np.zeros((len(test), 3))
        for league, idx in test.groupby("league").indices.items():
            hist = matches[matches["league"] == league]
            dc[idx] = walk_forward_dixon_coles(hist, test.iloc[idx])
        probs["dixon_coles"] = dc
        probs["ensemble_full"] = average_probs([probs[m] for m in ENSEMBLE_MEMBERS] + [dc])
        probs["market_open"] = implied_from_decimal(test[["odds_open_home", "odds_open_draw", "odds_open_away"]])
        probs["market_close"] = implied_from_decimal(test[["odds_close_home", "odds_close_draw", "odds_close_away"]])
        block = test[["match_id", "league", "season", "date", "home_team", "away_team", "result", "y"]].copy()
        for name in SOCCER_MODELS:
            for j, c in enumerate(SOCCER_CLASSES):
                block[f"p_{name}_{c}"] = probs[name][:, j]
        out.append(block)
        log.info("soccer season %d: %d test matches, %d train rows, %.1fs", season, len(test), len(train), time.time() - t0)
    return pd.concat(out, ignore_index=True)


def _soccer_probs(preds: pd.DataFrame, model: str) -> np.ndarray:
    return preds[[f"p_{model}_{c}" for c in SOCCER_CLASSES]].to_numpy(dtype=float)


def soccer_metrics(preds: pd.DataFrame, models: list[str] = SOCCER_MODELS) -> pd.DataFrame:
    y = preds["y"].to_numpy()
    rows = []
    for m in models:
        p = _soccer_probs(preds, m)
        rows.append(
            {
                "model": m,
                "log_loss": M.log_loss(y, p),
                "brier": M.brier(y, p),
                "rps": M.rps(y, p),
                "accuracy": M.accuracy(y, p),
            }
        )
    return pd.DataFrame(rows).set_index("model")


def common_subset(preds: pd.DataFrame, models: list[str]) -> pd.DataFrame:
    cols = [c for c in preds.columns if c.startswith("p_") and any(c.startswith(f"p_{m}") for m in models)]
    return preds.dropna(subset=cols)


def evaluate_soccer(preds: pd.DataFrame) -> dict:
    sub = common_subset(preds, SOCCER_MODELS)
    y = sub["y"].to_numpy()
    report: dict = {
        "sport": "soccer",
        "served_model": SERVED,
        "n_matches_total": int(len(preds)),
        "n_matches_common": int(len(sub)),
        "seasons": sorted(int(s) for s in sub["season"].unique()),
        "leagues": sorted(sub["league"].unique().tolist()),
        "outcome_rates": {c: float(np.mean(y == i)) for i, c in enumerate(SOCCER_CLASSES)},
        "overall": soccer_metrics(sub).round(5).to_dict(orient="index"),
        "by_league": {
            lg: soccer_metrics(g).round(5).to_dict(orient="index") for lg, g in sub.groupby("league")
        },
        "by_season": {
            int(s): soccer_metrics(g, ["logistic", "ensemble_full", "dixon_coles", "market_close"])
            .round(5)
            .to_dict(orient="index")
            for s, g in sub.groupby("season")
        },
    }
    losses = {m: M.per_match_log_loss(y, _soccer_probs(sub, m)) for m in SOCCER_MODELS}
    rps_ = {m: M.per_match_rps(y, _soccer_probs(sub, m)) for m in SOCCER_MODELS}
    report["paired_bootstrap_log_loss"] = {
        f"{a} - {b}": M.paired_bootstrap(losses[a], losses[b])
        for a, b in [
            (SERVED, "logistic"),
            (SERVED, "base_rates"),
            (SERVED, "market_open"),
            (SERVED, "market_close"),
            ("xgboost_calibrated", "logistic"),
            ("random_forest_calibrated", "logistic"),
            ("dixon_coles", "logistic"),
        ]
    }
    report["paired_bootstrap_rps"] = {
        f"{a} - {b}": M.paired_bootstrap(rps_[a], rps_[b])
        for a, b in [(SERVED, "logistic"), (SERVED, "market_close")]
    }
    report["calibration"] = {
        m: {
            c: M.calibration_table(_soccer_probs(sub, m)[:, j], (y == j).astype(float)).round(4).to_dict(orient="list")
            for j, c in enumerate(SOCCER_CLASSES)
        }
        for m in ["logistic", "random_forest", "random_forest_calibrated", "xgboost", "xgboost_calibrated", SERVED, "market_close"]
    }
    report["ece_home_win"] = {
        m: M.expected_calibration_error(_soccer_probs(sub, m)[:, 0], (y == 0).astype(float)) for m in SOCCER_MODELS
    }
    return report


# ========================================================================== nfl
def nfl_training_table(games: pd.DataFrame) -> pd.DataFrame:
    df = build_nfl_features(games)
    df["margin"] = df["home_score"] - df["away_score"]
    df["total"] = df["home_score"] + df["away_score"]
    df["y"] = (df["margin"] > 0).astype(int)
    df["tie"] = df["margin"] == 0
    return df


def nfl_walk_forward(games: pd.DataFrame | None = None, test_seasons: list[int] | None = None, calibration: str = "sigmoid") -> pd.DataFrame:
    test_seasons = test_seasons or config.NFL_BACKTEST_SEASONS
    games = games if games is not None else load_nfl()
    games = games[games["season"] <= max(test_seasons)]
    first_train = int(games["season"].min()) + config.NFL_BURN_IN_SEASONS
    df = nfl_training_table(games)
    out = []
    for season in test_seasons:
        t0 = time.time()
        train, test = season_split(df, season, first_train)
        if test.empty:
            continue
        cls_train = train[~train["tie"]]
        ms = OutcomeModelSet(n_classes=2, calibration=calibration).fit(
            cls_train[NFL_FEATURES], cls_train["y"].to_numpy(), cls_train["season"].to_numpy()
        )
        probs = {k: v[:, 1] for k, v in ms.predict_proba(test[NFL_FEATURES]).items()}
        score_model = NFLScoreModel().fit(train[NFL_FEATURES], train["margin"].to_numpy(), train["total"].to_numpy())
        probs["margin_normal"] = score_model.win_prob(test[NFL_FEATURES])
        pred_margin, pred_total = score_model.predict(test[NFL_FEATURES])
        probs["ensemble_full"] = np.mean([probs[m] for m in ENSEMBLE_MEMBERS] + [probs["margin_normal"]], axis=0)
        probs["base_rates"] = np.full(len(test), cls_train["y"].mean())
        probs["elo"] = test["elo_prob_home"].to_numpy()
        probs["market_close"] = implied_from_moneylines(test["home_moneyline"], test["away_moneyline"])
        block = test[
            ["game_id", "season", "week", "game_type", "date", "home_team", "away_team", "home_score", "away_score",
             "margin", "total", "y", "tie", "spread_line", "total_line"]
        ].copy()
        block["pred_margin"] = pred_margin
        block["pred_total"] = pred_total
        for name in NFL_MODELS:
            block[f"p_{name}"] = probs[name]
        out.append(block)
        log.info("nfl season %d: %d games, %d train rows, %.1fs", season, len(test), len(train), time.time() - t0)
    return pd.concat(out, ignore_index=True)


def nfl_metrics(preds: pd.DataFrame, models: list[str] = NFL_MODELS) -> pd.DataFrame:
    y = preds["y"].to_numpy()
    rows = []
    for m in models:
        p = np.clip(preds[f"p_{m}"].to_numpy(dtype=float), 1e-6, 1 - 1e-6)
        mat = np.column_stack([1 - p, p])
        rows.append(
            {"model": m, "log_loss": M.log_loss(y, mat), "brier": M.binary_brier(y, p), "accuracy": M.accuracy(y, mat)}
        )
    return pd.DataFrame(rows).set_index("model")


def evaluate_nfl(preds: pd.DataFrame) -> dict:
    no_tie = preds[~preds["tie"]]
    sub = no_tie.dropna(subset=[f"p_{m}" for m in NFL_MODELS])
    y = sub["y"].to_numpy()
    spread = preds.dropna(subset=["spread_line", "total_line"])
    report: dict = {
        "sport": "nfl",
        "served_model": SERVED,
        "n_games_total": int(len(preds)),
        "n_ties_excluded": int(preds["tie"].sum()),
        "n_games_common": int(len(sub)),
        "seasons": sorted(int(s) for s in sub["season"].unique()),
        "home_win_rate": float(y.mean()),
        "overall": nfl_metrics(sub).round(5).to_dict(orient="index"),
        "by_season": {
            int(s): nfl_metrics(g, ["elo", "logistic", "ensemble_full", "market_close"]).round(5).to_dict(orient="index")
            for s, g in sub.groupby("season")
        },
        "regression": {
            "n_games": int(len(spread)),
            "margin_mae_model": float(np.mean(np.abs(spread["margin"] - spread["pred_margin"]))),
            "margin_mae_vegas_spread": float(np.mean(np.abs(spread["margin"] - spread["spread_line"]))),
            "margin_rmse_model": float(np.sqrt(np.mean((spread["margin"] - spread["pred_margin"]) ** 2))),
            "margin_rmse_vegas_spread": float(np.sqrt(np.mean((spread["margin"] - spread["spread_line"]) ** 2))),
            "total_mae_model": float(np.mean(np.abs(spread["total"] - spread["pred_total"]))),
            "total_mae_vegas_total": float(np.mean(np.abs(spread["total"] - spread["total_line"]))),
            "straight_up_agreement_with_spread": float(
                np.mean(np.sign(spread["pred_margin"]) == np.sign(spread["spread_line"]))
            ),
        },
    }

    def losses(m: str) -> np.ndarray:
        p = np.clip(sub[f"p_{m}"].to_numpy(dtype=float), 1e-6, 1 - 1e-6)
        return M.per_match_log_loss(y, np.column_stack([1 - p, p]))

    report["paired_bootstrap_log_loss"] = {
        f"{a} - {b}": M.paired_bootstrap(losses(a), losses(b))
        for a, b in [
            (SERVED, "logistic"),
            (SERVED, "elo"),
            (SERVED, "market_close"),
            ("xgboost_calibrated", "logistic"),
            ("random_forest_calibrated", "logistic"),
            ("logistic", "elo"),
        ]
    }
    report["calibration"] = {
        m: M.calibration_table(sub[f"p_{m}"].to_numpy(dtype=float), y.astype(float)).round(4).to_dict(orient="list")
        for m in ["elo", "logistic", "random_forest", "random_forest_calibrated", "xgboost", "xgboost_calibrated", SERVED, "market_close"]
    }
    report["ece"] = {
        m: M.expected_calibration_error(sub[f"p_{m}"].to_numpy(dtype=float), y.astype(float)) for m in NFL_MODELS
    }
    return report
