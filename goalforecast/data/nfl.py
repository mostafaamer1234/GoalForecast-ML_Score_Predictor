"""NFL schedules, scores and closing lines from nflverse (free, no key).

Source: https://github.com/nflverse/nfldata (``data/games.csv``), one row per game
since 1999 including future games of the current season, Vegas closing spread,
total and moneylines.

Relocated franchises are mapped to their current code (OAK->LV, SD->LAC,
STL->LA) so that ratings carry across a move. Lines are kept for evaluation
only (the market baseline) and are never model features.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from goalforecast import config
from goalforecast.data.download import fetch
from goalforecast.data.schema import Column, TableSchema

RAW_DIR_NAME = "raw/nflverse"

FRANCHISE = {"OAK": "LV", "SD": "LAC", "STL": "LA"}

TEAM_NAMES = {
    "ARI": "Arizona Cardinals", "ATL": "Atlanta Falcons", "BAL": "Baltimore Ravens",
    "BUF": "Buffalo Bills", "CAR": "Carolina Panthers", "CHI": "Chicago Bears",
    "CIN": "Cincinnati Bengals", "CLE": "Cleveland Browns", "DAL": "Dallas Cowboys",
    "DEN": "Denver Broncos", "DET": "Detroit Lions", "GB": "Green Bay Packers",
    "HOU": "Houston Texans", "IND": "Indianapolis Colts", "JAX": "Jacksonville Jaguars",
    "KC": "Kansas City Chiefs", "LV": "Las Vegas Raiders", "LAC": "Los Angeles Chargers",
    "LA": "Los Angeles Rams", "MIA": "Miami Dolphins", "MIN": "Minnesota Vikings",
    "NE": "New England Patriots", "NO": "New Orleans Saints", "NYG": "New York Giants",
    "NYJ": "New York Jets", "PHI": "Philadelphia Eagles", "PIT": "Pittsburgh Steelers",
    "SF": "San Francisco 49ers", "SEA": "Seattle Seahawks", "TB": "Tampa Bay Buccaneers",
    "TEN": "Tennessee Titans", "WAS": "Washington Commanders",
}

# Conference and division, used for standings only.
DIVISIONS = {
    "AFC East": ["BUF", "MIA", "NE", "NYJ"], "AFC North": ["BAL", "CIN", "CLE", "PIT"],
    "AFC South": ["HOU", "IND", "JAX", "TEN"], "AFC West": ["DEN", "KC", "LV", "LAC"],
    "NFC East": ["DAL", "NYG", "PHI", "WAS"], "NFC North": ["CHI", "DET", "GB", "MIN"],
    "NFC South": ["ATL", "CAR", "NO", "TB"], "NFC West": ["ARI", "LA", "SF", "SEA"],
}

GAME_SCHEMA = TableSchema(
    name="nfl_games",
    columns=(
        Column("game_id", "str"),
        Column("season", "int", min=1999, max=2100),
        Column("week", "int", min=1, max=25),
        Column("game_type", "str", allowed=("REG", "WC", "DIV", "CON", "SB")),
        Column("date", "datetime"),
        Column("home_team", "str", allowed=tuple(TEAM_NAMES)),
        Column("away_team", "str", allowed=tuple(TEAM_NAMES)),
        Column("home_score", "float", nullable=True, min=0, max=80),
        Column("away_score", "float", nullable=True, min=0, max=80),
        Column("neutral", "bool"),
        Column("div_game", "bool"),
        Column("playoff", "bool"),
        Column("home_moneyline", "float", nullable=True),
        Column("away_moneyline", "float", nullable=True),
        Column("spread_line", "float", nullable=True, min=-30, max=30),
        Column("total_line", "float", nullable=True, min=20, max=70),
    ),
    unique=("game_id",),
)


def raw_path(data_dir: Path | None = None) -> Path:
    return (data_dir or config.DATA_DIR) / RAW_DIR_NAME / "games.csv"


def download_nfl(data_dir: Path | None = None) -> Path:
    return fetch(config.NFL_GAMES_URL, raw_path(data_dir), max_age_hours=config.CURRENT_DATA_MAX_AGE_HOURS)


def load_nfl_schedule(data_dir: Path | None = None, download: bool = True) -> pd.DataFrame:
    """All games (played and scheduled), canonical and validated, sorted by kickoff."""
    path = download_nfl(data_dir) if download else raw_path(data_dir)
    if not path.exists():
        raise FileNotFoundError(f"{path} missing; run `python -m goalforecast download`")
    raw = pd.read_csv(path)
    df = pd.DataFrame(
        {
            "game_id": raw["game_id"].astype(str),
            "season": raw["season"].astype(int),
            "week": raw["week"].astype(int),
            "game_type": raw["game_type"].astype(str),
            "date": pd.to_datetime(raw["gameday"]),
            "gametime": raw["gametime"].fillna("13:00").astype(str),
            "home_team": raw["home_team"].replace(FRANCHISE),
            "away_team": raw["away_team"].replace(FRANCHISE),
            "home_score": pd.to_numeric(raw["home_score"], errors="coerce"),
            "away_score": pd.to_numeric(raw["away_score"], errors="coerce"),
            "neutral": raw["location"].eq("Neutral"),
            "div_game": raw["div_game"].fillna(0).astype(bool),
            "playoff": raw["game_type"].ne("REG"),
            "roof": raw["roof"].fillna("outdoors").astype(str),
            "home_moneyline": pd.to_numeric(raw["home_moneyline"], errors="coerce"),
            "away_moneyline": pd.to_numeric(raw["away_moneyline"], errors="coerce"),
            "spread_line": pd.to_numeric(raw["spread_line"], errors="coerce"),
            "total_line": pd.to_numeric(raw["total_line"], errors="coerce"),
            "stadium": raw["stadium"].fillna("").astype(str),
        }
    )
    df = df.sort_values(["date", "gametime", "game_id"], kind="stable").reset_index(drop=True)
    return GAME_SCHEMA.validate(df)


def split_played(schedule: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    played = schedule.dropna(subset=["home_score", "away_score"]).copy()
    played["home_score"] = played["home_score"].astype(int)
    played["away_score"] = played["away_score"].astype(int)
    upcoming = schedule[schedule["home_score"].isna()].copy()
    return played.reset_index(drop=True), upcoming.reset_index(drop=True)


def load_nfl(data_dir: Path | None = None, download: bool = True) -> pd.DataFrame:
    """Completed games only."""
    return split_played(load_nfl_schedule(data_dir, download))[0]
