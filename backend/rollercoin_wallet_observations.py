"""Persist non-TRX RollerCoin observations against the canonical wallet anchor."""
from datetime import datetime, timezone
from math import isfinite
from zoneinfo import ZoneInfo
from .rollercoin_coins import TRACKABLE_COINS, obj, num

TRACKER = "project_income_rollercoin_tracker_v2"
MARKER = "estimatedGapAllocationDec28Dec29V1"


def _time(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def _finite(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if isfinite(n) and n >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def observe_wallet(tracker, payload, now=None):
    """First read establishes an anchor. Repeats/out-of-order reports do not earn."""
    coin = str(payload.get("currency") or "").upper()
    balance = _finite(payload.get("current_balance"))
    price = _finite(payload.get("coin_usd_price"))
    at = _time(payload.get("balance_synced_at"))
    now = now or datetime.now(timezone.utc)
    if coin not in TRACKABLE_COINS or coin == "TRX" or balance is None or at is None:
        raise ValueError("Invalid RollerCoin wallet observation.")
    if at.timestamp() > now.timestamp() + 60 or balance > 1e15 or (price or 0) > 1e9:
        raise ValueError("Invalid RollerCoin wallet observation.")
    tracker = obj(tracker)
    wallets = obj(tracker.get("coinWallets"))
    previous = obj(wallets.get(coin))
    prior_at = _time(previous.get("syncedAt"))
    if prior_at is not None and at <= prior_at:
        return tracker
    quote = price if price and price > 0 else num(previous.get("price"))
    daily = dict(obj(previous.get("daily")))
    previous_balance = _finite(previous.get("balance"))
    day = at.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
    if previous_balance is not None and quote > 0:
        delta = max(0, balance - previous_balance)
        row = obj(daily.get(day))
        daily[day] = {**row, "quantity": num(row.get("quantity")) + delta,
                      "usd": num(row.get("usd")) + delta * quote}
    return {**tracker, "coinWallets": {**wallets, coin: {
        **previous, "balance": balance, "price": quote,
        "syncedAt": at.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"), "daily": daily}}}


def merge_legacy_wallets(current, incoming):
    """Old NAm tabs can submit wallet snapshots, never replace server daily history."""
    current, incoming = obj(current), obj(incoming)
    result = {**incoming, "coinWallets": obj(current.get("coinWallets"))}
    # A browser cache must not undo a previously reconciled historical allocation.
    if current.get(MARKER):
        result[MARKER] = current[MARKER]
    else:
        result.pop(MARKER, None)
    for coin, wallet in obj(incoming.get("coinWallets")).items():
        wallet = obj(wallet)
        try:
            result = observe_wallet(result, {"currency": coin, "current_balance": wallet.get("balance"),
                "coin_usd_price": wallet.get("price"), "balance_synced_at": wallet.get("syncedAt")})
        except ValueError:
            continue
    return result
