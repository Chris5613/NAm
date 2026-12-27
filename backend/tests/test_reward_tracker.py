from datetime import datetime, timezone, timedelta
import pytest
from backend.reward_tracker import merge_observation

NOW = datetime(2026, 12, 26, 20, tzinfo=timezone.utc)

def test_grass_time_separate_from_points_and_no_usd():
    p = {"uptimeSeconds": 7200, "uptimePoints": 500, "networkPoints": 3,
         "networks": [{"name": "Home", "status": "Connected", "uptimeSeconds": 7200}]}
    r = merge_observation("grass", {}, p, NOW)
    assert r["uptimeSeconds"] == 7200
    assert r["daily"]["2026-12-26"]["uptimePoints"] == 500
    assert "balanceUsd" not in r
    assert merge_observation("grass", r, p, NOW - timedelta(seconds=1)) == r

def test_gem_value_and_deduplication():
    p = {"gems": 1000, "marketRows": [{"id": "a"*64, "kind": "sale", "gems": 20, "at": NOW.isoformat()}]}
    r = merge_observation("pokeidle", {}, p, NOW)
    assert r["balanceUsd"] == 9
    r = merge_observation("pokeidle", r, p, NOW + timedelta(minutes=1))
    assert r["salesGems"] == 20
    r = merge_observation("pokeidle", r, {"gems": 0}, NOW + timedelta(minutes=2))
    assert r["balanceUsd"] == 0 and r["salesGems"] == 20

def test_invalid_guest_or_missing_data_rejected():
    with pytest.raises(ValueError):
        merge_observation("grass", {}, {"networkPoints": 0}, NOW)
    with pytest.raises(ValueError):
        merge_observation("pokeidle", {}, {"gems": -1}, NOW)
