"""Explicit user attestations for historical provider receipts.

User approved on 2026-11-15 that Salad's November 13, 2026 recorded
$0.02737941 earned amount is correct. This is *user confirmation*, not
independent Salad API verification. Only an exact matching preexisting immutable daily receipt may be
promoted or corrected in the dated display.

Do not use this metadata as additional booked revenue, alter historical provider
snapshots or reinterpret another day. In particular, it has no relationship
to inactive Lulo accounting.
"""
from decimal import Decimal, InvalidOperation

ATTESTATIONS = {
    ("2026-11-25", "Salad"): {
        "approvedUsd": Decimal("1.60398599"),
        "correctedUsd": Decimal("2.75668671"),
        "approvedOn": "2026-11-29",
        "evidence": "user-attested-dated-reconciliation",
    },
    ("2026-11-13", "Salad"): {
        "approvedUsd": Decimal("0.02737941"),
        "approvedOn": "2026-11-15",
        "evidence": "user-attested-recorded-daily-receipt",
    },
}


def user_confirmed_provider_day(day, provider, existing):
    item = ATTESTATIONS.get((day, provider))
    if item is None or existing is None or isinstance(existing, bool):
        return None
    try:
        value = Decimal(str(existing))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not value.is_finite() or value != item["approvedUsd"]:
        return None
    return {
        "amountUsd": float(item.get("correctedUsd", value)),
        "provenance": item["evidence"],
        "approvedOn": item["approvedOn"],
    }
