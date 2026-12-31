"""Canonical provider balance observations used by project-tracking.

The browser can trigger a refresh but may not substitute a calculated
balance for four extension providers. The provider tracker stored in
PostgreSQL owns balance, quantity, source timestamp and price attribution.
"""
from math import isfinite
from .rollercoin_coins import wallet_values

PROVIDER_TRACKERS = {
    "kryptex-project": "project_income_kryptex_tracker_v1",
    "salad-project": "project_income_salad_tracker_v1",
    "bixberry-project": "project_income_bixberry_tracker_v1",
    "minocraft-project": "minocraft_tracker_observation_v1",
    "unetwork-project": "project_income_unetwork_tracker_v1",
    "rollercoin-project": "project_income_rollercoin_tracker_v2",
}


def nonnegative(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return amount if isfinite(amount) and amount >= 0 else None


def from_tracker(item, trackers):
    """Return a validated provider reading, or None if tracker unavailable.

    Do not turn absent tracker evidence into a fake zero. An existing source
    row remains available via the caller's earlier accepted feed.
    """
    project_id = str(item.get("id") or "")
    if project_id not in PROVIDER_TRACKERS:
        return item  # Lulo/Loopscale and non-extension project adapters.

    tracker = trackers.get(project_id)
    if not isinstance(tracker, dict):
        return None

    if project_id == "minocraft-project":
        from .minocraft import sol_snapshot
        tracker = sol_snapshot(tracker)
        if not tracker.get("balanceComplete") or tracker.get("currentBalance") is None or not tracker.get("balanceSyncedAt"):
            return None
        derived = {"balanceUsd": tracker["currentBalance"], "sourceLastSyncedAt": tracker["balanceSyncedAt"],
                   "assetBalances": [{"symbol": coin, "amount": qty, "balanceUsd": qty * tracker.get("prices", {}).get(coin, 0)}
                                     for coin, qty in tracker.get("balances", {}).items() if coin == "SOL"]}
    elif project_id == "rollercoin-project":
        values = wallet_values(tracker)
        synced_at = max((row["syncedAt"] for row in values.values() if row["syncedAt"]), default=None)
        if not values or not synced_at:
            return None
        multi = bool(tracker.get("coinWallets"))
        derived = {
            "balanceUsd": round(sum(row["balanceUsd"] for row in values.values()), 8),
            "balanceTrx": None if multi else values.get("TRX", {}).get("amount"),
            "trxUsdPrice": None if multi else nonnegative(tracker.get("lastTrxPrice")),
            "assetBalances": list(values.values()),
            "sourceLastSyncedAt": synced_at,
        }
    else:
        balance = nonnegative(tracker.get("currentBalance"))
        synced_at = tracker.get("lastSyncedAt")
        if balance is None or not synced_at:
            return None
        derived = {"balanceUsd": balance, "sourceLastSyncedAt": synced_at}

    return {
        **item,
        **derived,
        "requiresLiveSync": True,
        "balanceSource": "backend-provider-tracker",
    }

