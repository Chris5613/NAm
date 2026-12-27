"""Read-only observations from the two reward dashboards, not booked income."""
from datetime import datetime
from math import isfinite
from zoneinfo import ZoneInfo
import re

PACIFIC = ZoneInfo("America/Los_Angeles")

def numeric(value, name, maximum=1e15):
    if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= maximum:
        raise ValueError("Invalid " + name)
    return value

def merge_observation(provider, previous, payload, observed):
    previous = previous if isinstance(previous, dict) else {}
    stamp = observed.isoformat()
    old_stamp = previous.get("lastSyncedAt")
    if old_stamp and datetime.fromisoformat(old_stamp) >= observed:
        return previous
    day = observed.astimezone(PACIFIC).date().isoformat()
    result = dict(previous)
    if provider == "grass":
        for key in ("uptimeSeconds", "uptimePoints", "networkPoints"):
            result[key] = numeric(payload.get(key), key)
        networks = payload.get("networks", [])
        if not isinstance(networks, list) or len(networks) > 100:
            raise ValueError("Invalid network list")
        result["networks"] = []
        for n in networks:
            if not isinstance(n, dict):
                raise ValueError("Invalid network")
            entry = {k: str(n.get(k) or "")[:120] for k in ("name", "status", "score")}
            entry["uptimeSeconds"] = None if n.get("uptimeSeconds") is None else numeric(n["uptimeSeconds"], "network uptime")
            result["networks"].append(entry)
        daily = dict(previous.get("daily", {}))
        daily[day] = {k: result[k] for k in ("uptimeSeconds", "uptimePoints", "networkPoints")}
        daily[day]["observedAt"] = stamp
        result["daily"] = dict(sorted(daily.items())[-400:])
    elif provider == "pokeidle":
        gems = numeric(payload.get("gems"), "gems", 1e12)
        if int(gems) != gems:
            raise ValueError("Gems must be a whole number")
        result.update(gems=gems, balanceUsd=round(gems * 0.009, 6))
        ledger = dict(previous.get("marketRows", {}))
        rows = payload.get("marketRows", [])
        if not isinstance(rows, list) or len(rows) > 500:
            raise ValueError("Invalid market rows")
        for row in rows:
            if not isinstance(row, dict) or not re.fullmatch(r"[a-f0-9]{64}", str(row.get("id", ""))):
                raise ValueError("Invalid row identity")
            kind = row.get("kind")
            if kind not in ("sale", "purchase"):
                raise ValueError("Invalid row type")
            try:
                booked = datetime.fromisoformat(row["at"])
                if booked.tzinfo is None or booked > observed:
                    raise ValueError()
            except (ValueError, TypeError, KeyError):
                raise ValueError("Invalid transaction date")
            amount = numeric(row.get("gems"), "market gems", 1e12)
            ledger[row["id"]] = {"kind": kind, "gems": amount, "date": booked.astimezone(PACIFIC).date().isoformat()}
        if len(ledger) > 10000:
            raise ValueError("Market history capacity reached")
        result["marketRows"] = ledger
        result["salesGems"] = sum(r["gems"] for r in ledger.values() if r["kind"] == "sale")
        result["purchaseGems"] = sum(r["gems"] for r in ledger.values() if r["kind"] == "purchase")
        daily = {}
        for row in ledger.values():
            values = daily.setdefault(row["date"], {"sale": 0, "purchase": 0})
            values[row["kind"]] += row["gems"]
        result["marketDaily"] = daily
    else:
        raise ValueError("Unknown provider")
    result["lastSyncedAt"] = stamp
    return result
