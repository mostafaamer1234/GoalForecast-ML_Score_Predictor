"""NFL point-spread and score-distribution model.

Two ridge regressions on the pre-game features predict the home margin
(home - away points) and the total points. Their residuals are close to
normal with sd ~13-14 points (margin) and ~13 points (total), the
well-known NFL figures, so:

    P(home win) = Phi(mu_margin / sd_margin)                  (ties ~0.3%, ignored)
    home points = (total + margin) / 2,  away = (total - margin) / 2

A Monte Carlo draw from the bivariate normal of (margin, total), using the
residual correlation, gives a score distribution with intervals. Normal
scores do not reproduce the NFL's "key numbers" (3, 7), so the distribution
is honest about centre and spread, not about the exact final score.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


def _ridge(alpha: float) -> Pipeline:
    return Pipeline([("scale", StandardScaler()), ("reg", Ridge(alpha=alpha))])


@dataclass
class NFLScoreModel:
    alpha: float = 10.0
    feature_names: list[str] = field(default_factory=list)
    margin_model: Pipeline | None = None
    total_model: Pipeline | None = None
    sd_margin: float = 13.5
    sd_total: float = 13.0
    corr: float = 0.0

    def fit(self, X: pd.DataFrame, margin: np.ndarray, total: np.ndarray) -> "NFLScoreModel":
        self.feature_names = list(X.columns)
        Xv = X.to_numpy(dtype=float)
        self.margin_model = _ridge(self.alpha).fit(Xv, margin)
        self.total_model = _ridge(self.alpha).fit(Xv, total)
        rm = margin - self.margin_model.predict(Xv)
        rt = total - self.total_model.predict(Xv)
        dof = max(len(margin) - Xv.shape[1] - 1, 1)
        self.sd_margin = float(np.sqrt(np.sum(rm**2) / dof))
        self.sd_total = float(np.sqrt(np.sum(rt**2) / dof))
        self.corr = float(np.corrcoef(rm, rt)[0, 1])
        return self

    def predict(self, X: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        Xv = X[self.feature_names].to_numpy(dtype=float)
        return self.margin_model.predict(Xv), self.total_model.predict(Xv)

    def win_prob(self, X: pd.DataFrame) -> np.ndarray:
        margin, _ = self.predict(X)
        return norm.cdf(margin / self.sd_margin)

    def simulate(self, X_row: pd.DataFrame, n: int = 20000, seed: int = 0) -> dict:
        """Score distribution for one game via Monte Carlo."""
        margin, total = (v[0] for v in self.predict(X_row))
        cov = np.array(
            [
                [self.sd_margin**2, self.corr * self.sd_margin * self.sd_total],
                [self.corr * self.sd_margin * self.sd_total, self.sd_total**2],
            ]
        )
        rng = np.random.default_rng(seed)
        draws = rng.multivariate_normal([margin, total], cov, size=n)
        home = np.clip(np.round((draws[:, 1] + draws[:, 0]) / 2), 0, None)
        away = np.clip(np.round((draws[:, 1] - draws[:, 0]) / 2), 0, None)
        return {
            "expected_margin": float(margin),
            "expected_total": float(total),
            "expected_home_points": float((total + margin) / 2),
            "expected_away_points": float((total - margin) / 2),
            "home_points_80": [float(np.percentile(home, 10)), float(np.percentile(home, 90))],
            "away_points_80": [float(np.percentile(away, 10)), float(np.percentile(away, 90))],
            "margin_80": [float(np.percentile(home - away, 10)), float(np.percentile(home - away, 90))],
            "p_home_win_sim": float(np.mean(home > away)),
            "p_tie_sim": float(np.mean(home == away)),
        }
