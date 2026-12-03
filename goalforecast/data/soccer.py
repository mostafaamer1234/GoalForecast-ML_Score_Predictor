"""Soccer results, odds and fixtures from football-data.co.uk (free, no key).

The raw files differ between seasons (bookmakers come and go, 2-digit vs
4-digit years, a ``Time`` column from 2019/20, xG from 2026/27), so this module
maps every file onto one canonical, validated table:

    match_id, league, season, date, home_team, away_team, home_goals, away_goals,
    result (H/D/A), home_sot, away_sot (shots on target),
    odds_open_{home,draw,away}   Bet365 pre-match prices (published ~2 days before)
    odds_close_{home,draw,away}  closing prices: Pinnacle, else market average, else Bet365
    odds_close_source

Odds are carried only for *evaluation* (the market baseline). They are never
used as model features; a test enforces that.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from goalforecast import config
from goalforecast.data.download import DownloadError, fetch
from goalforecast.data.schema import Column, TableSchema

log = logging.getLogger(__name__)

RAW_DIR_NAME = "raw/football-data"

MATCH_SCHEMA = TableSchema(
    name="soccer_matches",
    columns=(
        Column("match_id", "str"),
        Column("league", "str", allowed=tuple(config.SOCCER_LEAGUES)),
        Column("season", "int", min=1990, max=2100),
        Column("date", "datetime"),
        Column("home_team", "str"),
        Column("away_team", "str"),
        Column("home_goals", "int", min=0, max=15),
        Column("away_goals", "int", min=0, max=15),
        Column("result", "str", allowed=("H", "D", "A")),
        Column("home_sot", "float", nullable=True, min=0, max=60),
        Column("away_sot", "float", nullable=True, min=0, max=60),
        Column("odds_open_home", "float", nullable=True, min=1.0),
        Column("odds_open_draw", "float", nullable=True, min=1.0),
        Column("odds_open_away", "float", nullable=True, min=1.0),
        Column("odds_close_home", "float", nullable=True, min=1.0),
        Column("odds_close_draw", "float", nullable=True, min=1.0),
        Column("odds_close_away", "float", nullable=True, min=1.0),
    ),
    unique=("league", "date", "home_team", "away_team"),
)

# Closing-odds columns in order of preference. Pinnacle is the sharpest book; it
# stopped appearing mid 2025/26, after which the market average is used.
CLOSE_SOURCES = [("PSC", "Pinnacle closing"), ("AvgC", "Market average closing"), ("B365C", "Bet365 closing")]


def season_code(start_year: int) -> str:
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def current_season(today: date | None = None) -> int:
    today = today or date.today()
    return today.year if today.month >= 7 else today.year - 1


def raw_dir(data_dir: Path | None = None) -> Path:
    return (data_dir or config.DATA_DIR) / RAW_DIR_NAME


def _season_max_age(path: Path, season: int, today: date) -> float | None:
    """Completed seasons are immutable once fetched after the season ended."""
    if season >= current_season(today):
        return config.CURRENT_DATA_MAX_AGE_HOURS
    if path.exists():
        fetched = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).date()
        if fetched >= date(season + 1, 7, 1):
            return None
    return 0.0  # force one refresh of a file cached before its season finished


def download_soccer(
    leagues: list[str] | None = None,
    seasons: list[int] | None = None,
    data_dir: Path | None = None,
    today: date | None = None,
) -> list[Path]:
    today = today or date.today()
    leagues = leagues or list(config.SOCCER_LEAGUES)
    seasons = seasons or list(range(config.SOCCER_FIRST_SEASON, current_season(today) + 1))
    paths = []
    for league in leagues:
        for season in seasons:
            dest = raw_dir(data_dir) / f"{league}_{season_code(season)}.csv"
            url = config.FOOTBALL_DATA_RESULTS_URL.format(code=season_code(season), league=league)
            try:
                paths.append(fetch(url, dest, max_age_hours=_season_max_age(dest, season, today)))
            except DownloadError as err:
                if season == current_season(today):
                    log.warning("Current season file not available yet: %s", err)
                else:
                    raise
    return paths


def _parse_dates(s: pd.Series) -> pd.Series:
    four = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
    two = pd.to_datetime(s, format="%d/%m/%y", errors="coerce")
    return four.fillna(two)


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return pd.to_numeric(df[col], errors="coerce")


def parse_results_file(path: Path, league: str, season: int) -> pd.DataFrame:
    raw = pd.read_csv(path, encoding="utf-8-sig", encoding_errors="replace", on_bad_lines="skip")
    raw = raw.dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"])
    out = pd.DataFrame(
        {
            "league": league,
            "season": season,
            "date": _parse_dates(raw["Date"]),
            "home_team": raw["HomeTeam"].astype(str).str.strip(),
            "away_team": raw["AwayTeam"].astype(str).str.strip(),
            "home_goals": _num(raw, "FTHG"),
            "away_goals": _num(raw, "FTAG"),
            "result": raw["FTR"].astype(str).str.strip(),
            "home_sot": _num(raw, "HST"),
            "away_sot": _num(raw, "AST"),
            "odds_open_home": _num(raw, "B365H"),
            "odds_open_draw": _num(raw, "B365D"),
            "odds_open_away": _num(raw, "B365A"),
        }
    )
    close = np.full((len(raw), 3), np.nan)
    source = np.array([None] * len(raw), dtype=object)
    for prefix, label in CLOSE_SOURCES:
        cand = np.column_stack([_num(raw, f"{prefix}{s}").to_numpy() for s in "HDA"])
        use = np.isnan(close).any(axis=1) & ~np.isnan(cand).any(axis=1)
        close[use] = cand[use]
        source[use] = label
    out["odds_close_home"], out["odds_close_draw"], out["odds_close_away"] = close.T
    out["odds_close_source"] = source
    return out


def load_soccer(
    leagues: list[str] | None = None,
    seasons: list[int] | None = None,
    data_dir: Path | None = None,
    download: bool = True,
) -> pd.DataFrame:
    """Load, normalise and validate all cached results files, sorted by date."""
    leagues = leagues or list(config.SOCCER_LEAGUES)
    if download:
        download_soccer(leagues, seasons, data_dir)
    frames = []
    for path in sorted(raw_dir(data_dir).glob("*_*.csv")):
        league, code = path.stem.split("_")
        if league not in leagues:
            continue
        season = 2000 + int(code[:2]) if int(code[:2]) < 90 else 1900 + int(code[:2])
        if seasons and season not in seasons:
            continue
        frames.append(parse_results_file(path, league, season))
    if not frames:
        raise FileNotFoundError(f"No soccer files in {raw_dir(data_dir)}; run `python -m goalforecast download`")
    df = pd.concat(frames, ignore_index=True)
    for c in ("home_goals", "away_goals"):
        df[c] = df[c].astype(int)
    df = df.sort_values(["date", "league", "home_team"], kind="stable").reset_index(drop=True)
    df.insert(
        0,
        "match_id",
        df["league"] + "_" + df["date"].dt.strftime("%Y%m%d") + "_" + df["home_team"] + "_" + df["away_team"],
    )
    return MATCH_SCHEMA.validate(df)


def load_soccer_fixtures(
    leagues: list[str] | None = None, data_dir: Path | None = None, download: bool = True
) -> pd.DataFrame:
    """Upcoming fixtures (with pre-match odds) from football-data.co.uk/fixtures.csv."""
    leagues = leagues or list(config.SOCCER_LEAGUES)
    dest = raw_dir(data_dir) / "fixtures.csv"
    if download:
        fetch(config.FOOTBALL_DATA_FIXTURES_URL, dest, max_age_hours=config.CURRENT_DATA_MAX_AGE_HOURS)
    raw = pd.read_csv(dest, encoding="utf-8-sig", encoding_errors="replace", on_bad_lines="skip")
    raw = raw[raw["Div"].isin(leagues)]
    time_col = raw["Time"] if "Time" in raw.columns else pd.Series("15:00", index=raw.index)
    out = pd.DataFrame(
        {
            "league": raw["Div"],
            "date": _parse_dates(raw["Date"]),
            "time": time_col.fillna("15:00").astype(str),
            "home_team": raw["HomeTeam"].astype(str).str.strip(),
            "away_team": raw["AwayTeam"].astype(str).str.strip(),
            "odds_home": _num(raw, "AvgH").fillna(_num(raw, "B365H")),
            "odds_draw": _num(raw, "AvgD").fillna(_num(raw, "B365D")),
            "odds_away": _num(raw, "AvgA").fillna(_num(raw, "B365A")),
        }
    )
    return out.dropna(subset=["date"]).sort_values(["date", "time"]).reset_index(drop=True)
