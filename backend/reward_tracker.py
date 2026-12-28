"""Read-only provider observations and dated PokeIdle wallet-credit accounting."""
from datetime import datetime, timedelta
from math import isfinite
from zoneinfo import ZoneInfo
import re

PACIFIC = ZoneInfo("America/Los_Angeles")

def numeric(value, name, maximum=1e15):
    if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= maximum:
        raise ValueError("Invalid " + name)
    return value

def _merge_single_observation(provider, previous, payload, observed):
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
        # The marketplace price may be gross or net. Actual signed wallet
        # credits establish earnings after commission, without double counting.
        wallet = dict(previous.get("walletRows", {}))
        rows = payload.get("walletRows", [])
        if not isinstance(rows, list) or len(rows) > 500:
            raise ValueError("Invalid wallet rows")
        for row in rows:
            if not isinstance(row, dict) or not re.fullmatch(r"[a-f0-9]{64}", str(row.get("id", ""))):
                raise ValueError("Invalid wallet identity")
            kind = row.get("kind")
            if kind not in ("sale", "purchase", "pvp", "reward", "deposit", "withdrawal"):
                raise ValueError("Invalid wallet event")
            try:
                booked = datetime.fromisoformat(row["at"])
                if booked.tzinfo is None or booked > observed + timedelta(seconds=30):
                    raise ValueError()
            except (ValueError, TypeError, KeyError):
                raise ValueError("Invalid wallet date")
            amount = numeric(row.get("gems"), "wallet gems", 1e12)
            if amount <= 0 or int(amount) != amount:
                raise ValueError("Wallet amount must be a positive whole number")
            record = {"kind": kind, "gems": amount, "date": booked.astimezone(PACIFIC).date().isoformat()}
            old = wallet.get(row["id"])
            if old is not None and old != record:
                raise ValueError("Wallet row identity conflict")
            wallet[row["id"]] = record
        if len(wallet) > 10000:
            raise ValueError("Wallet history capacity reached")
        result["walletRows"] = wallet
        if payload.get("walletHistorySeen") is True:
            result["walletHistorySeenAt"] = stamp
            result["walletUnparsedRows"] = numeric(payload.get("walletUnparsedRows", 0), "unparsed wallet rows", 10000)
        wallet_daily = {}
        for row in wallet.values():
            totals = wallet_daily.setdefault(row["date"], {k: 0 for k in ("sale", "purchase", "pvp", "reward", "deposit", "withdrawal")})
            totals[row["kind"]] += row["gems"]
        result["walletDaily"] = wallet_daily
        result["earnedDailyUsd"] = {day: round((v["sale"] + v["pvp"] + v["reward"]) * .009, 6) for day,v in wallet_daily.items() if v["sale"] or v["pvp"] or v["reward"]}
        result["netDailyUsd"] = {day: round((v["sale"] + v["pvp"] + v["reward"] - v["purchase"]) * .009, 6) for day,v in wallet_daily.items()}
        result["lifetimeEarnedUsd"] = round(sum(result["earnedDailyUsd"].values()), 6)
        result["lifetimeNetUsd"] = round(sum(result["netDailyUsd"].values()), 6)
        result["depositGems"] = sum(v["deposit"] for v in wallet_daily.values())
        result["withdrawalGems"] = sum(v["withdrawal"] for v in wallet_daily.values())
        result["pvpRewardGems"] = sum(v["pvp"] for v in wallet_daily.values())
    else:
        raise ValueError("Unknown provider")
    result["lastSyncedAt"] = stamp
    return result



def _rare_items(rows):
    if not isinstance(rows, list) or len(rows) > 500:
        raise ValueError("Invalid rare inventory")
    result = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid rare item")
        key, name = row.get("itemId"), row.get("name")
        if not isinstance(key, str) or not re.fullmatch(r"i[0-9]+", key) or key in seen:
            raise ValueError("Invalid or duplicate rare item ID")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise ValueError("Invalid item name")
        seen.add(key)
        qty = numeric(row.get("quantity"), "rare item quantity", 1e9)
        if int(qty) != qty:
            raise ValueError("Rare item quantity must be whole")
        price = row.get("averageGemPrice")
        if price is not None:
            price = numeric(price, "rare item average gem price", 1e12)
        if qty:
            result.append({"itemId": key, "name": name.strip(),
                           "quantity": int(qty), "averageGemPrice": price})
    return result


def _aggregate_accounts(accounts):
    # Keep provider-facing top-level fields compatible with all accounting
    # consumers; only confirmed wallet credits enter these sums.
    entries = list(accounts.values())
    result = {"accounts": accounts, "accountCount": len(entries)}
    for key in ("gems", "salesGems", "purchaseGems", "depositGems",
                "withdrawalGems", "pvpRewardGems", "walletUnparsedRows"):
        result[key] = sum(a.get(key, 0) or 0 for a in entries)
    result["balanceUsd"] = round(result["gems"] * .009, 6)
    for key in ("earnedDailyUsd", "netDailyUsd"):
        totals = {}
        for account in entries:
            for day, amount in account.get(key, {}).items():
                totals[day] = totals.get(day, 0) + amount
        result[key] = {day: round(amount, 6) for day, amount in totals.items()}
    result["lifetimeEarnedUsd"] = round(sum(result["earnedDailyUsd"].values()), 6)
    result["lifetimeNetUsd"] = round(sum(result["netDailyUsd"].values()), 6)
    for key in ("lastSyncedAt", "walletHistorySeenAt"):
        stamps = [a[key] for a in entries if a.get(key)]
        if stamps:
            result[key] = max(stamps, key=datetime.fromisoformat)
    return result


def merge_observation(provider, previous, payload, observed):
    previous = previous if isinstance(previous, dict) else {}
    if provider != "pokeidle":
        return _merge_single_observation(provider, previous, payload, observed)
    username = payload.get("username")
    existing = previous.get("accounts")
    if username is None:
        if isinstance(existing, dict):
            raise ValueError("Update PokeIdle extension: account username required")
        return _merge_single_observation(provider, previous, payload, observed)
    if not isinstance(username, str) or not 1 <= len(username.strip()) <= 60 or any(ord(c) < 32 for c in username):
        raise ValueError("Invalid account username")
    username = username.strip()
    identity = username.casefold()
    accounts = dict(existing) if isinstance(existing, dict) else {}
    if not isinstance(existing, dict) and previous.get("lastSyncedAt"):
        # Old observations had no account identifier. Only a truly empty
        # legacy snapshot can be replaced without assigning it to the wrong user.
        if previous.get("gems") or previous.get("walletRows") or previous.get("marketRows") or previous.get("lifetimeEarnedUsd"):
            raise ValueError("Legacy account has unassigned history; contact NAm before enabling multiple accounts")
    if identity not in accounts and len(accounts) >= 4:
        raise ValueError("Four PokeIdle accounts already tracked")
    prior = accounts.get(identity, {})
    if prior.get("lastSyncedAt") and datetime.fromisoformat(prior["lastSyncedAt"]) >= observed:
        return previous
    account = _merge_single_observation(provider, prior, payload, observed)
    account["username"] = username
    if payload.get("rareItemsSeen") is True:
        account["rareItems"] = _rare_items(payload.get("rareItems"))
        account["rareItemsSeenAt"] = observed.isoformat()
    accounts[identity] = account
    return _aggregate_accounts(accounts)


def overlay_pokeidle_income(history, tracker, current_month):
    """Project late dated credits without rewriting locked monthly snapshots."""
    if not isinstance(tracker, dict) or not isinstance(tracker.get("earnedDailyUsd"), dict):
        return history
    totals = {}
    for day, value in tracker["earnedDailyUsd"].items():
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or day[:7] > current_month:
            continue
        month = day[:7]
        totals[month] = totals.get(month, 0) + numeric(value, "dated earnings")
    rows = {row["monthKey"]: row for row in history.get("months", [])}
    for month, value in totals.items():
        row = rows.get(month, {"monthKey": month, "sources": {}, "projectTotal": 0, "stocks": 0, "total": 0})
        sources = dict(row["sources"])
        old = sources.get("PokeIdle", 0)
        sources["PokeIdle"] = round(value, 6)
        delta = sources["PokeIdle"] - old
        rows[month] = {**row, "sources": sources,
                       "projectTotal": round(row["projectTotal"] + delta, 6),
                       "total": round(row["total"] + delta, 6)}
    return {**history, "months": [rows[k] for k in sorted(rows)]}

