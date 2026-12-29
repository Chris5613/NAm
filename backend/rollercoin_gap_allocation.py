"""User-approved estimated allocation of recovered RollerCoin BTC across midnight.

Only the known Dec 28 noon -> Dec 29 morning missed sync is split. The total
BTC and USD earned and the actual wallet balance are unchanged.
"""
from copy import deepcopy
from datetime import datetime, timezone
from math import isclose
from .rollercoin_coins import extra_daily

USER = 1
TRACKER = "project_income_rollercoin_tracker_v2"
BACKUP = "rollercoin_gap_allocation_backup_2026_12_28_29_v1"
AUDIT = "rollercoin_gap_allocation_2026_12_28_29_v1"
HIGH_WATER = "yield_today_earnings_high_water_v1"
YESTERDAY = "2026-12-28"
TODAY = "2026-12-29"
START = "2026-12-28T20:09:03.453+00:00"
MIDNIGHT = "2026-12-29T08:00:00+00:00"
END = "2026-12-29T13:39:02.445+00:00"
RECOVERED_QUANTITY = 0.0000164167
RECOVERED_USD = 0.791663016601
PRIOR_QUANTITY = 0.0000136046
PRIOR_USD = 0.65759949557
FRACTION = ((datetime.fromisoformat(MIDNIGHT) - datetime.fromisoformat(START)).total_seconds() /
            (datetime.fromisoformat(END) - datetime.fromisoformat(START)).total_seconds())
MOVE_QTY = RECOVERED_QUANTITY * FRACTION
MOVE_USD = RECOVERED_USD * FRACTION
MARKER = "estimatedGapAllocationDec28Dec29V1"


def corrected_rollercoin_day(tracker, day):
    """Canonical daily value for the two corrected dates; None otherwise."""
    if not isinstance(tracker, dict) or not tracker.get(MARKER) or day not in (YESTERDAY, TODAY):
        return None
    legacy = (tracker.get("walletDaily") or {}).get(day)
    if not isinstance(legacy, dict) or legacy.get("usd") is None:
        legacy = (tracker.get("daily") or {}).get(day, {})
    return round(float(legacy.get("usd") or 0) + extra_daily(tracker).get(day, 0), 8)


def build_gap_allocation(tracker):
    if not isinstance(tracker, dict) or tracker.get(MARKER):
        return None
    wallet = (tracker.get("coinWallets") or {}).get("BTC", {})
    daily = wallet.get("daily", {})
    y, t = daily.get(YESTERDAY, {}), daily.get(TODAY, {})
    # Do not run against another dataset or before the known recovery. Later
    # increments today may already be present and must be retained.
    if not isclose(float(y.get("quantity", 0)), PRIOR_QUANTITY, abs_tol=1e-12) or not isclose(float(y.get("usd", 0)), PRIOR_USD, abs_tol=1e-8):
        return None
    if float(t.get("quantity", 0)) < RECOVERED_QUANTITY - 1e-12 or float(t.get("usd", 0)) < RECOVERED_USD - 1e-8:
        return None
    next_tracker = deepcopy(tracker)
    d = next_tracker["coinWallets"]["BTC"]["daily"]
    for day, direction in ((YESTERDAY, 1), (TODAY, -1)):
        d[day]["quantity"] = float(d[day]["quantity"]) + direction * MOVE_QTY
        d[day]["usd"] = float(d[day]["usd"]) + direction * MOVE_USD
    audit = {"basis":"user-approved elapsed-time estimate; not exact dated rewards",
             "startAt":START, "midnightAt":MIDNIGHT, "endAt":END,
             "recoveredQuantity":RECOVERED_QUANTITY, "recoveredUsd":RECOVERED_USD,
             "movedToDec28Quantity":MOVE_QTY, "movedToDec28Usd":MOVE_USD}
    next_tracker[MARKER] = audit
    return next_tracker, audit


def corrected_record(record, tracker, day, adjust_observations=True):
    """Correct presentation totals only; preserve original raw observation history."""
    result = deepcopy(record)
    amount = corrected_rollercoin_day(tracker, day)
    if amount is None:
        return result
    sources = result.setdefault("sources", {})
    sources["RollerCoin"] = amount
    result["totalUsd"] = round(sum(float(v) for v in sources.values()), 8)
    if day == TODAY and adjust_observations:
        for point in result.get("observations", []):
            values = point.get("sources", {})
            if "RollerCoin" in values:
                values["RollerCoin"] = round(max(0, float(values["RollerCoin"]) - MOVE_USD), 8)
                point["totalUsd"] = round(sum(float(v) for v in values.values()), 8)
    # Preserve the exact original provider observations and their timestamps.
    result["rollercoinAllocationBasis"] = "estimated from elapsed time across Pacific midnight"
    return result


def recover_rollercoin_gap():
    from sqlalchemy import select, text
    from hashlib import sha256
    from .db import SessionLocal
    from .models import Setting, User
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.id == USER).with_for_update()) is None:
            return False
        keys = [TRACKER, HIGH_WATER, "yield_server_daily_income_"+YESTERDAY,
                "yield_server_daily_income_"+TODAY, AUDIT, BACKUP]
        if db.get_bind().dialect.name == "postgresql":
            for key in sorted(keys):
                digest = sha256(f"nam-setting:{USER}:{key}".encode()).hexdigest()
                db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id":int(digest[:15],16)})
        rows = {r.key:r for r in db.scalars(select(Setting).where(
            Setting.user_id == USER, Setting.key.in_(keys)).with_for_update()).all()}
        if TRACKER not in rows:
            return False
        # A stale pre-fix browser may have replaced the corrected tracker.
        # Keep the original immutable audit and backup, and repair only the
        # known uncorrected pair if the allocation marker disappeared.
        repairing = AUDIT in rows and BACKUP in rows
        if (AUDIT in rows or BACKUP in rows) and not repairing:
            return False
        built = build_gap_allocation(rows[TRACKER].value)
        if built is None:
            return False
        tracker, audit = built
        backup = {k:deepcopy(r.value) for k,r in rows.items()}
        if not repairing:
            db.add(Setting(user_id=USER, key=BACKUP, value=backup))
        rows[TRACKER].value = tracker
        if HIGH_WATER in rows:
            high = deepcopy(rows[HIGH_WATER].value)
            for day in (YESTERDAY, TODAY):
                if day in high.get("days", {}):
                    high["days"][day]["RollerCoin"] = corrected_rollercoin_day(tracker,day)
            rows[HIGH_WATER].value = high
        for day in (YESTERDAY,TODAY):
            key = "yield_server_daily_income_"+day
            if key in rows:
                rows[key].value = corrected_record(rows[key].value,tracker,day,adjust_observations=not repairing)
        audit = {**audit, "appliedAt":datetime.now(timezone.utc).isoformat()}
        if not repairing:
            db.add(Setting(user_id=USER,key=AUDIT,value=audit))
        db.commit()
        return True
