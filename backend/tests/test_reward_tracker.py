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


def test_wallet_earnings_exclude_transfers_and_repeat_rows():
    from backend.reward_tracker import overlay_pokeidle_income
    at = "2026-12-01T02:00:00+00:00"
    rows = [{"id": letter*64, "kind": kind, "gems": gems, "at": at}
            for letter, kind, gems in [("a","sale",100),("b","deposit",500),("c","withdrawal",50),("d","purchase",20),("e","pvp",10),("f","reward",10)]]
    p = {"gems":540,"walletRows":rows,"walletHistorySeen":True}
    r = merge_observation("pokeidle",{},p,NOW)
    assert r["earnedDailyUsd"] == {"2026-11-30":1.08}
    assert r["netDailyUsd"] == {"2026-11-30":.9}
    assert r["depositGems"] == 500 and r["withdrawalGems"] == 50
    r = merge_observation("pokeidle",r,p,NOW+timedelta(minutes=5))
    assert r["lifetimeEarnedUsd"] == 1.08 and len(r["walletRows"]) == 6
    history = {"months":[{"monthKey":"2026-11","sources":{"Other":10,"Stocks":2},"projectTotal":10,"total":12,"stocks":2}]}
    updated = overlay_pokeidle_income(history,r,"2026-12")
    assert updated["months"][0]["total"] == 13.08
    assert updated["months"][0]["sources"]["PokeIdle"] == 1.08
    assert overlay_pokeidle_income(updated,r,"2026-12") == updated
    assert history["months"][0]["total"] == 12
