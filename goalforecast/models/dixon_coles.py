"""Dixon-Coles scoreline model (Dixon & Coles, 1997), fitted with scikit-learn.

Goals are modelled as two Poisson counts:

    home_goals ~ Poisson(lam),  log lam = c + home_adv + attack[home] + defence[away]
    away_goals ~ Poisson(mu),   log mu  = c +            attack[away] + defence[home]

(``defence`` here is "goals conceded" strength: higher = worse defence.)

Two-stage fit, chosen for speed and explainability:
1. The log-linear Poisson part is a weighted Poisson GLM on a one-hot design,
   fitted with ``sklearn.linear_model.PoissonRegressor``. Matches are weighted
   by exp(-xi * days_ago) so recent form matters more, and a small L2 penalty
   shrinks teams with little data toward average.
2. Given those rates, the Dixon-Coles dependence parameter ``rho`` (which
   corrects the independent-Poisson under-prediction of 0-0 and 1-1, and
   over-prediction of 1-0 / 0-1) is found by 1-D maximum likelihood.

The full joint maximum likelihood would move the parameters slightly; the
two-stage version is a standard approximation and is ~100x faster, which
matters because the backtest refits every week.

Outputs: a full scoreline probability grid, expected goals, and H/D/A
probabilities that are consistent with the scorelines (unlike v1, which
derived percentages from a rounded score with a hand-tuned formula).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from scipy.stats import poisson
from sklearn.linear_model import PoissonRegressor


def tau(x: np.ndarray, y: np.ndarray, lam: np.ndarray, mu: np.ndarray, rho: float) -> np.ndarray:
    """Dixon-Coles low-score correction factor."""
    out = np.ones_like(lam, dtype=float)
    out = np.where((x == 0) & (y == 0), 1 - lam * mu * rho, out)
    out = np.where((x == 0) & (y == 1), 1 + lam * rho, out)
    out = np.where((x == 1) & (y == 0), 1 + mu * rho, out)
    out = np.where((x == 1) & (y == 1), 1 - rho, out)
    return out


@dataclass
class DixonColes:
    xi: float = 0.0019  # time decay per day: weight halves in ~1 year
    l2: float = 0.002
    window_days: int = 3 * 365
    max_goals: int = 10
    teams: list[str] = field(default_factory=list)
    attack: dict[str, float] = field(default_factory=dict)
    defence: dict[str, float] = field(default_factory=dict)
    intercept: float = 0.0
    home_adv: float = 0.0
    rho: float = 0.0
    as_of: pd.Timestamp | None = None

    def fit(self, matches: pd.DataFrame, as_of: pd.Timestamp | None = None) -> "DixonColes":
        """Fit on matches strictly before ``as_of`` (default: day after the last match)."""
        as_of = pd.Timestamp(as_of) if as_of is not None else matches["date"].max() + pd.Timedelta(days=1)
        m = matches[(matches["date"] < as_of) & (matches["date"] >= as_of - pd.Timedelta(days=self.window_days))]
        if len(m) < 50:
            raise ValueError(f"too few matches to fit Dixon-Coles before {as_of.date()}: {len(m)}")
        self.as_of = as_of
        self.teams = sorted(set(m["home_team"]) | set(m["away_team"]))
        idx = {t: i for i, t in enumerate(self.teams)}
        n, k = len(m), len(self.teams)
        hi = m["home_team"].map(idx).to_numpy()
        ai = m["away_team"].map(idx).to_numpy()
        days = (as_of - m["date"]).dt.days.to_numpy()
        w = np.exp(-self.xi * days)

        X = np.zeros((2 * n, 1 + 2 * k))
        rows = np.arange(n)
        X[rows, 0] = 1.0  # home indicator on the home-goals rows
        X[rows, 1 + hi] = 1.0  # attack of home team
        X[rows, 1 + k + ai] = 1.0  # defence of away team
        X[n + rows, 1 + ai] = 1.0  # attack of away team
        X[n + rows, 1 + k + hi] = 1.0  # defence of home team
        y = np.concatenate([m["home_goals"].to_numpy(), m["away_goals"].to_numpy()]).astype(float)
        sw = np.concatenate([w, w])

        glm = PoissonRegressor(alpha=self.l2, max_iter=1000, tol=1e-8).fit(X, y, sample_weight=sw)
        coef = glm.coef_
        self.intercept = float(glm.intercept_)
        self.home_adv = float(coef[0])
        self.attack = {t: float(coef[1 + i]) for t, i in idx.items()}
        self.defence = {t: float(coef[1 + k + i]) for t, i in idx.items()}

        lam = np.exp(self.intercept + self.home_adv + coef[1 + hi] + coef[1 + k + ai])
        mu = np.exp(self.intercept + coef[1 + ai] + coef[1 + k + hi])
        hg, ag = m["home_goals"].to_numpy(), m["away_goals"].to_numpy()
        low = (hg <= 1) & (ag <= 1)  # tau == 1 elsewhere, so only these rows matter

        def nll(rho: float) -> float:
            t = tau(hg[low], ag[low], lam[low], mu[low], rho)
            if np.any(t <= 0):
                return 1e10
            return -float(np.sum(w[low] * np.log(t)))

        # keep every tau positive for plausible rates
        bound = 0.95 / max(1.0, float(np.max(lam * mu)))
        res = minimize_scalar(nll, bounds=(-min(0.3, bound), 0.3), method="bounded")
        self.rho = float(res.x)
        return self

    # ------------------------------------------------------------ prediction
    def _prior(self) -> tuple[float, float]:
        """Parameters for a team with no history in the window (usually promoted)."""
        strength = sorted(self.teams, key=lambda t: self.attack[t] - self.defence[t])[:3]
        return (
            float(np.mean([self.attack[t] for t in strength])),
            float(np.mean([self.defence[t] for t in strength])),
        )

    def params(self, team: str) -> tuple[float, float]:
        if team in self.attack:
            return self.attack[team], self.defence[team]
        return self._prior()

    def rates(self, home: str, away: str) -> tuple[float, float]:
        ah, dh = self.params(home)
        aa, da = self.params(away)
        lam = float(np.exp(self.intercept + self.home_adv + ah + da))
        mu = float(np.exp(self.intercept + aa + dh))
        return lam, mu

    def score_matrix(self, home: str, away: str) -> np.ndarray:
        lam, mu = self.rates(home, away)
        g = np.arange(self.max_goals + 1)
        mat = np.outer(poisson.pmf(g, lam), poisson.pmf(g, mu))
        x, y = np.meshgrid(g[:2], g[:2], indexing="ij")
        mat[:2, :2] *= tau(x, y, np.full(x.shape, lam), np.full(x.shape, mu), self.rho)
        return mat / mat.sum()

    @staticmethod
    def outcome_from_matrix(mat: np.ndarray) -> np.ndarray:
        return np.array([np.tril(mat, -1).sum(), np.trace(mat), np.triu(mat, 1).sum()])

    def outcome_probs(self, home: str, away: str) -> np.ndarray:
        """[P(home win), P(draw), P(away win)]."""
        return self.outcome_from_matrix(self.score_matrix(home, away))

    def top_scorelines(self, home: str, away: str, n: int = 5) -> list[dict]:
        mat = self.score_matrix(home, away)
        flat = np.argsort(mat, axis=None)[::-1][:n]
        return [
            {"home": int(i), "away": int(j), "prob": float(mat[i, j])}
            for i, j in zip(*np.unravel_index(flat, mat.shape))
        ]


def walk_forward_dixon_coles(
    history: pd.DataFrame, targets: pd.DataFrame, refit_every_days: int = 7, **kwargs
) -> np.ndarray:
    """H/D/A probabilities for ``targets`` (one league), refitting every week.

    Each refit uses only matches strictly before the refit date, and each target
    match uses the latest fit made on or before its own date.
    """
    out = np.zeros((len(targets), 3))
    model: DixonColes | None = None
    last_fit: pd.Timestamp | None = None
    order = np.argsort(targets["date"].to_numpy(), kind="stable")
    for pos in order:
        row = targets.iloc[pos]
        if model is None or (row["date"] - last_fit).days >= refit_every_days:
            model = DixonColes(**kwargs).fit(history, as_of=row["date"])
            last_fit = row["date"]
        out[pos] = model.outcome_probs(row["home_team"], row["away_team"])
    return out
