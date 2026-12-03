"""Outcome-probability classifiers: logistic baseline, Random Forest, XGBoost,
season-wise probability calibration, and a probability-averaging ensemble.

Hyperparameters are fixed, conservative values chosen *before* looking at any
test season (shallow trees, large leaves, strong regularisation), because the
training sets are small (a few thousand matches) and the signal is weak. They
are not tuned on the backtest; tuning on the test seasons would be leakage
through model selection.

Calibration: tree ensembles are usually not calibrated out of the box (RF
probabilities are pulled toward the middle; boosted trees can be
over-confident). We wrap them in ``CalibratedClassifierCV`` with *time-ordered*
splits: for each of the last ``n_folds`` training seasons, a model is trained on
the seasons before it and the calibrator (Platt sigmoid or isotonic) is fitted
on that season. The final probability is the mean over folds. The test season
is never seen.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from goalforecast.config import RANDOM_STATE


def make_logistic(C: float = 0.5) -> Pipeline:
    return Pipeline([("scale", StandardScaler()), ("clf", LogisticRegression(C=C, max_iter=5000))])


def make_random_forest() -> RandomForestClassifier:
    return RandomForestClassifier(
        n_estimators=400,
        min_samples_leaf=40,
        max_features=0.4,
        n_jobs=-1,
        random_state=RANDOM_STATE,
    )


def make_xgboost(n_classes: int) -> XGBClassifier:
    common = dict(
        n_estimators=350,
        max_depth=3,
        learning_rate=0.03,
        subsample=0.8,
        colsample_bytree=0.7,
        min_child_weight=20,
        reg_lambda=5.0,
        tree_method="hist",
        n_jobs=1,  # single thread: bit-for-bit reproducible runs
        random_state=RANDOM_STATE,
    )
    if n_classes == 2:
        return XGBClassifier(objective="binary:logistic", eval_metric="logloss", **common)
    return XGBClassifier(objective="multi:softprob", eval_metric="mlogloss", **common)


def season_calibration_splits(seasons: np.ndarray, n_folds: int = 2) -> list[tuple[np.ndarray, np.ndarray]]:
    """Expanding-window splits: train on seasons < s, calibrate on season s."""
    seasons = np.asarray(seasons)
    uniq = np.unique(seasons)
    if len(uniq) < n_folds + 1:
        raise ValueError(f"need at least {n_folds + 1} seasons for calibration, got {len(uniq)}")
    return [(np.flatnonzero(seasons < s), np.flatnonzero(seasons == s)) for s in uniq[-n_folds:]]


def make_calibrated(estimator, seasons: np.ndarray, method: str = "sigmoid", n_folds: int = 2) -> CalibratedClassifierCV:
    return CalibratedClassifierCV(
        estimator, method=method, cv=season_calibration_splits(seasons, n_folds), ensemble=True
    )


# Names used in reports and the API. Keep stable.
LOGISTIC = "logistic"
RF = "random_forest"
XGB = "xgboost"
RF_CAL = "random_forest_calibrated"
XGB_CAL = "xgboost_calibrated"
ENSEMBLE = "ensemble"
ENSEMBLE_MEMBERS = (LOGISTIC, RF_CAL, XGB_CAL)


@dataclass
class OutcomeModelSet:
    """Fits every outcome classifier on one training table.

    ``include_raw`` also fits uncalibrated RF/XGB, so the backtest can show what
    calibration buys. The served model only needs the ensemble members.
    """

    n_classes: int
    calibration: str = "sigmoid"
    include_raw: bool = True
    models: dict = field(default_factory=dict)
    feature_names: list[str] = field(default_factory=list)

    def fit(self, X: pd.DataFrame, y: np.ndarray, seasons: np.ndarray) -> "OutcomeModelSet":
        self.feature_names = list(X.columns)
        Xv = X.to_numpy(dtype=float)
        specs = {
            LOGISTIC: make_logistic(),
            RF_CAL: make_calibrated(make_random_forest(), seasons, self.calibration),
            XGB_CAL: make_calibrated(make_xgboost(self.n_classes), seasons, self.calibration),
        }
        if self.include_raw:
            specs[RF] = make_random_forest()
            specs[XGB] = make_xgboost(self.n_classes)
        self.models = {name: clone(est).fit(Xv, y) for name, est in specs.items()}
        return self

    def predict_proba(self, X: pd.DataFrame) -> dict[str, np.ndarray]:
        Xv = X[self.feature_names].to_numpy(dtype=float)
        out = {name: m.predict_proba(Xv) for name, m in self.models.items()}
        out[ENSEMBLE] = average_probs([out[n] for n in ENSEMBLE_MEMBERS])
        return out


def average_probs(prob_list: list[np.ndarray], weights: list[float] | None = None) -> np.ndarray:
    """Weighted mean of probability matrices, renormalised row-wise."""
    w = np.ones(len(prob_list)) if weights is None else np.asarray(weights, dtype=float)
    stacked = np.stack(prob_list)
    avg = np.tensordot(w / w.sum(), stacked, axes=1)
    return avg / avg.sum(axis=1, keepdims=True)
