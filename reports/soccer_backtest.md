# SOCCER walk-forward backtest

6080 matches (E0, SP1), test seasons 2018/19 to 2025/26. Lower is better for log loss, Brier and RPS.

| Model | log loss | brier | rps | accuracy |
|---|---|---|---|---|
| Base rates (training-set outcome frequencies) | 1.0697 | 0.6469 | 0.2296 | 44.5% |
| Logistic regression (baseline) | 0.9852 | 0.5859 | 0.2003 | 52.9% |
| Random Forest (raw) | 0.9869 | 0.5874 | 0.2010 | 52.7% |
| Random Forest + Platt calibration | 0.9888 | 0.5888 | 0.2016 | 52.2% |
| XGBoost (raw) | 0.9881 | 0.5877 | 0.2011 | 52.6% |
| XGBoost + Platt calibration | 0.9900 | 0.5894 | 0.2018 | 52.5% |
| Dixon-Coles (weekly refit) | 0.9829 | 0.5849 | 0.2001 | 52.6% |
| Ensemble: LR + RF + XGB (calibrated) | 0.9850 | 0.5862 | 0.2005 | 52.9% |
| **Served ensemble** (LR + RF + XGB + structural model) | 0.9819 | 0.5841 | 0.1996 | 53.0% |
| Bookmaker, Bet365 pre-match (de-margined) | 0.9681 | 0.5746 | 0.1953 | 54.0% |
| Bookmaker closing line (de-margined) | 0.9640 | 0.5719 | 0.1941 | 54.2% |

## E0

| Model | log loss | brier | rps | accuracy |
|---|---|---|---|---|
| Base rates (training-set outcome frequencies) | 1.0681 | 0.6465 | 0.2346 | 43.9% |
| Logistic regression (baseline) | 0.9796 | 0.5816 | 0.2024 | 53.5% |
| Random Forest (raw) | 0.9840 | 0.5847 | 0.2038 | 53.0% |
| Random Forest + Platt calibration | 0.9849 | 0.5856 | 0.2043 | 52.5% |
| XGBoost (raw) | 0.9866 | 0.5857 | 0.2042 | 53.2% |
| XGBoost + Platt calibration | 0.9866 | 0.5864 | 0.2046 | 53.3% |
| Dixon-Coles (weekly refit) | 0.9725 | 0.5772 | 0.2010 | 53.7% |
| Ensemble: LR + RF + XGB (calibrated) | 0.9804 | 0.5825 | 0.2029 | 53.4% |
| **Served ensemble** (LR + RF + XGB + structural model) | 0.9752 | 0.5791 | 0.2015 | 53.8% |
| Bookmaker, Bet365 pre-match (de-margined) | 0.9594 | 0.5683 | 0.1966 | 55.0% |
| Bookmaker closing line (de-margined) | 0.9548 | 0.5654 | 0.1953 | 55.0% |

## SP1

| Model | log loss | brier | rps | accuracy |
|---|---|---|---|---|
| Base rates (training-set outcome frequencies) | 1.0714 | 0.6473 | 0.2247 | 45.0% |
| Logistic regression (baseline) | 0.9907 | 0.5903 | 0.1982 | 52.3% |
| Random Forest (raw) | 0.9899 | 0.5901 | 0.1982 | 52.4% |
| Random Forest + Platt calibration | 0.9928 | 0.5920 | 0.1989 | 51.9% |
| XGBoost (raw) | 0.9896 | 0.5897 | 0.1979 | 52.1% |
| XGBoost + Platt calibration | 0.9934 | 0.5925 | 0.1989 | 51.6% |
| Dixon-Coles (weekly refit) | 0.9932 | 0.5925 | 0.1992 | 51.6% |
| Ensemble: LR + RF + XGB (calibrated) | 0.9896 | 0.5899 | 0.1980 | 52.4% |
| **Served ensemble** (LR + RF + XGB + structural model) | 0.9886 | 0.5892 | 0.1978 | 52.1% |
| Bookmaker, Bet365 pre-match (de-margined) | 0.9768 | 0.5809 | 0.1940 | 53.1% |
| Bookmaker closing line (de-margined) | 0.9731 | 0.5785 | 0.1930 | 53.5% |

## Paired bootstrap, RPS

| Comparison (a - b) | Mean difference | 95% CI | Matches |
|---|---|---|---|
| ensemble_full - logistic | -0.0007 | [-0.0013, +0.0000] | 6080 |
| ensemble_full - market_close | +0.0055 | [+0.0042, +0.0069] | 6080 |

## Paired bootstrap, log loss (negative = first model better)

| Comparison (a - b) | Mean difference | 95% CI | Matches |
|---|---|---|---|
| ensemble_full - logistic | -0.0033 | [-0.0058, -0.0008] | 6080 |
| ensemble_full - base_rates | -0.0879 | [-0.0970, -0.0789] | 6080 |
| ensemble_full - market_open | +0.0138 | [+0.0099, +0.0177] | 6080 |
| ensemble_full - market_close | +0.0179 | [+0.0138, +0.0222] | 6080 |
| xgboost_calibrated - logistic | +0.0048 | [+0.0011, +0.0085] | 6080 |
| random_forest_calibrated - logistic | +0.0037 | [-0.0002, +0.0075] | 6080 |
| dixon_coles - logistic | -0.0023 | [-0.0069, +0.0022] | 6080 |

## Log loss by season

| Season | logistic | ensemble_full | dixon_coles | market_close |
|---|---|---|---|---|
| 2018 | 0.9538 | 0.9556 | 0.9587 | 0.9462 |
| 2019 | 0.9937 | 0.9855 | 0.9871 | 0.9743 |
| 2020 | 1.0239 | 1.0137 | 1.0095 | 0.9883 |
| 2021 | 0.9938 | 0.9816 | 0.9815 | 0.9627 |
| 2022 | 0.9788 | 0.9871 | 0.9989 | 0.9690 |
| 2023 | 0.9474 | 0.9474 | 0.9447 | 0.9252 |
| 2024 | 0.9808 | 0.9787 | 0.9789 | 0.9564 |
| 2025 | 1.0092 | 1.0053 | 1.0037 | 0.9895 |
