"""Shared fixtures.

Unit, leakage and API tests run on small SYNTHETIC leagues generated here, so
the suite is fast and needs no network. These synthetic tables are test
fixtures only; no reported metric is computed on them.
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pytest


def make_soccer_league(league: str = "E0", n_teams: int = 10, seasons=(2018, 2019, 2020, 2021), seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    teams = [f"{league}_team_{i}" for i in range(n_teams)]
    strength = dict(zip(teams, np.linspace(-0.4, 0.4, n_teams)))
    rows = []
    for season in seasons:
        fixtures = list(itertools.permutations(teams, 2))
        rng.shuffle(fixtures)
        start = pd.Timestamp(f"{season}-08-10")
        per_day = n_teams // 2
        for k, (h, a) in enumerate(fixtures):
            date = start + pd.Timedelta(days=7 * (k // per_day))
            lam = np.exp(0.25 + 0.15 + strength[h] - strength[a])
            mu = np.exp(0.25 + strength[a] - strength[h])
            hg, ag = int(rng.poisson(lam)), int(rng.poisson(mu))
            odds = 1 / np.array([0.45, 0.27, 0.28]) / 1.05
            rows.append(
                {
                    "league": league, "season": season, "date": date, "home_team": h, "away_team": a,
                    "home_goals": hg, "away_goals": ag, "result": "H" if hg > ag else "D" if hg == ag else "A",
                    "home_sot": float(hg * 2 + rng.integers(0, 4)), "away_sot": float(ag * 2 + rng.integers(0, 4)),
                    "odds_open_home": odds[0], "odds_open_draw": odds[1], "odds_open_away": odds[2],
                    "odds_close_home": odds[0], "odds_close_draw": odds[1], "odds_close_away": odds[2],
                    "odds_close_source": "synthetic",
                }
            )
    df = pd.DataFrame(rows).sort_values(["date", "home_team"], kind="stable").reset_index(drop=True)
    df.insert(0, "match_id", df["league"] + "_" + df["date"].dt.strftime("%Y%m%d") + "_" + df["home_team"] + "_" + df["away_team"])
    return df


def make_nfl_league(n_teams: int = 8, seasons=(2017, 2018, 2019, 2020, 2021, 2022, 2023), seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    codes = ["BUF", "MIA", "NE", "NYJ", "KC", "DEN", "LV", "LAC"][:n_teams]
    strength = dict(zip(codes, np.linspace(-6, 6, n_teams)))
    rows = []
    for season in seasons:
        fixtures = list(itertools.permutations(codes, 2))
        rng.shuffle(fixtures)
        start = pd.Timestamp(f"{season}-09-08")
        per_week = n_teams // 2
        for k, (h, a) in enumerate(fixtures):
            week = k // per_week + 1
            margin = 2.0 + strength[h] - strength[a] + rng.normal(0, 13)
            total = 44 + rng.normal(0, 12)
            hs = max(0, int(round((total + margin) / 2)))
            as_ = max(0, int(round((total - margin) / 2)))
            rows.append(
                {
                    "game_id": f"{season}_{week:02d}_{a}_{h}", "season": season, "week": week, "game_type": "REG",
                    "date": start + pd.Timedelta(days=7 * (week - 1)), "gametime": "13:00",
                    "home_team": h, "away_team": a, "home_score": hs, "away_score": as_,
                    "neutral": False, "div_game": True, "playoff": False, "roof": "outdoors",
                    "home_moneyline": -150.0, "away_moneyline": 130.0, "spread_line": 3.0, "total_line": 44.0,
                    "stadium": "Synthetic Field",
                }
            )
    return pd.DataFrame(rows).sort_values(["date", "game_id"], kind="stable").reset_index(drop=True)


@pytest.fixture(scope="session")
def soccer_matches() -> pd.DataFrame:
    return pd.concat(
        [make_soccer_league("E0", seed=1), make_soccer_league("SP1", seed=2)], ignore_index=True
    ).sort_values(["date", "league", "home_team"], kind="stable").reset_index(drop=True)


@pytest.fixture(scope="session")
def nfl_games() -> pd.DataFrame:
    return make_nfl_league()
