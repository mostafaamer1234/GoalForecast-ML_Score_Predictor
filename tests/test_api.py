"""API contract tests against a registry built from synthetic fixtures (no network)."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from goalforecast.api.app import create_app
from goalforecast.registry import ModelRegistry
from goalforecast.training import build_nfl_artifact, build_soccer_artifact


class FakeProvider:
    def __init__(self, soccer: pd.DataFrame, nfl: pd.DataFrame) -> None:
        self.soccer, self.nfl = soccer, nfl
        self.calls = 0

    def soccer_results(self) -> pd.DataFrame:
        self.calls += 1
        return self.soccer

    def soccer_fixtures(self) -> pd.DataFrame:
        self.calls += 1
        return pd.DataFrame(
            {
                "league": ["E0", "SP1"],
                "date": [pd.Timestamp("2099-01-01"), pd.Timestamp("2099-01-02")],
                "time": ["15:00", "20:00"],
                "home_team": ["E0_team_9", "SP1_team_1"],
                "away_team": ["E0_team_0", "SP1_team_2"],
                "odds_home": [1.5, 2.5], "odds_draw": [4.0, 3.3], "odds_away": [6.5, 2.9],
            }
        )

    def nfl_schedule(self) -> pd.DataFrame:
        self.calls += 1
        upcoming = self.nfl.tail(2).copy()
        upcoming["date"] = pd.Timestamp("2099-09-10")
        upcoming["game_id"] = ["2099_01_A", "2099_01_B"]
        upcoming[["home_score", "away_score"]] = float("nan")
        return pd.concat([self.nfl.astype({"home_score": float, "away_score": float}), upcoming], ignore_index=True)


@pytest.fixture(scope="module")
def registry(tmp_path_factory, soccer_matches, nfl_games) -> ModelRegistry:
    reg = ModelRegistry(tmp_path_factory.mktemp("registry"))
    reg.save("soccer", *build_soccer_artifact(soccer_matches))
    reg.save("nfl", *build_nfl_artifact(nfl_games))
    return reg


@pytest.fixture(scope="module")
def client(registry, soccer_matches, nfl_games):
    app = create_app(registry=registry, provider=FakeProvider(soccer_matches, nfl_games), live_data=True)
    with TestClient(app) as c:
        yield c


def test_health_reports_both_models(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["models"]["soccer"].startswith("soccer-")
    assert body["models"]["nfl"].startswith("nfl-")


def test_predict_soccer_contract(client):
    r = client.post("/predict/soccer", json={"league": "E0", "home_team": "E0_team_9", "away_team": "E0_team_0"})
    assert r.status_code == 200, r.text
    body = r.json()
    p = body["probabilities"]
    assert p["home_win"] + p["draw"] + p["away_win"] == pytest.approx(1.0)
    assert p["home_win"] > p["away_win"]  # strongest synthetic team at home vs the weakest
    assert body["suggested"] == "home"
    assert {"logistic", "random_forest_calibrated", "xgboost_calibrated", "dixon_coles", "ensemble"} <= set(body["model_breakdown"])
    assert len(body["top_scorelines"]) == 5
    assert body["expected_goals"]["home"] > body["expected_goals"]["away"]


def test_league_aliases_and_validation(client):
    ok = client.post("/predict/soccer", json={"league": "LaLiga", "home_team": "SP1_team_1", "away_team": "SP1_team_2"})
    assert ok.status_code == 200 and ok.json()["league"] == "SP1"
    bad_league = client.post("/predict/soccer", json={"league": "Bundesliga", "home_team": "a", "away_team": "b"})
    assert bad_league.status_code == 422
    empty = client.post("/predict/soccer", json={"home_team": "  ", "away_team": "E0_team_1"})
    assert empty.status_code == 422
    same = client.post("/predict/soccer", json={"home_team": "E0_team_1", "away_team": "E0_team_1"})
    assert same.status_code == 422


def test_unknown_team_is_404_with_suggestions(client):
    r = client.post("/predict/soccer", json={"home_team": "E0_team_99", "away_team": "E0_team_1"})
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert detail["error"] == "unknown_team"
    assert detail["suggestions"]


def test_predict_nfl_contract_and_names(client):
    r = client.post("/predict/nfl", json={"home_team": "Los Angeles Chargers", "away_team": "BUF"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["home_code"] == "LAC" and body["away_team"] == "Buffalo Bills"
    assert body["probabilities"]["home_win"] + body["probabilities"]["away_win"] == pytest.approx(1.0)
    assert body["probabilities"]["draw"] == 0.0
    lo, hi = body["intervals_80"]["home"]
    assert lo <= hi
    assert "margin_normal" in body["model_breakdown"]


def test_legacy_predict_routes_nfl_to_nfl_model(client):
    """The v1 bug: NFL games went to the soccer model. Now league=NFL must hit the NFL model."""
    r = client.post("/predict", json={"home_team": "Kansas City Chiefs", "away_team": "Denver Broncos", "league": "NFL"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sport"] == "nfl"
    assert body["model_version"].startswith("nfl-")
    assert body["probs"]["draw"] == 0.0
    soccer = client.post("/predict", json={"home_team": "E0_team_3", "away_team": "E0_team_4", "league": "EPL"})
    assert soccer.json()["sport"] == "soccer"
    assert soccer.json()["model_version"].startswith("soccer-")


def test_prediction_cache_hits(client):
    payload = {"home_team": "E0_team_2", "away_team": "E0_team_5", "date": "2030-01-01"}
    before = client.get("/health").json()["cache"]["predictions_soccer"]["hits"]
    a = client.post("/predict/soccer", json=payload).json()
    b = client.post("/predict/soccer", json=payload).json()
    assert a == b
    assert client.get("/health").json()["cache"]["predictions_soccer"]["hits"] == before + 1


def test_data_views(client):
    fx = client.get("/fixtures").json()["response"]
    upcoming = [f for f in fx if f["fixture"]["status"] == "NS"]
    finished = [f for f in fx if f["fixture"]["status"] == "FT"]
    assert upcoming[0]["teams"]["home"]["name"] == "E0_team_9"
    assert sum(upcoming[0]["market"].values()) == pytest.approx(1.0)
    assert finished and "goals" in finished[0]
    table = client.get("/table").json()["table"]
    assert len(table) == 10 and table[0]["pos"] == 1
    assert table[0]["points"] >= table[-1]["points"]
    assert all(len(r["form"]) <= 5 for r in table)
    assert client.get("/laliga_fixtures").json()["response"][0]["teams"]["home"]["name"] == "SP1_team_1"
    standings = client.get("/nfl/standings").json()["standings"]
    assert {c["conference"] for c in standings} == {"AFC", "NFC"}
    nfl_fx = client.get("/nfl/fixtures").json()["response"]
    assert len(nfl_fx) == 2 and nfl_fx[0]["teams"]["home"]["name"]
    assert client.get("/top_scorers").json()["scorers"] == []


def test_models_endpoint_lists_registry(client):
    body = client.get("/models").json()
    assert set(body["loaded"]) == {"soccer", "nfl"}
    assert any(m["is_latest"] for m in body["registry"])


def test_missing_model_returns_503(tmp_path):
    app = create_app(registry=ModelRegistry(tmp_path), provider=None, live_data=False)
    with TestClient(app) as c:
        assert c.get("/health").json()["status"] == "degraded"
        r = c.post("/predict/nfl", json={"home_team": "KC", "away_team": "BUF"})
        assert r.status_code == 503


def test_state_refresh_replays_new_results(registry, soccer_matches, nfl_games):
    """Serving state trained on fewer matches catches up from live data without retraining."""
    reg = ModelRegistry(registry.root.parent / "partial")
    early = soccer_matches[soccer_matches["date"] < soccer_matches["date"].max() - pd.Timedelta(days=30)]
    reg.save("soccer", *build_soccer_artifact(early))
    app = create_app(registry=reg, provider=FakeProvider(soccer_matches, nfl_games), live_data=True)
    with TestClient(app) as c:
        state_as_of = c.get("/health").json()["state_as_of"]["soccer"]
        assert state_as_of == str(soccer_matches["date"].max().date())
        assert date.fromisoformat(state_as_of) > early["date"].max().date()
