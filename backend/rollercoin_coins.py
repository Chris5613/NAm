"""Multi-coin wallet values and historical USD earnings."""
from math import isfinite

def num(value):
    try:
        x = float(value)
        return x if isfinite(x) else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0

def obj(value):
    return value if isinstance(value, dict) else {}

def extra_daily(tracker):
    result = {}
    for coin, wallet in obj(tracker.get("coinWallets")).items():
        if coin == "TRX":
            continue
        for day, row in obj(obj(wallet).get("daily")).items():
            result[day] = result.get(day, 0.0) + num(obj(row).get("usd"))
    return result

def wallet_values(tracker):
    rows = {"TRX": {"balance": tracker.get("currentTrxBalance"), "price": tracker.get("lastTrxPrice"), "syncedAt": tracker.get("balanceSyncedAt") or tracker.get("lastSyncedAt")}}
    rows.update({coin: obj(wallet) for coin, wallet in obj(tracker.get("coinWallets")).items() if coin != "TRX"})
    return {coin: {"symbol": coin, "amount": num(row.get("balance")), "balanceUsd": num(row.get("balance")) * num(row.get("price")), "syncedAt": row.get("syncedAt")}
            for coin, row in rows.items() if row.get("balance") is not None and num(row.get("balance")) >= 0 and num(row.get("price")) > 0}

def total_wallet_value(tracker):
    return sum(row["balanceUsd"] for row in wallet_values(tracker).values())
