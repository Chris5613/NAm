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


def test_multi_account_inventory_ledger_isolation_and_dedup():
    row = {"id": "a"*64, "kind":"sale", "gems":100, "at":NOW.isoformat()}
    a = {"username":"Cloud98","gems":50,"walletRows":[row],"walletHistorySeen":True,
         "rareItemsSeen":True,"rareItems":[{"itemId":"i70000","name":"Boss Token","quantity":1,"averageGemPrice":7}]}
    b = {"username":"OtherPlayer","gems":20,"walletRows":[row],"walletHistorySeen":True}
    r = merge_observation("pokeidle",{},a,NOW)
    r = merge_observation("pokeidle",r,b,NOW-timedelta(seconds=1) + timedelta(seconds=2))
    assert r["gems"] == 70 and r["balanceUsd"] == .63
    assert r["lifetimeEarnedUsd"] == 1.8 # same row identity on separate accounts
    assert r["accounts"]["cloud98"]["rareItems"][0]["name"] == "Boss Token"
    assert "rareItems" not in r["accounts"]["otherplayer"]
    r = merge_observation("pokeidle",r,{"username":"CLOUD98","gems":10},NOW+timedelta(minutes=1))
    assert r["gems"] == 30 and r["accountCount"] == 2 and r["lifetimeEarnedUsd"] == 1.8
    assert r["accounts"]["cloud98"]["rareItems"][0]["quantity"] == 1
    r = merge_observation("pokeidle",r,{"username":"Cloud98","gems":10,"rareItemsSeen":True,"rareItems":[]},NOW+timedelta(minutes=2))
    assert r["accounts"]["cloud98"]["rareItems"] == []
    assert r["lifetimeEarnedUsd"] == 1.8
    assert merge_observation("pokeidle",r,a,NOW) == r
    with pytest.raises(ValueError):
        merge_observation("pokeidle",r,{"gems":20},NOW+timedelta(minutes=3))

def test_multi_account_migration_and_limit():
    r = merge_observation("pokeidle",{},{"gems":0},NOW)
    for i in range(12):
        r = merge_observation("pokeidle",r,{"username":f"Player{i}","gems":i,"pcName":f"PC {i // 4 + 1}"},NOW+timedelta(minutes=i+1))
    assert r["accountCount"] == 12 and r["gems"] == 66
    assert len(r["accounts"]) == 12
    assert r["accounts"]["player11"]["pcName"] == "PC 3"
    with pytest.raises(ValueError, match="Twelve PokeIdle accounts"):
        merge_observation("pokeidle",r,{"username":"Thirteenth","gems":1},NOW+timedelta(minutes=13))
    r = merge_observation("pokeidle",r,{"username":"PLAYER11","gems":20},NOW+timedelta(minutes=14))
    assert r["accountCount"] == 12 and r["gems"] == 75
    assert r["accounts"]["player11"]["pcName"] == "PC 3"
    prior = merge_observation("pokeidle",{},{"gems":1},NOW)
    with pytest.raises(ValueError):
        merge_observation("pokeidle",prior,{"username":"Player","gems":1},NOW+timedelta(minutes=1))

def test_confirmed_drop_backfill_idempotent_and_pacific_date():
    from backend.reward_tracker import apply_confirmed_pokeidle_drop, overlay_pokeidle_income
    now = datetime(2026,12,28,0,26,tzinfo=timezone.utc)
    p = {"username":"Cloud98", "gems":0,"rareItemsSeen":True,
         "rareItems":[{"itemId":"i70000","name":"Boss Token","quantity":1,"averageGemPrice":7}]}
    r = merge_observation("pokeidle", {}, p, now)
    assert r["earnedDailyUsd"] == {}
    assert apply_confirmed_pokeidle_drop(r, 2) == r
    r = apply_confirmed_pokeidle_drop(r, 1)
    assert r["earnedDailyUsd"] == {"2026-12-27": .063}
    assert r["balanceUsd"] == 0
    assert apply_confirmed_pokeidle_drop(r, 1) == r
    r = merge_observation("pokeidle",r,p,now+timedelta(minutes=1))
    assert r["lifetimeEarnedUsd"] == .063
    assert len(r["accounts"]["cloud98"]["rareDropLots"]) == 1
    r = merge_observation("pokeidle",r,{**p,"rareItems":[],"gems":7,
        "walletRows":[{"id":"a"*64,"kind":"sale","gems":7,"at":(now+timedelta(days=1)).isoformat()}]},now+timedelta(days=1))
    from backend.reward_tracker import confirm_rare_item_decrease
    event = next(iter(r["accounts"]["cloud98"]["rareItemConfirmations"]))
    r = confirm_rare_item_decrease(r,"Cloud98",event,"sold",now+timedelta(days=1),
                                   gross_gems=7, fee_gems=0, wallet_id="a"*64)
    assert r["earnedDailyUsd"] == {"2026-12-27": .063}
    assert r["balanceUsd"] == .063
    assert overlay_pokeidle_income({"months":[]},r,"2026-12")["months"][0]["sources"]["PokeIdle"] == .063


def test_future_rare_drop_quantity_not_price_and_purchase_not_income():
    def payload(qty,price=7,**extra):
        return {"username":"A","gems":0,"rareItemsSeen":True,
          "rareItems":[{"itemId":"i70000","name":"Boss Token","quantity":qty,"averageGemPrice":price}] if qty else [],**extra}
    r=merge_observation("pokeidle",{},payload(2),NOW)
    assert r["earnedDailyUsd"] == {}
    r=merge_observation("pokeidle",r,payload(3),NOW+timedelta(minutes=1))
    assert r["earnedDailyUsd"] == {"2026-12-26": .063}
    r=merge_observation("pokeidle",r,payload(3,9),NOW+timedelta(minutes=2))
    assert r["lifetimeEarnedUsd"] == .081
    r=merge_observation("pokeidle",r,payload(4,9,marketRows=[{"id":"d"*64,"kind":"purchase","gems":9,"at":(NOW+timedelta(minutes=2)).isoformat()}]),NOW+timedelta(minutes=3))
    assert r["lifetimeEarnedUsd"] == .081
    r=merge_observation("pokeidle",r,{"username":"A","gems":0},NOW+timedelta(minutes=4))
    assert r["accounts"]["a"]["rareItems"][0]["quantity"] == 4
    assert r["lifetimeEarnedUsd"] == .081

def test_pc_groups_and_new_drop_notifications():
    initial = {"username":"Cloud1","gems":3,"pcName":"Oregon","rareItemsSeen":True,
        "rareItems":[{"itemId":"i1","name":"Boss Token","quantity":1,"averageGemPrice":7}]}
    r = merge_observation("pokeidle",{},initial,NOW)
    assert not r["accounts"]["cloud1"].get("dropNotifications")
    p = {**initial,"rareItems":[{"itemId":"i1","name":"Boss Token","quantity":2,"averageGemPrice":7},
        {"itemId":"i2","name":"Unknown value","quantity":1,"averageGemPrice":None}]}
    r = merge_observation("pokeidle",r,p,NOW+timedelta(minutes=5))
    a = r["accounts"]["cloud1"]
    assert a["pcName"] == "Oregon"
    assert len(a["dropNotifications"]) == 2 and len(a["rareDropLots"]) == 1
    assert a["dropNotifications"][0]["quantity"] == 1
    assert a["dropNotifications"][0]["pcName"] == "Oregon"
    assert a["dropNotifications"][1]["unitGems"] is None
    assert a["rareDropLots"][0]["detectedAt"] == a["dropNotifications"][0]["at"]
    r = merge_observation("pokeidle",r,p,NOW+timedelta(minutes=10))
    assert len(r["accounts"]["cloud1"]["dropNotifications"]) == 2
    r = merge_observation("pokeidle",r,{"username":"Cloud2","pcName":"California","gems":5},NOW+timedelta(minutes=11))
    assert r["accountCount"] == 2 and r["gems"] == 8
    r = merge_observation("pokeidle",r,{"username":"CLOUD1","gems":4},NOW+timedelta(minutes=12))
    assert r["accountCount"] == 2 and r["gems"] == 9
    assert r["accounts"]["cloud1"]["pcName"] == "Oregon"


def test_key_fragment_quote_and_existing_drop_correction():
    from backend.reward_tracker import apply_confirmed_pokeidle_drop
    at = "2026-12-29T07:19:31.242000+00:00"
    a = {"username":"Cloud98", "gems":0, "rareItemsSeenAt":at, "lastSyncedAt":at,
         "confirmedDec27BossToken":True,
         "rareItems":[{"itemId":"i70011","name":"Key Fragment","quantity":1,"averageGemPrice":None}],
         "dropNotifications":[{"id":at+":i70011","itemId":"i70011","name":"Key Fragment",
             "at":at,"date":"2026-12-28","quantity":1,"unitGems":None}]}
    tracker = {"accounts":{"cloud98":a}}
    corrected = apply_confirmed_pokeidle_drop(tracker,1)
    assert corrected["earnedDailyUsd"] == {"2026-12-28":1.287}
    assert corrected["balanceUsd"] == 0
    assert corrected["accounts"]["cloud98"]["rareItems"][0]["averageGemPrice"] == 143
    assert apply_confirmed_pokeidle_drop(corrected,1) == corrected
    p = {"username":"Cloud98","gems":0,"rareItemsSeen":True,"rareItemsPartial":True,
         "rareItems":[{"itemId":"i70011","name":"Key Fragment","quantity":1,"averageGemPrice":None}]}
    r = merge_observation("pokeidle",corrected,p,datetime.fromisoformat(at)+timedelta(minutes=1))
    assert r["lifetimeEarnedUsd"] == 1.287
    assert len(r["accounts"]["cloud98"]["rareDropLots"]) == 1
    p["rareItems"][0]["quantity"] = 2
    r = merge_observation("pokeidle",r,p,datetime.fromisoformat(at)+timedelta(minutes=2))
    assert r["lifetimeEarnedUsd"] == 2.574
    p["rareItems"][0]["averageGemPrice"] = 150
    r = merge_observation("pokeidle",r,p,datetime.fromisoformat(at)+timedelta(minutes=3))
    assert r["accounts"]["cloud98"]["rareItems"][0]["averageGemPrice"] == 150
    assert r["lifetimeEarnedUsd"] == 2.7


def test_shared_rare_item_quote_backfills_and_persists_across_accounts():
    from backend.reward_tracker import apply_confirmed_pokeidle_drop
    def payload(name, qty, price):
        return {"username":name,"gems":0,"rareItemsSeen":True,"rareItemsPartial":True,
                "rareItems":[{"itemId":"i70013","name":"Bicycle Fragment","quantity":qty,"averageGemPrice":price}]}
    r = merge_observation("pokeidle",{},payload("A",0,None),NOW)
    r = merge_observation("pokeidle",r,payload("A",1,None),NOW+timedelta(minutes=1))
    assert r["earnedDailyUsd"] == {}
    r = merge_observation("pokeidle",r,payload("B",1,93),NOW+timedelta(minutes=2))
    a,b = r["accounts"]["a"],r["accounts"]["b"]
    assert a["rareItems"][0]["averageGemPrice"] == b["rareItems"][0]["averageGemPrice"] == 93
    assert a["earnedDailyUsd"] == {"2026-12-26":.837}
    assert b["earnedDailyUsd"] == {}
    assert apply_confirmed_pokeidle_drop(r,2) == r
    r = merge_observation("pokeidle",r,payload("A",1,None),NOW+timedelta(minutes=3))
    assert r["lifetimeEarnedUsd"] == .837
    r = merge_observation("pokeidle",r,payload("B",1,100),NOW+timedelta(minutes=4))
    assert r["accounts"]["a"]["rareItems"][0]["averageGemPrice"] == 100
    assert r["lifetimeEarnedUsd"] == .9
    r = merge_observation("pokeidle",r,payload("A",0,None),NOW+timedelta(minutes=5))
    r = merge_observation("pokeidle",r,payload("B",0,None),NOW+timedelta(minutes=6))
    r = merge_observation("pokeidle",r,payload("A",1,None),NOW+timedelta(minutes=7))
    assert r["accounts"]["a"]["rareItems"][0]["averageGemPrice"] == 100
    assert r["lifetimeEarnedUsd"] == 1.8


def test_sacrifice_bone_reference_price_backfills_recorded_drop():
    from backend.reward_tracker import apply_confirmed_pokeidle_drop
    at = "2026-12-29T13:42:31.251000+00:00"
    account = {"username":"Cloud96","gems":0,"rareItemsSeenAt":at,
       "rareItems":[{"itemId":"i70018","name":"Sacrifice Bone","quantity":1,"averageGemPrice":None}],
       "dropNotifications":[{"id":at+":i70018","itemId":"i70018","name":"Sacrifice Bone",
          "at":at,"date":"2026-12-29","quantity":1,"unitGems":None,"source":"estimated-inventory-increase"}]}
    tracker = {"accounts":{"cloud96":account}}
    assert apply_confirmed_pokeidle_drop(tracker,2) == tracker
    r = apply_confirmed_pokeidle_drop(tracker,1)
    assert r["accounts"]["cloud96"]["rareItems"][0]["averageGemPrice"] == 5
    assert r["earnedDailyUsd"] == {"2026-12-29":.045}
    assert apply_confirmed_pokeidle_drop(r,1) == r
    p = {"username":"Cloud96","gems":0,"rareItemsSeen":True,"rareItemsPartial":True,
         "rareItems":[{"itemId":"i70018","name":"Sacrifice Bone","quantity":2,"averageGemPrice":6}]}
    r = merge_observation("pokeidle",r,p,datetime.fromisoformat(at)+timedelta(minutes=10))
    assert r["rareItemQuotes"]["i70018"]["gems"] == 6
    assert r["lifetimeEarnedUsd"] == .108



def test_current_market_reprices_cross_account_today_only_at_pacific_midnight():
    before = datetime(2026,12,31,7,40,tzinfo=timezone.utc) # Dec 30, 11:40 PM PT
    def inventory(user, quantity):
        return {"username":user,"gems":0,"rareItemsSeen":True,"rareItemsPartial":True,
                "rareItems":[{"itemId":"i70000","name":"Boss Token","quantity":quantity}]}
    def price(gems, at):
        return {"username":"Poki","rareItemsPartial":True,"heartbeat":True,
                "rareMarketQuotes":[{"itemId":"i70000","name":"Boss Token","gems":gems,"at":at.isoformat()}]}
    first = before - timedelta(days=1)
    r = merge_observation("pokeidle",{},inventory("Cloud98",0),first)
    r = merge_observation("pokeidle",r,price(7,first+timedelta(minutes=1)),first+timedelta(minutes=1))
    r = merge_observation("pokeidle",r,inventory("Cloud98",1),first+timedelta(minutes=2))
    r = merge_observation("pokeidle",r,inventory("Cloud98",3),before)
    r = merge_observation("pokeidle",r,price(8,before+timedelta(minutes=1)),before+timedelta(minutes=1))
    assert r["dropDailyUsd"] == {"2026-12-29":.063,"2026-12-30":.144}
    assert r["earnedDailyUsd"] == r["dropDailyUsd"]
    assert r["accounts"]["cloud98"]["rareItems"][0]["averageGemPrice"] == 8
    # Consumption preserves gross earnings; a later quote still revalues today's drops.
    r = merge_observation("pokeidle",r,inventory("Cloud98",0),before+timedelta(minutes=2))
    r = merge_observation("pokeidle",r,price(6,before+timedelta(minutes=3)),before+timedelta(minutes=3))
    assert r["earnedDailyUsd"] == {"2026-12-29":.063,"2026-12-30":.108}
    assert r["netDailyUsd"] == r["earnedDailyUsd"]
    after = before+timedelta(minutes=21) # Dec 31, 12:01 AM PT
    # A delayed pre-midnight price must not reprice the now-closed day.
    late = before+timedelta(minutes=19)
    r = merge_observation("pokeidle",r,price(12,late),late,valuation_at=after)
    assert r["earnedDailyUsd"] == {"2026-12-29":.063,"2026-12-30":.108}
    r = merge_observation("pokeidle",r,inventory("Cloud98",1),after+timedelta(minutes=1))
    r = merge_observation("pokeidle",r,price(10,after+timedelta(minutes=2)),after+timedelta(minutes=2))
    assert r["earnedDailyUsd"] == {"2026-12-29":.063,"2026-12-30":.108,"2026-12-31":.09}

def test_today_reprices_unsold_portion_and_preserves_settlement_and_old_unpriced_drop():
    from backend.reward_tracker import _share_rare_quotes
    at=NOW
    lot={"itemId":"i70000","date":"2026-12-26","quantity":3,"held":2,
         "unitGems":7,"sold":1,"settledGems":10}
    prior={"rareDropLots":[lot], "rareItems":[{"itemId":"i70000","quantity":3}],
        "dropNotifications":[{"itemId":"i70000","date":"2026-12-25","quantity":1,
            "at":"2026-12-25T20:00:00+00:00","unitGems":None,"source":"estimated-inventory-increase"}]}
    r=_share_rare_quotes({"a":prior},{"i70000":{"gems":8}},at)["a"]
    assert r["earnedDailyUsd"] == {"2026-12-26":.234}
    assert r["rareDropLots"][0]["settledGems"] == 10
    assert r["dropNotifications"][0]["unitGems"] is None
    assert lot["unitGems"] == 7


def test_inventory_confirmation_flow_partial_baseline_and_retries():
    from backend.reward_tracker import confirm_rare_item_decrease, rare_sale_fee_journal
    def payload(qty):
        return {"username":"Poki","rareItemsSeen":True,"rareItemsPartial":True,
                "rareItems":[{"itemId":"i70000","name":"Boss Token","quantity":qty,"averageGemPrice":8}]}
    r=merge_observation("pokeidle",{},payload(2),NOW)
    assert not r["accounts"]["poki"].get("rareItemConfirmations")
    r=merge_observation("pokeidle",r,payload(4),NOW+timedelta(minutes=1))
    assert r["lifetimeEarnedUsd"]==.144
    r=merge_observation("pokeidle",r,payload(3),NOW+timedelta(minutes=2))
    a=r["accounts"]["poki"]
    event=next(iter(a["rareItemConfirmations"]))
    assert a["rareItems"][0]["quantity"]==3
    assert a["rareItemConfirmations"][event]["status"]=="pending"
    assert confirm_rare_item_decrease(r,"Poki",event,"later",NOW)==r
    r=confirm_rare_item_decrease(r,"Poki",event,"used",NOW)
    assert r["lifetimeEarnedUsd"]==.144
    assert r["netDailyUsd"]==r["earnedDailyUsd"]
    assert confirm_rare_item_decrease(r,"Poki",event,"used",NOW)==r
    # Explicit partial zero removes inventory, but a partial unrelated item
    # observation and a heartbeat do not create phantom decreases.
    unrelated={"username":"Poki","rareItemsPartial":True,"rareItemsSeen":True,
        "rareItems":[{"itemId":"i70011","name":"Key Fragment","quantity":0}]}
    r=merge_observation("pokeidle",r,unrelated,NOW+timedelta(minutes=3))
    assert len(r["accounts"]["poki"]["rareItemConfirmations"])==1
    r=merge_observation("pokeidle",r,payload(1),NOW+timedelta(minutes=4))
    e=next(e for e in r["accounts"]["poki"]["rareItemConfirmations"].values() if e["status"]=="pending")
    assert e["quantity"]==2 and e["lots"]==[{"index":0,"quantity":1}]
    with pytest.raises(ValueError):
        confirm_rare_item_decrease(r,"Poki",e["id"],"sold",NOW,gross_gems=20,fee_gems=21)
    r=confirm_rare_item_decrease(r,"Poki",e["id"],"sold",NOW,gross_gems=20,fee_gems=2)
    assert r["lifetimeEarnedUsd"]==.252 # 10 gross tracked, 10 baseline, 8 other drop
    assert r["rareSaleFeeDailyUsd"]=={"2026-12-26":.018}
    assert r["netDailyUsd"]=={"2026-12-26":.234}
    assert rare_sale_fee_journal(r,"2026-12")[0]["lines"][0]=={"account":"fees","debit":.02,"credit":0}
    assert confirm_rare_item_decrease(r,"Poki",e["id"],"sold",NOW,gross_gems=20,fee_gems=2)==r
    r=merge_observation("pokeidle",r,payload(1),NOW+timedelta(minutes=5))
    assert len(r["accounts"]["poki"]["rareItemConfirmations"])==2
    assert r["lifetimeEarnedUsd"]==.252
