"""GoalForecast: match-outcome and scoreline forecasting for soccer and the NFL.

Layers (each one only depends on the ones above it):

    config      paths, leagues, seasons, URLs
    data        download + cache + schema validation of public CSVs
    features    strictly time-ordered, stateful feature builders (train == serve)
    models      outcome classifiers, calibration, ensembles, Dixon-Coles, NFL score model
    evaluation  metrics, market baselines, walk-forward backtests
    registry    versioned model artifacts on disk
    api         FastAPI service
"""

import os as _os

# joblib cannot always detect physical cores in sandboxes/containers; avoid a noisy warning.
_os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(_os.cpu_count() or 1))

__version__ = "2.0.0"
