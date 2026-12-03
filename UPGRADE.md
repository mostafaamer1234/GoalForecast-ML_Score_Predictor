# UPGRADE: from demo to an honestly evaluated forecasting service

This branch (`production-upgrade`) rebuilds GoalForecast's modelling and serving
on real data. This file says what changed, why, what it cost, and how to explain
it. Measured results are in [RESULTS.md](RESULTS.md).

## 1. Where the project started

| Problem in v1 (Dec 2025) | Evidence | Consequence |
|---|---|---|
| RF and XGBoost were trained only on synthetic matches | `backend/data_generator.py`, `backend/model_trainer.py` | Any accuracy number measured how well the model recovered my own simulator |
| Percentages came from a hand-tuned formula over a jittered, rounded score | `backend/prediction_agent.py` | Probabilities were not learned or validated |
| Inputs at serving time were hand-typed team strengths plus random "player ratings" | `backend/main.py` | Outputs could not be better than my guesses |
| The NFL page sent NFL games to the soccer model | `src/pages/NFL.jsx` posted to `/predict`; the backend ignored `league` | Every NFL team got the default soccer rating; the NFL percentages on the page were hard-coded |
| The model trained at web-server import time; a 33 MB pickle was committed | `backend/main.py`, `backend/football_predictor_model.pkl` | Slow, fragile startup; version-fragile artifact |

v2 (Nov 2026, the live static site) fixed the core honesty problem for one league
with a logistic regression and a walk-forward backtest, but kept the Elo logic in
three copies, had no NFL model, and dropped RF/XGBoost.

## 2. What changed

### Data layer (`goalforecast/data/`)
- **Sources, all free and key-less.** Soccer: football-data.co.uk results and odds
  for the Premier League (E0) and La Liga (SP1), 2010/11 to today (12,419
  matches), plus `fixtures.csv` for upcoming games. NFL: nflverse `games.csv`,
  1999 to today (7,548 games including scheduled ones) with Vegas closing
  spread, total and moneylines.
- **Caching.** Completed seasons are downloaded once and treated as immutable;
  the current season and fixtures refresh after 6 hours. Downloads are atomic
  (temp file then rename), retried, and fall back to the cached copy if the
  source is down. A `manifest.json` records URL, SHA-256, size and time for
  every file.
- **Schema validation.** Each loader maps season-specific raw columns onto one
  canonical table and validates columns, types, ranges, allowed values and
  uniqueness. Closing odds use Pinnacle, then the market average, then Bet365,
  because Pinnacle disappears from the files mid 2025/26.
- **Not committed.** `data/` and `models/` are gitignored; everything is
  reproducible from the public sources.

### Features (`goalforecast/features/`)
- **One builder per sport, used for both training and serving.** The training
  table and a live request go through the same `features_for` method, so
  train/serve skew is impossible by construction. A test checks parity.
- **Strict time ordering.** Matches are processed one calendar day at a time:
  features for every match that day first, state updates second. A perturbation
  test rewrites every result from a cutoff day onward and asserts that no
  feature on or before that day changes.
- **Soccer:** goal-margin Elo (summer regression toward 1500, relegation-level
  entry rating for promoted or returning clubs), last-5 points/goals/shots on
  target for and against, EWMA attack and defence strengths with the expected
  goals they imply, rest days, promoted flag, games played, league home edge.
- **NFL:** FiveThirtyEight-style Elo (margin-of-victory multiplier, offseason
  regression), EWMA points for and against, last-4 margin, rest days from the
  published schedule, win percentage, neutral/divisional/playoff flags.

### Models (`goalforecast/models/`)
- **Outcome classifiers:** multinomial logistic regression (baseline), Random
  Forest, XGBoost. Hyperparameters are fixed, conservative values chosen before
  any test season was scored.
- **Calibration:** `CalibratedClassifierCV` with time-ordered season folds (train
  on seasons before S, calibrate on S, for the last two training seasons). Platt
  by default; isotonic was also measured.
- **Soccer scorelines:** Dixon-Coles, fitted as a time-weighted Poisson GLM with
  scikit-learn's `PoissonRegressor` plus a 1-D fit of the low-score correction
  `rho`. It gives a full scoreline grid and H/D/A probabilities from the same
  model. Refitted weekly in the backtest.
- **NFL scores:** ridge regressions for margin and total; residual SDs (about 13
  points) turn them into a win probability and, via Monte Carlo from a bivariate
  normal, a score distribution with 80% intervals.
- **Ensemble:** the served model averages LR, calibrated RF, calibrated XGBoost
  and the sport's structural model (Dixon-Coles or margin regression). This
  choice was fixed before the backtest was run, not picked from its results.

### Evaluation (`goalforecast/evaluation/`)
- Walk-forward by season: soccer 2018/19 to 2025/26 (6,080 matches), NFL 2012
  to 2025 (3,815 games). Every model is retrained per season on earlier seasons.
- Metrics: log loss, Brier, ranked probability score (soccer), accuracy,
  reliability tables, ECE, and paired-bootstrap intervals for model differences.
- Market baselines with the bookmaker margin removed: Bet365 pre-match and
  closing (Pinnacle/average) for soccer, closing moneylines for the NFL; also
  margin and total error against the Vegas spread and total.
- All models are scored on the same matches (the common subset).

### Serving (`goalforecast/api/`, `goalforecast/serving.py`, `goalforecast/registry.py`)
- **Registry.** `python -m goalforecast train` writes
  `models/registry/<sport>/<version>/{model.joblib, metadata.json}` and promotes
  it via `LATEST`. The version id contains the time and the artifact's SHA-256;
  metadata records data range, features, library versions, git commit and the
  backtest headline. Loading checks the hash and warns on library mismatches.
- **No training in the web process.** The API only loads artifacts.
- **Live state without retraining.** On startup, and at most every 30 minutes,
  the API replays results that arrived after training through the same feature
  builder (and refits Dixon-Coles), then swaps the new state in atomically.
- **Routing fixed.** `/predict/nfl` uses the NFL model, and the legacy `/predict`
  routes `league: "NFL"` there. A test pins this.
- **Contracts.** Pydantic request/response models (bad input gives 422), unknown
  teams give 404 with suggestions (no fuzzy auto-matching that could turn "Man
  United" into "Man City"), a missing model gives 503, `/health` reports model
  versions, state dates and cache hit counts. Predictions are memoised per model
  and state version; data views use a TTL cache. CORS is an explicit origin list
  with credentials off.

### Frontend (`src/`)
- The NFL page loads the real schedule, standings and results and calls the NFL
  model; fake percentages and the draw column are gone.
- Soccer pages take the outcome call from the probabilities, label the
  scoreline "most likely score", show the de-margined bookmaker price next to
  each prediction, and fetch predictions in parallel.

### Engineering
- 56 tests (unit, leakage, API contract, registry, team names), run on small synthetic
  fixtures so CI needs no network. Ruff lint. GitHub Actions: lint and tests,
  Docker image builds, frontend lint and build, the v2 site backtest, and an
  on-demand real-data backtest that uploads reports.
- `Dockerfile` (API, non-root, healthcheck), `Dockerfile.web` (nginx), a Compose
  stack with a one-shot trainer, and a `Makefile`.

### Left as is
- `site/` and `backtest/` (the deployed v2 static site and its logistic model)
  are unchanged and still tested in CI. `backend/` (v1) is kept for history and
  is no longer used by the frontend.

## 3. Two bugs found while checking the new system

Neither fix moved the aggregate backtest numbers measurably (served soccer log
loss 0.9818 before, 0.9819 after); both are correctness fixes that matter for
individual predictions.

1. **Returning clubs kept a stale rating.** Hull (last in the Premier League in
   2016/17) came back with an old Elo rating that summer regressions had pulled
   toward average. The model gave Hull 43% at home to Nottingham Forest; the
   market said 25%. Fix: any team entering the league starts at the
   relegation-level prior. I found it by comparing live predictions with market
   prices, which is the cheapest monitoring there is.
2. **The Elo scale drifted.** Regressing toward the mean of all rated teams,
   with promoted teams entering low, let the average active rating fall about 7
   points a season (1489 to 1375 over 16 seasons). Tree models split on absolute
   values, so later seasons fell outside their training range. Fix: regress
   toward a fixed 1500; the average now stays within 1481-1491.

## 4. Tradeoffs and decisions

| Decision | Alternative | Why this one |
|---|---|---|
| Fixed hyperparameters | Tune per season with inner time-series CV | Avoids selection on test seasons and keeps the backtest cheap; tuning with an inner split is the next step |
| Pre-registered ensemble | Serve whichever model scored best | Choosing the winner on the test seasons would overstate its performance |
| Platt calibration on season folds | Isotonic; no calibration | Isotonic overfit badly with a few hundred matches per fold. Platt also did not help here (see RESULTS.md), and it costs the most recent season of training data per fold |
| Two-stage Dixon-Coles in scikit-learn | Full joint maximum likelihood (scipy) | About 100x faster, which allows weekly refits; the approximation only affects `rho` slightly |
| File-system registry | MLflow | One less service for a one-person project; the layout maps directly onto MLflow or S3 |
| Replay new results at serve time | Retrain nightly | Ratings move every matchday, model weights barely do; replay keeps features fresh in milliseconds |
| Proportional de-margining | Shin or power method | Simplest standard method; the choice changes market log loss only slightly |
| Synthetic data only in tests | Synthetic augmentation for training | Real data is plentiful; synthetic data only makes tests fast and offline |
| Ties excluded from NFL classification | Three-class model | 13 ties in 3,828 games; a third class would be almost empty |

## 5. Known limitations

- The market is better than every model in both sports, by a clear margin.
- Features use results only: no lineups, injuries, xG (football-data has xG only
  from 2026/27), weather or travel. Rest days ignore cup and European games,
  which are not in the data.
- The bootstrap treats matches as independent, which slightly understates
  uncertainty.
- The served model is trained on all data, including the backtest seasons, so
  the backtest describes the procedure, not that exact artifact.
- The React app was checked with lint, a production build and API contract
  tests, not in a browser in this session.

## 6. How to explain this in an interview

**The 30-second version.** "GoalForecast predicts soccer and NFL results. The
first version looked good but was trained on synthetic data and its percentages
came from a formula I tuned by hand, and the NFL page was quietly running the
soccer model. I rebuilt it on 12,000 real soccer matches and 7,500 NFL games
from free public data, with strict time-ordered features, logistic regression,
Random Forest, XGBoost, a Dixon-Coles scoreline model, and a walk-forward
backtest against bookmaker odds. The ensemble beats a logistic baseline only
slightly for soccer and not at all for the NFL, and the bookmakers beat
everything. I report that, because the point was to measure honestly."

**If asked "why didn't XGBoost win?"** "The signal is weak and mostly linear in
a few features, like the Elo gap. With a few thousand rows, a linear model
trained directly on log loss has low variance and is already well calibrated.
Trees spend capacity on noise. The ensemble helps a little in soccer because
Dixon-Coles is a genuinely different model that sees goals, not just results."

**If asked "how do you know there's no leakage?"** "Three things. Features are
built one day at a time: compute for every match that day, then update. A test
rewrites every result from a cutoff day onward and checks that no earlier
feature changes. And odds are never features, which a test also checks. A
sanity check too: if I had beaten the bookmakers by a lot, I would have looked
for leakage first."

**If asked "why calibrate, and why did it not help?"** "Log loss punishes
confident mistakes, so probabilities have to mean what they say. My calibrator
needs data the model has not seen, so each fold trains on fewer seasons, and the
trees with large leaves were already close to calibrated. The measured effect
was slightly worse log loss, so the honest conclusion is: calibration was not
the bottleneck here."

**If asked "how is this production-ready?"** "Training is offline and
versioned with a hash; the API only loads artifacts; the same feature code
serves and trains; new results are replayed into the state without retraining;
inputs are validated; unknown teams get a clear 404; there is a health endpoint,
caching, Docker, CI, and tests that pin the routing bug that existed before."

**What I would do next.** Tune with inner time-series validation; add xG and
lineup data; use the market price as a prior and model only the residual; log
live predictions and score them after each matchday against the market, which
is the monitoring signal I would alert on.

**How this maps to a typical Python ML stack.** Everything is Python, pandas, NumPy and
scikit-learn (pipelines, `CalibratedClassifierCV`, `PoissonRegressor`, `Ridge`,
`RandomForestClassifier`), with XGBoost as the one extra library. The patterns
carry over to finance data: point-in-time features with no look-ahead,
walk-forward validation by period, schema checks at ingestion, and comparison
with a strong external baseline before claiming a model adds value.
