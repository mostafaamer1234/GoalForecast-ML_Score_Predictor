# GoalForecast: soccer and NFL outcome forecasting, honestly evaluated

![CI](https://github.com/mostafaamer1234/GoalForecast-ML_Score_Predictor/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12-blue)
![React](https://img.shields.io/badge/frontend-React%20%2B%20Vite-61dafb)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

GoalForecast predicts **win/draw/loss probabilities and scorelines** for the
Premier League and La Liga, and **win probabilities, point spreads and score
distributions** for the NFL. It is a full-stack project: a Python pipeline
(pandas, NumPy, scikit-learn, XGBoost) that downloads real public data, builds
time-ordered features, trains and backtests models; a FastAPI service with a
versioned model registry; and a React/Vite frontend.

**Results in one paragraph** ([details](RESULTS.md)). On 6,080 soccer matches
(2018/19 to 2025/26) the served ensemble (logistic regression, Random Forest,
XGBoost, Dixon-Coles) scores log loss 0.982, slightly but detectably better than
a logistic-regression baseline (0.985) and far better than base rates (1.070),
but worse than de-margined closing bookmaker odds (0.964). On 3,815 NFL games
(2012 to 2025) the ensemble (0.631) is no better than logistic regression or a
plain Elo rating, and Vegas (0.609) is better. Random Forest and XGBoost alone
never beat logistic regression.

What changed from the earlier versions, and why, is in [UPGRADE.md](UPGRADE.md).

## Architecture

```mermaid
flowchart LR
    subgraph sources[Free public data, no API keys]
        FD[football-data.co.uk<br/>results, odds, fixtures]
        NV[nflverse games.csv<br/>scores, schedule, Vegas lines]
    end
    subgraph pipeline[goalforecast Python package]
        DL[data/<br/>download + cache + manifest<br/>schema validation]
        FB[features/<br/>time-ordered builders<br/>Elo, form, strengths, rest]
        MD[models/<br/>LR, RF, XGBoost, calibration<br/>Dixon-Coles, NFL margin/total]
        EV[evaluation/<br/>walk-forward backtest<br/>vs de-margined market]
        RG[(registry/<br/>versioned artifacts<br/>+ metadata + SHA-256)]
    end
    subgraph serving[Serving]
        API[FastAPI<br/>/predict/soccer, /predict/nfl<br/>/health, /models, data views]
        WEB[React/Vite app]
    end
    FD --> DL
    NV --> DL
    DL --> FB --> MD
    MD --> EV --> RP[reports/ + RESULTS.md]
    MD -->|train| RG
    RG -->|load at startup| API
    DL -->|new results replayed<br/>into feature state| API
    API --> WEB
```

The same feature builder object produces the training table and answers live
requests, so training and serving cannot drift apart. The API never trains; it
loads the promoted artifact and replays results that arrived after training.

## Quick start

```bash
make venv install        # Python 3.12 virtualenv in .venv (gitignored)
make download            # fetch and cache all data into data/ (gitignored)
make backtest            # walk-forward evaluation -> reports/
make train               # fit final models -> models/registry/ (gitignored)
make serve               # API on http://127.0.0.1:8000, docs at /docs
make frontend-install frontend-dev   # React app on http://localhost:5173
make test                # 56 tests, no network needed
```

Or everything in containers (downloads data, trains, then serves):

```bash
docker compose up --build    # API on :8000, React app on :5173
```

## Data

| Sport | Source | Coverage | Used for |
|---|---|---|---|
| Soccer | [football-data.co.uk](https://www.football-data.co.uk/) (free for non-commercial use) | Premier League and La Liga, 2010/11 to today, 12,419 matches; upcoming fixtures | Results, shots on target, Bet365 and closing odds (odds for evaluation only) |
| NFL | [nflverse nfldata](https://github.com/nflverse/nfldata) `games.csv` | 1999 to today, 7,548 games incl. scheduled | Scores, schedule, rest days, Vegas spread/total/moneylines (lines for evaluation only) |

Completed seasons are cached once; the current season refreshes after 6 hours.
Every downloaded file is recorded with its SHA-256 in `data/raw/*/manifest.json`,
and every table is schema-validated before use. Bookmaker prices are never model
features; a test enforces that.

## Models

| | Soccer | NFL |
|---|---|---|
| Baseline | Multinomial logistic regression | Logistic regression; plain Elo |
| Tree models | Random Forest, XGBoost (+ Platt calibration on season folds) | Same |
| Structural model | Dixon-Coles (time-weighted Poisson GLM + low-score correction), refit weekly | Ridge regression on margin and total, normal residuals, Monte Carlo score distribution |
| Served | Average of LR, calibrated RF, calibrated XGBoost, Dixon-Coles | Average of LR, calibrated RF, calibrated XGBoost, margin model |
| Features | Goal-margin Elo, last-5 form, shots on target, EWMA attack/defence, expected goals, rest days, promoted flag | FiveThirtyEight-style Elo, EWMA points for/against, last-4 margin, rest days, win %, neutral/divisional/playoff flags |

## API

| Method and path | What it returns |
|---|---|
| `GET /health` | Status, loaded model versions, state date, cache hit counts |
| `GET /models` | Loaded versions and the registry with metadata |
| `GET /teams/{soccer\|nfl}?league=E0` | Team names the model knows |
| `POST /predict/soccer` | H/D/A probabilities, per-model breakdown, expected goals, top 5 scorelines |
| `POST /predict/nfl` | Win probability, predicted spread and total, expected score with 80% intervals |
| `POST /predict` | Compatibility route for the React pages; `league: "NFL"` goes to the NFL model |
| `GET /soccer/{league}/fixtures`, `/table`, `/recent` | Upcoming fixtures with market prices, league table, recent results |
| `GET /nfl/fixtures`, `/nfl/standings`, `/nfl/recent` | NFL schedule with Vegas prices, standings, recent results |

```bash
curl -s localhost:8000/predict/soccer -H 'content-type: application/json' \
  -d '{"league": "EPL", "home_team": "Arsenal", "away_team": "Chelsea"}'
curl -s localhost:8000/predict/nfl -H 'content-type: application/json' \
  -d '{"home_team": "Kansas City Chiefs", "away_team": "BUF"}'
```

Unknown teams return 404 with suggestions, invalid input returns 422, and a
missing model returns 503.

## Project layout

```
goalforecast/            the pipeline and service (Python package)
  config.py              paths, leagues, seasons, URLs
  data/                  download.py, schema.py, soccer.py, nfl.py
  features/              soccer.py, nfl.py (stateful, time-ordered builders)
  models/                outcome.py, dixon_coles.py, nfl_score.py
  evaluation/            metrics.py, market.py, backtest.py, report.py
  registry.py            versioned model artifacts
  training.py            final fit + registration
  serving.py             predictors (team resolution, caching, state refresh)
  teams.py               name resolution between feeds
  api/                   FastAPI app, pydantic schemas, data views
  cli.py                 python -m goalforecast {download,backtest,train,models,serve}
tests/                   unit, leakage, API and registry tests (synthetic fixtures)
reports/                 backtest summaries and reliability plots (committed)
src/                     React/Vite frontend
site/, backtest/         v2: the static demo site and its logistic-regression backtest
backend/                 v1: original FastAPI app trained on synthetic data (kept for history)
```

## Earlier versions

- **v1 (Dec 2025)** in `backend/`: Random Forest + XGBoost regressors trained on
  synthetic matches, with probabilities from a hand-tuned formula. Kept for
  history; the frontend no longer calls it.
- **v2 (Nov 2026)** in `backtest/` and `site/`: a logistic regression on real
  Premier League data with a walk-forward backtest, deployed as a static site at
  [goalforecast.vercel.app](https://goalforecast.vercel.app). Unchanged on this
  branch and still tested in CI.

## License

MIT. Data belongs to its providers; check their terms before commercial use.
