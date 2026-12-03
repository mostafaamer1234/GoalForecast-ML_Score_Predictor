from __future__ import annotations

import pytest

from goalforecast.registry import ModelNotFound, ModelRegistry
from goalforecast.teams import UnknownTeam, resolve_league, resolve_nfl, resolve_soccer


def test_registry_roundtrip_versions_and_promotion(tmp_path):
    reg = ModelRegistry(tmp_path)
    v1 = reg.save("soccer", {"weights": [1, 2, 3]}, {"training_data": {"rows": 3}, "state_as_of": "2025-01-01"})
    v2 = reg.save("soccer", {"weights": [4, 5, 6]}, {"training_data": {"rows": 3}, "state_as_of": "2025-02-01"}, promote=False)
    assert reg.latest_version("soccer") == v1
    artifact, meta = reg.load("soccer")
    assert artifact == {"weights": [1, 2, 3]} and meta["version"] == v1
    assert meta["libraries"]["sklearn"]
    reg.promote("soccer", v2)
    assert reg.load("soccer")[0] == {"weights": [4, 5, 6]}
    assert [m["is_latest"] for m in reg.list("soccer")].count(True) == 1


def test_registry_detects_tampering(tmp_path):
    reg = ModelRegistry(tmp_path)
    v = reg.save("nfl", {"a": 1}, {})
    (tmp_path / "nfl" / v / "model.joblib").write_bytes(b"not the same bytes")
    with pytest.raises(RuntimeError, match="checksum"):
        reg.load("nfl")


def test_registry_missing_model(tmp_path):
    with pytest.raises(ModelNotFound):
        ModelRegistry(tmp_path).load("soccer")


@pytest.mark.parametrize(
    "given,expected",
    [
        ("Manchester United", "Man United"),
        ("Manchester City FC", "Man City"),
        ("Nottingham Forest", "Nott'm Forest"),
        ("Brighton & Hove Albion", "Brighton"),
        ("Atlético Madrid", "Ath Madrid"),
        ("Athletic Club", "Ath Bilbao"),
        ("Villareal", "Villarreal"),
        ("Arsenal", "Arsenal"),
    ],
)
def test_soccer_aliases(given, expected):
    known = ["Man United", "Man City", "Nott'm Forest", "Brighton", "Ath Madrid", "Ath Bilbao", "Villarreal", "Arsenal"]
    assert resolve_soccer(given, known) == expected


def test_no_fuzzy_auto_match_between_similar_clubs():
    with pytest.raises(UnknownTeam) as err:
        resolve_soccer("Man Utd FC Reserves", ["Man United", "Man City"])
    assert err.value.suggestions  # offered as suggestions, never silently picked


def test_nfl_names():
    assert resolve_nfl("Kansas City Chiefs") == "KC"
    assert resolve_nfl("chiefs") == "KC"
    assert resolve_nfl("Oakland Raiders") == "LV"
    assert resolve_nfl("sf") == "SF"
    with pytest.raises(UnknownTeam):
        resolve_nfl("Arsenal")


def test_leagues():
    assert resolve_league("EPL") == "E0"
    assert resolve_league("LaLiga") == "SP1"
    with pytest.raises(KeyError):
        resolve_league("Serie A")
