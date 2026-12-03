"""Turn canonical data tables into the JSON shapes the React pages render.

The pages were written against ``{"response": [{"fixture": ..., "teams": ...}]}``
(API-Football style) and ``{"table": [...]}``; we keep those shapes so the
frontend changes stay small, but every number now comes from real data.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from goalforecast.data.nfl import DIVISIONS, TEAM_NAMES
from goalforecast.evaluation.market import implied_from_decimal, implied_from_moneylines


def _iso(d: pd.Timestamp, time: str | None) -> str:
    t = time if isinstance(time, str) and len(time) >= 4 else "15:00"
    return f"{pd.Timestamp(d).date().isoformat()}T{t}:00"


def soccer_upcoming(fixtures: pd.DataFrame, league: str, today: date | None = None) -> list[dict]:
    today = pd.Timestamp(today or date.today())
    fx = fixtures[(fixtures["league"] == league) & (fixtures["date"] >= today)]
    out = []
    for r in fx.itertuples():
        market = implied_from_decimal(np.array([[r.odds_home, r.odds_draw, r.odds_away]]))[0]
        out.append(
            {
                "fixture": {
                    "id": f"{league}_{r.date:%Y%m%d}_{r.home_team}_{r.away_team}",
                    "date": _iso(r.date, r.time),
                    "venue": {"name": ""},
                    "status": "NS",
                },
                "teams": {"home": {"name": r.home_team}, "away": {"name": r.away_team}},
                "market": None if np.isnan(market).any() else {
                    "home_win": float(market[0]), "draw": float(market[1]), "away_win": float(market[2])
                },
            }
        )
    return out


def soccer_recent(results: pd.DataFrame, league: str, n: int = 10) -> list[dict]:
    recent = results[results["league"] == league].sort_values("date").tail(n).iloc[::-1]
    return [
        {
            "fixture": {"id": r.match_id, "date": _iso(r.date, None), "status": "FT"},
            "teams": {"home": {"name": r.home_team}, "away": {"name": r.away_team}},
            "goals": {"home": int(r.home_goals), "away": int(r.away_goals)},
        }
        for r in recent.itertuples()
    ]


def soccer_table(results: pd.DataFrame, league: str, season: int | None = None) -> list[dict]:
    lg = results[results["league"] == league]
    if lg.empty:
        return []
    season = season if season is not None else int(lg["season"].max())
    lg = lg[lg["season"] == season].sort_values("date")
    rows: dict[str, dict] = {}
    for m in lg.itertuples():
        for team, gf, ga in ((m.home_team, m.home_goals, m.away_goals), (m.away_team, m.away_goals, m.home_goals)):
            r = rows.setdefault(team, {"team": team, "played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "form": []})
            r["played"] += 1
            r["gf"] += int(gf)
            r["ga"] += int(ga)
            res = "W" if gf > ga else "D" if gf == ga else "L"
            r[{"W": "won", "D": "drawn", "L": "lost"}[res]] += 1
            r["form"] = (r["form"] + [res])[-5:]
    table = []
    for r in rows.values():
        r["gd"] = r["gf"] - r["ga"]
        r["points"] = 3 * r["won"] + r["drawn"]
        table.append(r)
    table.sort(key=lambda r: (-r["points"], -r["gd"], -r["gf"], r["team"]))
    for i, r in enumerate(table, start=1):
        r["pos"] = i
    return table


def nfl_upcoming(schedule: pd.DataFrame, today: date | None = None, limit: int = 32) -> list[dict]:
    today = pd.Timestamp(today or date.today())
    up = schedule[schedule["home_score"].isna() & (schedule["date"] >= today)].head(limit)
    out = []
    for g in up.itertuples():
        p_home = None
        if not (np.isnan(g.home_moneyline) or np.isnan(g.away_moneyline)):
            p_home = float(implied_from_moneylines(np.array([g.home_moneyline]), np.array([g.away_moneyline]))[0])
        out.append(
            {
                "fixture": {"id": g.game_id, "date": _iso(g.date, g.gametime), "venue": {"name": g.stadium}, "week": int(g.week)},
                "teams": {"home": {"name": TEAM_NAMES[g.home_team], "code": g.home_team},
                          "away": {"name": TEAM_NAMES[g.away_team], "code": g.away_team}},
                "neutral_site": bool(g.neutral),
                "div_game": bool(g.div_game),
                "playoff": bool(g.playoff),
                "market": {"spread_line": None if np.isnan(g.spread_line) else float(g.spread_line), "home_win": p_home},
            }
        )
    return out


def nfl_recent(played: pd.DataFrame, n: int = 10) -> list[dict]:
    recent = played.sort_values("date").tail(n).iloc[::-1]
    return [
        {
            "fixture": {"id": g.game_id, "date": _iso(g.date, g.gametime), "venue": {"name": g.stadium}, "status": "FT"},
            "teams": {"home": {"name": TEAM_NAMES[g.home_team]}, "away": {"name": TEAM_NAMES[g.away_team]}},
            "goals": {"home": int(g.home_score), "away": int(g.away_score)},
        }
        for g in recent.itertuples()
    ]


def nfl_standings(played: pd.DataFrame, season: int | None = None) -> list[dict]:
    season = season if season is not None else int(played["season"].max())
    games = played[(played["season"] == season) & (played["game_type"] == "REG")].sort_values("date")
    div_of = {t: d for d, teams in DIVISIONS.items() for t in teams}
    rec = {t: {"w": 0, "l": 0, "t": 0, "pf": 0, "pa": 0, "div": [0, 0, 0], "conf": [0, 0, 0],
               "home": [0, 0, 0], "away": [0, 0, 0], "results": []} for t in div_of}

    def add(rec3: list[int], res: str) -> None:
        rec3["WLT".index(res)] += 1

    for g in games.itertuples():
        for team, opp, pf, pa, where in ((g.home_team, g.away_team, g.home_score, g.away_score, "home"),
                                         (g.away_team, g.home_team, g.away_score, g.home_score, "away")):
            r = rec[team]
            res = "W" if pf > pa else "L" if pf < pa else "T"
            r[{"W": "w", "L": "l", "T": "t"}[res]] += 1
            r["pf"] += int(pf)
            r["pa"] += int(pa)
            add(r[where], res)
            if div_of[team] == div_of[opp]:
                add(r["div"], res)
            if div_of[team][:3] == div_of[opp][:3]:
                add(r["conf"], res)
            r["results"].append(res)

    def fmt(x: list[int]) -> str:
        return f"{x[0]}-{x[1]}" + (f"-{x[2]}" if x[2] else "")

    def streak(results: list[str]) -> str:
        if not results:
            return "-"
        last, n = results[-1], 0
        for res in reversed(results):
            if res != last:
                break
            n += 1
        return f"{last}{n}"

    out = []
    for conf in ("AFC", "NFC"):
        divisions = []
        for dname, teams in DIVISIONS.items():
            if not dname.startswith(conf):
                continue
            rows = []
            for t in teams:
                r = rec[t]
                gp = r["w"] + r["l"] + r["t"]
                pct = (r["w"] + 0.5 * r["t"]) / gp if gp else 0.0
                rows.append({
                    "team": TEAM_NAMES[t], "code": t, "w": r["w"], "l": r["l"], "t": r["t"],
                    "pct": f"{pct:.3f}".lstrip("0") if pct < 1 else "1.000",
                    "pf": r["pf"], "pa": r["pa"], "net": r["pf"] - r["pa"],
                    "div": fmt(r["div"]), "conf": fmt(r["conf"]), "home": fmt(r["home"]), "away": fmt(r["away"]),
                    "streak": streak(r["results"]), "_pct": pct,
                })
            rows.sort(key=lambda r: (-r["_pct"], -r["net"]))
            for r in rows:
                r.pop("_pct")
            divisions.append({"name": dname.split()[1], "teams": rows})
        out.append({"conference": conf, "divisions": divisions})
    return out
