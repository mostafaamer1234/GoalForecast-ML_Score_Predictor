"""Central configuration: paths, leagues, seasons and data-source URLs.

Everything that a reviewer might want to change lives here, so that the
pipeline code never hard-codes a path or a season.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# joblib cannot always detect physical cores in sandboxes/containers; avoid a noisy warning.
os.environ.setdefault("LOKY_MAX_CPU_COUNT", str(os.cpu_count() or 1))


def _path_from_env(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


# Raw downloads and processed tables. Not committed (see .gitignore).
DATA_DIR = _path_from_env("GOALFORECAST_DATA_DIR", REPO_ROOT / "data")
# Trained model artifacts (the model registry). Not committed.
MODEL_DIR = _path_from_env("GOALFORECAST_MODEL_DIR", REPO_ROOT / "models")
# Backtest summaries and figures. Small, committed as evidence for RESULTS.md.
REPORT_DIR = _path_from_env("GOALFORECAST_REPORT_DIR", REPO_ROOT / "reports")

# When set, the data layer never touches the network and only reads the cache.
OFFLINE = os.environ.get("GOALFORECAST_OFFLINE", "0") == "1"


@dataclass(frozen=True)
class League:
    code: str  # football-data.co.uk division code
    name: str
    aliases: tuple[str, ...]


SOCCER_LEAGUES: dict[str, League] = {
    "E0": League("E0", "Premier League", ("epl", "premier league", "premierleague", "pl", "e0")),
    "SP1": League("SP1", "La Liga", ("laliga", "la liga", "sp1", "liga")),
}

# football-data.co.uk season codes are "1011" for 2010/11. We store the start year (2010).
SOCCER_FIRST_SEASON = 2010
SOCCER_BACKTEST_SEASONS = list(range(2018, 2026))  # 2018/19 ... 2025/26, all complete

FOOTBALL_DATA_RESULTS_URL = "https://www.football-data.co.uk/mmz4281/{code}/{league}.csv"
FOOTBALL_DATA_FIXTURES_URL = "https://www.football-data.co.uk/fixtures.csv"

NFL_GAMES_URL = "https://github.com/nflverse/nfldata/raw/master/data/games.csv"
NFL_FIRST_SEASON = 1999
NFL_BURN_IN_SEASONS = 3  # Elo needs a few seasons to converge before rows are used for training
NFL_BACKTEST_SEASONS = list(range(2012, 2026))  # 2012 ... 2025 regular season + playoffs

# How long a cached file for a season that may still change (the current one) stays fresh.
CURRENT_DATA_MAX_AGE_HOURS = 6.0

RANDOM_STATE = 42
