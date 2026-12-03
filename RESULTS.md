# Results

Every number below was produced by `python -m goalforecast backtest --sport all`
on 2026-12-02 with the pinned versions in `requirements.txt` (scikit-learn 1.9.1,
XGBoost 3.4.1, Python 3.12). Full tables, per-league and per-season breakdowns
and calibration bins are in `reports/*_backtest.md` and `reports/*_backtest.json`.
Nothing here is synthetic: synthetic data is used only inside the unit tests.

**Bottom line.** All models clearly beat naive baselines. The served ensemble
beats the logistic-regression baseline by a small, statistically detectable
margin for soccer and not at all for the NFL. Random Forest and XGBoost on their
own do not beat logistic regression in either sport. Bookmaker prices beat every
model in both sports, by a clear margin.

## How it was measured

- **Walk-forward by season.** For each test season, every model is trained only
  on earlier seasons and features are computed only from matches before kick-off
  (one calendar day at a time). Dixon-Coles is refitted every week on matches
  before the refit date.
- **Soccer:** Premier League and La Liga, test seasons 2018/19 to 2025/26,
  6,080 matches; training from 2011/12 (2010/11 is an Elo burn-in season).
- **NFL:** regular season and playoffs, test seasons 2012 to 2025, 3,815 games
  (13 ties excluded from win-probability scoring); training from 2002 (1999-2001
  are an Elo burn-in).
- **Same matches for every model.** Scores are computed on the subset where every
  model and the market have a probability.
- **Market baselines.** Bookmaker odds converted to probabilities with the margin
  removed (proportional method). Soccer: Bet365 pre-match prices and closing
  prices (Pinnacle where available, else market average). NFL: closing
  moneylines. Closing prices are the hardest benchmark there is.
- **Served model fixed in advance.** `ensemble_full` (average of logistic
  regression, calibrated Random Forest, calibrated XGBoost and the sport's
  structural model) was chosen before the backtest ran. It is not the best row
  picked after the fact.
- **Uncertainty.** Differences between models use a paired bootstrap over matches
  (2,000 resamples, 95% interval).

Lower is better for log loss, Brier and RPS. For reference, guessing 1/3 each in
soccer scores log loss ln 3 = 1.099; guessing 50% in the NFL scores ln 2 = 0.693.

## Soccer: home win / draw / away win (6,080 matches)

| Model | Log loss | Brier | RPS | Accuracy |
|---|---|---|---|---|
| Base rates (training outcome frequencies) | 1.0697 | 0.6469 | 0.2296 | 44.5% |
| Logistic regression (baseline) | 0.9852 | 0.5859 | 0.2003 | 52.9% |
| Random Forest | 0.9869 | 0.5874 | 0.2010 | 52.7% |
| Random Forest + Platt calibration | 0.9888 | 0.5888 | 0.2016 | 52.2% |
| XGBoost | 0.9881 | 0.5877 | 0.2011 | 52.6% |
| XGBoost + Platt calibration | 0.9900 | 0.5894 | 0.2018 | 52.5% |
| Dixon-Coles (weekly refit) | 0.9829 | 0.5849 | 0.2001 | 52.6% |
| Ensemble of LR + RF + XGB | 0.9850 | 0.5862 | 0.2005 | 52.9% |
| **Served ensemble** (LR + RF + XGB + Dixon-Coles) | **0.9819** | **0.5841** | **0.1996** | **53.0%** |
| Bookmaker pre-match, Bet365 | 0.9681 | 0.5746 | 0.1953 | 54.0% |
| Bookmaker closing line | 0.9640 | 0.5719 | 0.1941 | 54.2% |

Paired bootstrap, log loss (negative means the first model is better):

| Comparison | Mean difference | 95% interval |
|---|---|---|
| Served ensemble vs logistic regression | -0.0033 | [-0.0058, -0.0008] |
| Served ensemble vs base rates | -0.0879 | [-0.0970, -0.0789] |
| Served ensemble vs Bet365 pre-match | +0.0138 | [+0.0099, +0.0177] |
| Served ensemble vs closing line | +0.0179 | [+0.0138, +0.0222] |
| Calibrated XGBoost vs logistic regression | +0.0048 | [+0.0011, +0.0085] |
| Calibrated Random Forest vs logistic regression | +0.0037 | [-0.0002, +0.0075] |
| Dixon-Coles vs logistic regression | -0.0023 | [-0.0069, +0.0022] |

On RPS the served ensemble is 0.0007 better than logistic regression (95%
interval [-0.0013, +0.0000], so borderline) and 0.0055 worse than the closing
line ([+0.0042, +0.0069]).

What this says:
- **Against the baseline:** the served ensemble improves log loss by 0.0033 over
  logistic regression. The interval excludes zero, but the gain is small and
  accuracy is the same (53.0% vs 52.9%).
- **Where the gain comes from:** Dixon-Coles, a different kind of model that sees
  goals rather than only features. In the Premier League alone it is the best
  single model (0.9725 vs 0.9796 for logistic regression); in La Liga it is not
  (0.9932 vs 0.9907).
- **Random Forest and XGBoost** do not beat logistic regression; calibrated
  XGBoost is measurably worse.
- **Not uniform across slices.** On the slice the v2 site reported (Premier League
  2022/23 to 2024/25, 1,140 matches), logistic regression scores 0.9630 and 54.4%,
  and the served ensemble is worse at 0.9666 and 54.0%. Bet365 scores 0.9487 on
  that slice, identical to the v2 README, which confirms the new data pipeline
  reproduces the old one.
- **Against the market:** the bookmakers are better by 0.014 (pre-match) to 0.018
  (closing) log loss and 1 to 1.2 accuracy points. No model here has an edge on
  the market.

## NFL: home win probability (3,815 games)

| Model | Log loss | Brier | Accuracy |
|---|---|---|---|
| Base rate (home win frequency) | 0.6872 | 0.2470 | 55.6% |
| Elo only (FiveThirtyEight-style) | 0.6309 | 0.2204 | 64.6% |
| Logistic regression (baseline) | 0.6307 | 0.2205 | 64.4% |
| Random Forest | 0.6341 | 0.2218 | 64.0% |
| Random Forest + Platt calibration | 0.6345 | 0.2219 | 63.9% |
| XGBoost | 0.6367 | 0.2232 | 63.6% |
| XGBoost + Platt calibration | 0.6389 | 0.2239 | 63.6% |
| Margin regression -> Normal win probability | 0.6296 | 0.2200 | 64.6% |
| Ensemble of LR + RF + XGB | 0.6327 | 0.2212 | 64.1% |
| **Served ensemble** (LR + RF + XGB + margin regression) | **0.6314** | **0.2207** | **64.4%** |
| Vegas closing moneyline | 0.6092 | 0.2109 | 66.5% |

| Comparison | Mean log-loss difference | 95% interval |
|---|---|---|
| Served ensemble vs logistic regression | +0.0008 | [-0.0014, +0.0030] |
| Served ensemble vs Elo only | +0.0005 | [-0.0025, +0.0037] |
| Served ensemble vs Vegas closing line | +0.0222 | [+0.0162, +0.0283] |
| Calibrated XGBoost vs logistic regression | +0.0082 | [+0.0040, +0.0125] |
| Logistic regression vs Elo only | -0.0002 | [-0.0034, +0.0031] |

Point spread and total (3,829 games with a Vegas line):

| Quantity | Model | Vegas closing line |
|---|---|---|
| Margin MAE (points) | 10.30 | 9.97 |
| Margin RMSE (points) | 13.27 | 12.93 |
| Total points MAE | 10.81 | 10.51 |

What this says:
- **No gain from the ensemble.** The served ensemble, logistic regression and a
  plain Elo rating are statistically indistinguishable. Everything the extra
  features and models add is already in the Elo difference.
- **The best single model** is the simplest structural one: a ridge regression on
  the margin turned into a probability with a normal distribution (0.6296), and
  even that is within noise of Elo.
- **Trees hurt here,** XGBoost most of all.
- **Vegas is clearly better:** 0.022 log loss, about 2 accuracy points, and a
  third of a point in spread error. The model agrees with the favourite named by
  the spread 85% of the time.

## Calibration

Reliability diagrams: `reports/figures/soccer_reliability_home.png`,
`reports/figures/soccer_reliability_draw.png`, `reports/figures/nfl_reliability.png`.

Expected calibration error (10 quantile bins, home-win probability):

| Model | Soccer ECE | NFL ECE |
|---|---|---|
| Logistic regression | 0.022 | 0.028 |
| Random Forest | 0.014 | 0.023 |
| Random Forest + Platt | 0.015 | 0.022 |
| XGBoost | 0.022 | 0.025 |
| XGBoost + Platt | 0.019 | 0.026 |
| Served ensemble | 0.019 | 0.022 |
| Closing market | 0.014 | 0.022 |

- The served soccer model's home-win bins sit within 0.04 of the diagonal
  everywhere (for example predicted 0.17 vs observed 0.17, 0.52 vs 0.48, 0.76 vs
  0.78). With about 600 matches per bin, deviations of that size are mostly noise.
- **Draws** get between 8% and 38% (decile averages 0.15 to 0.32) and are the
  most likely outcome in only 0.5% of matches, while 25% of matches end level. This is
  normal (bookmakers behave the same) and it is why accuracy is a poor metric for
  soccer; log loss and RPS are the right ones.
- **Calibration did not help.** Platt scaling made Random Forest and XGBoost
  slightly worse on log loss in both sports. Isotonic regression was much worse:
  soccer log loss 1.034 (RF) and 1.049 (XGBoost); NFL 0.666 and 0.672 (see
  `reports/*_backtest_isotonic.json`). Two reasons: each calibration fold trains
  the base model without the most recent season, and isotonic overfits a few
  hundred matches per fold. The trees with large leaves were already close to
  calibrated.

## Exploratory, after the fact (not used for any decision)

An ensemble using the *uncalibrated* RF and XGBoost (with LR and the structural
model) scores 0.9809 for soccer (vs 0.9819 served) and 0.6308 for the NFL (vs
0.6314).
Switching the served model to that variant because it scored better on these
test seasons would be selection on the test set. The right way to decide is an
inner validation on training seasons only, which is listed as next work.

## Reproduce

```bash
make venv install
make download    # about 6.5 MB from football-data.co.uk and nflverse, cached in data/
make backtest    # under a minute per sport on a laptop; writes reports/
make test
```

## Caveats

- Matches within a season are not independent (same teams, same weekends); the
  bootstrap intervals are therefore a little too narrow.
- Hyperparameters were fixed by hand, not tuned. Tuning with an inner,
  time-ordered split could change the RF/XGBoost rows.
- The served artifact is retrained on all data including the test seasons; the
  backtest evaluates the training procedure, not that exact file.
- Features use results only (no lineups, injuries, weather or xG), which is the
  most likely reason the market stays ahead.
