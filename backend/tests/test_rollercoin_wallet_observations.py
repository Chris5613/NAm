from datetime import datetime, timezone
from math import isclose
from backend.rollercoin_wallet_observations import observe_wallet, merge_legacy_wallets, MARKER

def test_canonical_snapshots_preserve_history_and_count_new_balance_once():
    prior = {"coinWallets":{"BTC":{"balance":.0001329448,"price":48167.29,
        "syncedAt":"2026-12-29T13:49:00.457Z","daily":{"2026-12-28":{"quantity":.00002472,"usd":1.19363364},
        "2026-12-29":{"quantity":.00000545,"usd":.26298402}}}}, MARKER:{"approved":True}}
    p = {"currency":"BTC","current_balance":.0001339448,"coin_usd_price":48000,
         "balance_synced_at":"2026-12-29T14:00:00Z"}
    now = datetime(2026,12,29,14,1,tzinfo=timezone.utc)
    new = observe_wallet(prior,p,now)
    assert isclose(new["coinWallets"]["BTC"]["daily"]["2026-12-29"]["usd"], .31098402)
    assert observe_wallet(new,p,now) == new
    assert new[MARKER] == prior[MARKER]
    # A stale browser with a higher misdated historical total cannot replace it.
    stale = {"coinWallets":{"BTC":{**new["coinWallets"]["BTC"],"daily":{"2026-12-29":{"usd":.85}}}}}
    assert merge_legacy_wallets(new,stale)["coinWallets"] == new["coinWallets"]
    assert merge_legacy_wallets(new,stale)[MARKER] == prior[MARKER]

def test_first_balance_does_not_count_as_income():
    p = {"currency":"BTC","current_balance":.05,"coin_usd_price":48000,
         "balance_synced_at":"2026-12-29T14:00:00Z"}
    new = observe_wallet({},p,datetime(2026,12,29,14,1,tzinfo=timezone.utc))
    assert new["coinWallets"]["BTC"]["daily"] == {}
