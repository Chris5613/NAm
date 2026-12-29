from math import isclose
from backend.rollercoin_gap_allocation import (
    build_gap_allocation, corrected_rollercoin_day, corrected_record,
    PRIOR_QUANTITY, PRIOR_USD, RECOVERED_QUANTITY, RECOVERED_USD, YESTERDAY, TODAY,
)

def test_split_recovered_btc_preserves_totals_and_later_earnings():
    tracker = {"coinWallets":{"BTC":{"balance":0.0001327921,"daily":{
        YESTERDAY:{"quantity":PRIOR_QUANTITY,"usd":PRIOR_USD},
        TODAY:{"quantity":RECOVERED_QUANTITY+0.000001,"usd":RECOVERED_USD+0.05}}}}}
    corrected, _ = build_gap_allocation(tracker)
    assert corrected_rollercoin_day(corrected,YESTERDAY) == 1.19363364
    assert corrected_rollercoin_day(corrected,TODAY) == .30562887
    wallet = corrected["coinWallets"]["BTC"]
    assert wallet["balance"] == tracker["coinWallets"]["BTC"]["balance"]
    assert isclose(sum(d["usd"] for d in wallet["daily"].values()),PRIOR_USD+RECOVERED_USD+.05)
    assert isclose(sum(d["quantity"] for d in wallet["daily"].values()),PRIOR_QUANTITY+RECOVERED_QUANTITY+.000001)
    assert build_gap_allocation(corrected) is None
    record={"sources":{"RollerCoin":RECOVERED_USD,"Kryptex":1},
            "rawSources":{"RollerCoin":RECOVERED_USD},
            "observations":[{"sources":{"RollerCoin":RECOVERED_USD},"totalUsd":RECOVERED_USD}]}
    fixed=corrected_record(record,corrected,TODAY)
    assert fixed["rawSources"] == record["rawSources"]
    assert fixed["sources"]["RollerCoin"] == .30562887
    assert fixed["observations"][0]["sources"]["RollerCoin"] == .25562887
