# NFL walk-forward backtest

3815 games, seasons 2012-2025 (regular season and playoffs, 13 ties excluded).

| Model | log loss | brier | accuracy |
|---|---|---|---|
| Base rates (training-set outcome frequencies) | 0.6872 | 0.2470 | 55.6% |
| Elo only (FiveThirtyEight-style) | 0.6309 | 0.2204 | 64.6% |
| Logistic regression (baseline) | 0.6307 | 0.2205 | 64.4% |
| Random Forest (raw) | 0.6341 | 0.2218 | 64.0% |
| Random Forest + Platt calibration | 0.6345 | 0.2219 | 63.9% |
| XGBoost (raw) | 0.6367 | 0.2232 | 63.6% |
| XGBoost + Platt calibration | 0.6389 | 0.2239 | 63.6% |
| Margin regression -> Normal win prob | 0.6296 | 0.2200 | 64.6% |
| Ensemble: LR + RF + XGB (calibrated) | 0.6327 | 0.2212 | 64.1% |
| **Served ensemble** (LR + RF + XGB + structural model) | 0.6314 | 0.2207 | 64.4% |
| Bookmaker closing line (de-margined) | 0.6092 | 0.2109 | 66.5% |

## Point spread and total

| Quantity | Model | Vegas closing line |
|---|---|---|
| Margin MAE (points) | 10.30 | 9.97 |
| Margin RMSE (points) | 13.27 | 12.93 |
| Total points MAE | 10.81 | 10.51 |

## Paired bootstrap, log loss (negative = first model better)

| Comparison (a - b) | Mean difference | 95% CI | Matches |
|---|---|---|---|
| ensemble_full - logistic | +0.0008 | [-0.0014, +0.0030] | 3815 |
| ensemble_full - elo | +0.0005 | [-0.0025, +0.0037] | 3815 |
| ensemble_full - market_close | +0.0222 | [+0.0162, +0.0283] | 3815 |
| xgboost_calibrated - logistic | +0.0082 | [+0.0040, +0.0125] | 3815 |
| random_forest_calibrated - logistic | +0.0039 | [+0.0001, +0.0078] | 3815 |
| logistic - elo | -0.0002 | [-0.0034, +0.0031] | 3815 |

## Log loss by season

| Season | elo | logistic | ensemble_full | market_close |
|---|---|---|---|---|
| 2012 | 0.6265 | 0.6335 | 0.6308 | 0.6023 |
| 2013 | 0.6201 | 0.6189 | 0.6224 | 0.5924 |
| 2014 | 0.6003 | 0.6035 | 0.6026 | 0.5991 |
| 2015 | 0.6417 | 0.6460 | 0.6483 | 0.6488 |
| 2016 | 0.6260 | 0.6204 | 0.6217 | 0.6216 |
| 2017 | 0.6233 | 0.6253 | 0.6290 | 0.5932 |
| 2018 | 0.6357 | 0.6191 | 0.6307 | 0.6135 |
| 2019 | 0.6369 | 0.6380 | 0.6416 | 0.6163 |
| 2020 | 0.6223 | 0.6266 | 0.6214 | 0.5899 |
| 2021 | 0.6567 | 0.6605 | 0.6496 | 0.6232 |
| 2022 | 0.6351 | 0.6348 | 0.6397 | 0.6050 |
| 2023 | 0.6588 | 0.6480 | 0.6500 | 0.6270 |
| 2024 | 0.6099 | 0.6215 | 0.6206 | 0.5892 |
| 2025 | 0.6366 | 0.6302 | 0.6296 | 0.6070 |
