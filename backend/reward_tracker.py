"""Read-only provider observations and dated PokeIdle wallet-credit accounting."""
from datetime import datetime, timedelta, date
from copy import deepcopy
from math import isfinite
from zoneinfo import ZoneInfo
import re

PACIFIC = ZoneInfo("America/Los_Angeles")
# Boss reward names are exact canonical English names learned by the read-only
# extension from the game's named catalog, never guessed item IDs.
OUTLAND_IDS = {"i70000", "i70011", "i70012", "i70013", "i70018"}
BOSS_GEM_AVERAGES = {
    "Mega Stone Fragment": 92,
    "Mega Shiny Stone Fragment": 607,
    "Z-Move Fragment": 323,
    "AoE TM Disk Piece": 415,
    "Shiny Egg Fragment": 411,
    "Safari Ticket": 294,
    "Mystic Ticket": 11000,
}
NEW_RARE_QUOTE_DATE = "2026-12-29T00:00:00+00:00"  # recent community market snapshot
NEW_RARE_NAMES = {"Shiny Egg Fragment", "Safari Ticket", "Mystic Ticket"}
BOSS_QUOTE_DATE = "2026-12-30T13:57:00+00:00"  # community market 7-day sales average, 10:57 BRT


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
        # Epoch snapshots are cumulative, not additive across syncs. Store by
        # stage and epoch, preserving history when the Rewards tab is unavailable.
        result["stageHistoryCurrent"] = False
        if "epochs" in payload:
            stage = payload.get("currentStage")
            epoch = payload.get("currentEpoch")
            if type(stage) is not int or not 1 <= stage <= 1000 or type(epoch) is not int or not 1 <= epoch <= 10000:
                raise ValueError("Invalid current stage or epoch")
            rows = payload["epochs"]
            if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
                raise ValueError("Invalid stage epoch history")
            entries = {}
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError("Invalid epoch")
                number = row.get("epoch")
                if type(number) is not int or not 1 <= number <= epoch or str(number) in entries:
                    raise ValueError("Invalid or duplicate epoch")
                entries[str(number)] = {"epoch": number, "networkPoints": numeric(row.get("networkPoints"), "epoch network points")}
            if str(epoch) not in entries:
                raise ValueError("Current epoch missing from stage history")
            stages = deepcopy(previous.get("stages", {}))
            old = stages.get(str(stage), {})
            merged = {**old.get("epochs", {}), **entries}
            stages[str(stage)] = {"stage": stage, "epochs": merged, "networkPoints": round(sum(e["networkPoints"] for e in merged.values()), 8), "observedAt": stamp}
            result.update(stages=stages, currentStage=stage, currentEpoch=epoch,
                          stageNetworkPoints=stages[str(stage)]["networkPoints"],
                          stageHistoryCurrent=True)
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
        gems = numeric(payload.get("gems", previous.get("gems", 0)) if payload.get("rareItemsPartial") is True else payload.get("gems"), "gems", 1e12)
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


def _apply_drop_income(account):
    """Accrued inventory drops plus realized wallet credits, counted once."""
    earned, net, drops = {}, {}, {}
    for day, v in account.get("walletDaily", {}).items():
        earned[day] = (v["sale"] + v["pvp"] + v["reward"]) * .009
        net[day] = earned[day] - v["purchase"] * .009
    for lot in account.get("rareDropLots", []):
        # Once sold, keep the realized amount on its original acquisition date.
        value = ((lot["quantity"] - lot.get("sold", 0)) * lot["unitGems"] +
                 lot.get("settledGems", 0)) * .009
        day = lot["date"]
        drops[day] = drops.get(day, 0) + value
        earned[day] = earned.get(day, 0) + value
        net[day] = net.get(day, 0) + value
    for event_id, amount in account.get("rareSaleAllocations", {}).items():
        row = account.get("walletRows", {}).get(event_id)
        if row and row["kind"] == "sale":
            day = row["date"]
            credit = min(amount, row["gems"]) * .009
            earned[day] = earned.get(day, 0) - credit
            net[day] = net.get(day, 0) - credit
    fees = {}
    for event in account.get("rareItemConfirmations", {}).values():
        if event.get("status") != "sold":
            continue
        day = event["date"]
        extra = event.get("unaccruedGrossGems", 0) * .009
        fee = event.get("feeGems", 0) * .009
        earned[day] = earned.get(day, 0) + extra
        net[day] = net.get(day, 0) + extra - fee
        fees[day] = fees.get(day, 0) + fee
    account["rareSaleFeeDailyUsd"] = {d: round(v, 6) for d, v in fees.items() if v}
    account["dropDailyUsd"] = {d: round(v, 6) for d, v in drops.items()}
    account["earnedDailyUsd"] = {d: round(max(0, v), 6) for d, v in earned.items() if round(v, 6) > 0}
    account["netDailyUsd"] = {d: round(v, 6) for d, v in net.items()}
    account["lifetimeEarnedUsd"] = round(sum(account["earnedDailyUsd"].values()), 6)
    account["lifetimeNetUsd"] = round(sum(account["netDailyUsd"].values()), 6)
    return account


def _update_rare_drops(prior, account, inventory, observed, baseline_ids=(), touched_ids=None):
    day = observed.astimezone(PACIFIC).date().isoformat()
    lots = deepcopy(prior.get("rareDropLots", []))
    allocations = dict(prior.get("rareSaleAllocations", {}))
    notifications = list(prior.get("dropNotifications", []))
    confirmations = deepcopy(prior.get("rareItemConfirmations", {}))
    # Only complete backpack snapshots establish quantity changes. Price
    # changes alone don't earn anything, and initial holdings are a baseline.
    old_inventory = prior.get("rareItems")
    wallet = account.get("walletRows", {})
    market = account.get("marketRows", {})
    old_wallet_ids = set(prior.get("rareWalletIds", prior.get("walletRows", {})))
    old_market_ids = set(prior.get("rareMarketIds", prior.get("marketRows", {})))
    new_wallet = {k:v for k,v in wallet.items() if k not in old_wallet_ids}
    new_market = {k:v for k,v in market.items() if k not in old_market_ids}
    if prior.get("rareItemsSeenAt") and isinstance(old_inventory, list):
        before = {i["itemId"]: i["quantity"] for i in old_inventory}
        after = {i["itemId"]: i for i in inventory}
        purchases = any(r["kind"] == "purchase" for r in [*new_wallet.values(), *new_market.values()])
        for item in inventory:
            # A newly observed boss item is a baseline, not proof of a new drop.
            if item["itemId"] in baseline_ids:
                continue
            change = item["quantity"] - before.get(item["itemId"], 0)
            if change > 0 and not purchases:
                notifications.append({"id": observed.isoformat() + ":" + item["itemId"],
                    "itemId":item["itemId"], "name":item["name"], "quantity":change,
                    "at":observed.isoformat(), "date":day, "pcName":account.get("pcName"),
                    "unitGems":item["averageGemPrice"], "source":"estimated-inventory-increase"})
            if change > 0 and not purchases and item["averageGemPrice"] is not None:
                lots.append({"itemId":item["itemId"], "name":item["name"],
                             "date":day, "quantity":change, "held":change,
                             "unitGems":item["averageGemPrice"], "source":"estimated-inventory-increase",
                             "detectedAt":observed.isoformat()})
        for item_id, old_qty in before.items():
            if touched_ids is not None and item_id not in touched_ids:
                continue
            new_qty = after.get(item_id, {}).get("quantity", 0)
            removed = old_qty - new_qty
            if removed <= 0:
                continue
            old_item = next(i for i in old_inventory if i["itemId"] == item_id)
            event_id = observed.isoformat() + ":" + item_id
            event = {"id": event_id, "itemId": item_id, "name": old_item["name"],
                     "quantity": removed, "before": old_qty, "after": new_qty,
                     "at": observed.isoformat(), "date": day,
                     "unitGems": old_item.get("averageGemPrice"), "status": "pending",
                     "lots": []}
            # Reserve accrued quantities only after removing unaccrued stock.
            # Never guess sale vs use from a wallet credit.
            known = sum(lot["held"] for lot in lots if lot["itemId"] == item_id)
            remaining = max(0, removed - max(0, old_qty - known))
            for index, lot in enumerate(lots):
                if not remaining:
                    break
                if lot["itemId"] != item_id or not lot["held"]:
                    continue
                qty = min(remaining, lot["held"])
                lot["held"] -= qty
                event["lots"].append({"index": index, "quantity": qty})
                remaining -= qty
            confirmations[event_id] = event
    account["rareItemConfirmations"] = confirmations
    account["rareDropLots"] = lots
    account["dropNotifications"] = notifications[-2000:]
    account["rareSaleAllocations"] = allocations
    account["rareWalletIds"] = list(wallet)
    account["rareMarketIds"] = list(market)


def confirm_rare_item_decrease(tracker, username, event_id, action, observed, *,
                               gross_gems=None, fee_gems=None, wallet_id=None):
    if not isinstance(username, str) or not isinstance(event_id, str):
        raise ValueError("Invalid confirmation identity")
    if action not in ("sold", "used", "later"):
        raise ValueError("Invalid confirmation action")
    accounts = dict(tracker.get("accounts", {}))
    identity = username.strip().casefold()
    if identity not in accounts:
        raise ValueError("Unknown PokeIdle account")
    account = deepcopy(accounts[identity])
    event = account.get("rareItemConfirmations", {}).get(event_id)
    if not event:
        raise ValueError("Unknown inventory decrease")
    if event["status"] != "pending":
        # Retrying a successful POST is safe; conflicting changes are rejected.
        if event["status"] == action and (action != "sold" or
            (event["grossGems"], event["feeGems"], event.get("walletId")) ==
            (gross_gems, fee_gems, wallet_id)):
            return tracker
        raise ValueError("This inventory change has already been confirmed")
    if action == "later":
        return tracker
    if action == "sold":
        gross = numeric(gross_gems, "gross sale gems", 1e12)
        fee = numeric(fee_gems, "sale fee gems", 1e12)
        if gross <= 0 or fee > gross:
            raise ValueError("Enter gross sale proceeds and a fee no larger than proceeds")
        allocations = account.setdefault("rareSaleAllocations", {})
        if wallet_id is not None:
            if not isinstance(wallet_id, str):
                raise ValueError("Invalid wallet credit")
            row = account.get("walletRows", {}).get(wallet_id)
            if not row or row["kind"] != "sale" or wallet_id in allocations or abs(row["gems"] - (gross-fee)) > 1e-6:
                raise ValueError("Wallet sale must be unallocated and match the net proceeds")
            allocations[wallet_id] = row["gems"]
        # Preserve existing accrual accounting: settle tracked lots at gross
        # proceeds, while only unaccrued stock earns additional sales income.
        allocated = 0
        for part in event["lots"]:
            lot = account["rareDropLots"][part["index"]]
            count = part["quantity"]
            value = gross * count / event["quantity"]
            lot["sold"] = lot.get("sold", 0) + count
            lot["settledGems"] = lot.get("settledGems", 0) + value
            allocated += value
        event.update(grossGems=gross, feeGems=fee, walletId=wallet_id,
                     unaccruedGrossGems=max(0, gross-allocated))
    event.update(status=action, confirmedAt=observed.isoformat())
    _apply_drop_income(account)
    accounts[identity] = account
    return _aggregate_accounts(accounts, tracker.get("rareItemQuotes"))


def rare_sale_fee_journal(tracker, month):
    """Generate one balanced expense per day from explicitly confirmed fees."""
    fees = {}
    for account in tracker.get("accounts", {}).values():
        for day, amount in account.get("rareSaleFeeDailyUsd", {}).items():
            if day.startswith(month + "-"):
                fees[day] = fees.get(day, 0) + amount
    from .financial_core import cents, debit_for_income
    return [{"id": "pokeidle-sale-fees:" + day, "date": day,
             "description": "PokeIdle confirmed marketplace fees", "automatic": True,
             "lines": [{"account": "fees", "debit": cents(amount), "credit": 0},
                       {"account": debit_for_income("pokeidle"), "debit": 0, "credit": cents(amount)}]}
            for day, amount in sorted(fees.items()) if cents(amount) > 0]


def _apply_confirmed_boss_token(tracker, user_id):
    """One-time confirmed correction for the recorded Dec 27 Boss Token."""
    if user_id != 1 or not isinstance(tracker, dict):
        return tracker
    accounts = tracker.get("accounts")
    if not isinstance(accounts, dict) or "cloud98" not in accounts:
        return tracker
    prior = accounts["cloud98"]
    if prior.get("confirmedDec27BossToken") or not prior.get("rareItemsSeenAt"):
        return tracker
    account = deepcopy(prior)
    item = next((i for i in account.get("rareItems", []) if i["itemId"] == "i70000"), None)
    # The user explicitly confirmed one drop; 7 Gems was independently
    # observed in this account's 2026-12-27 Pacific backpack snapshot.
    account.setdefault("rareDropLots", []).append({
        "itemId":"i70000", "name":"Boss Token", "date":"2026-12-27",
        "quantity":1, "held":1 if item and item["quantity"] else 0,
        "unitGems":7, "source":"user-confirmed-drop"})
    account["confirmedDec27BossToken"] = True
    if not account.get("rareWalletIds"):
        account["rareWalletIds"] = list(account.get("walletRows", {}))
    if not account.get("rareMarketIds"):
        account["rareMarketIds"] = list(account.get("marketRows", {}))
    _apply_drop_income(account)
    return _aggregate_accounts({**accounts, "cloud98":account}, tracker.get("rareItemQuotes"))


def _apply_confirmed_key_fragment(tracker, user_id):
    tracker = _apply_confirmed_boss_token(tracker, user_id)
    if user_id != 1 or not isinstance(tracker, dict):
        return tracker
    accounts = tracker.get("accounts", {})
    prior = accounts.get("cloud98", {})
    # User-supplied Dec 28 Pacific screenshot shows the seven-day
    # RMT average of 143 Gems for this newly detected Key Fragment.
    # Bind the correction to its recorded event and never book it twice.
    event_id = "2026-12-29T07:19:31.242000+00:00:i70011"
    event = next((e for e in prior.get("dropNotifications", []) if e.get("id") == event_id), None)
    item = next((i for i in prior.get("rareItems", []) if i["itemId"] == "i70011"), None)
    if not event or event.get("unitGems") is not None or not item:
        return tracker
    if item["quantity"] < event["quantity"] or any(
        l.get("detectedAt") == event["at"] and l["itemId"] == "i70011"
        for l in prior.get("rareDropLots", [])
    ):
        return tracker
    if sum(l["held"] for l in prior.get("rareDropLots", []) if l["itemId"] == "i70011") + event["quantity"] > item["quantity"]:
        return tracker
    account = deepcopy(prior)
    for i in account["rareItems"]:
        if i["itemId"] == "i70011" and i.get("averageGemPrice") is None:
            i["averageGemPrice"] = 143
    for e in account["dropNotifications"]:
        if e["id"] == event_id:
            e["unitGems"] = 143
    account.setdefault("rareDropLots", []).append({
        "itemId":"i70011", "name":"Key Fragment", "date":event["date"],
        "quantity":event["quantity"], "held":event["quantity"], "unitGems":143,
        "source":"estimated-inventory-increase", "detectedAt":event["at"]})
    _apply_drop_income(account)
    return _aggregate_accounts({**accounts, "cloud98":account}, tracker.get("rareItemQuotes"))


def _known_rare_quotes(accounts, stored=None):
    """Seed a per-user price cache from existing holdings only once per ID."""
    quotes = deepcopy(stored or {})
    seed = {}
    for account in accounts.values():
        stamp = account.get("rareItemsSeenAt") or account.get("lastSyncedAt") or ""
        for item in account.get("rareItems", []):
            key, price = item["itemId"], item.get("averageGemPrice")
            if price is not None and key not in quotes and (
                key not in seed or stamp > seed[key]["at"]
            ):
                seed[key] = {"gems":price, "at":stamp}
    quotes.update(seed)
    return quotes


# Validated price-only observations are independent of inventory quantities.
OUTLAND_ITEM_NAMES = {"i70000":"Boss Token", "i70011":"Key Fragment", "i70012":"Shiny Stone Fragment", "i70013":"Bicycle Fragment", "i70018":"Sacrifice Bone"}

def quote_with_price_change(previous, quote):
    """Keep the previous distinct Gem price across identical refreshes."""
    result = {k: v for k, v in quote.items() if k not in ("previousGems", "priceChangedAt")}
    previous = previous if isinstance(previous, dict) else {}
    old, new = previous.get("gems"), result.get("gems")
    if type(old) in (int, float) and isfinite(old) and old >= 0 and old != new:
        result["previousGems"] = old
        result["priceChangedAt"] = result.get("at")
    elif old == new:
        prior_distinct = previous.get("previousGems")
        if type(prior_distinct) in (int, float) and isfinite(prior_distinct) and prior_distinct >= 0 and prior_distinct != new:
            result["previousGems"] = prior_distinct
            result["priceChangedAt"] = previous.get("priceChangedAt")
    return result


def _merge_market_quotes(quotes, accounts, rows, observed):
    if not isinstance(rows, list) or len(rows) > 12:
        raise ValueError("Invalid rare market quotes")
    names = dict(OUTLAND_ITEM_NAMES)
    for account in accounts.values():
        names.update(account.get("bossItemIdsSeen", {}))
    for key, quote in quotes.items():
        if quote.get("name") in BOSS_GEM_AVERAGES and key not in OUTLAND_IDS:
            names[key] = quote["name"]
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid market quote")
        key, name = row.get("itemId"), row.get("name")
        if not isinstance(key, str) or not re.fullmatch(r"i[0-9]{1,12}", key) or key in seen:
            raise ValueError("Invalid market quote ID")
        if not isinstance(name, str) or (key in OUTLAND_IDS and name != OUTLAND_ITEM_NAMES[key]) or (key not in OUTLAND_IDS and name not in BOSS_GEM_AVERAGES):
            raise ValueError("Invalid tracked market quote name")
        if key in names and names[key] != name or name in names.values() and names.get(key) != name:
            raise ValueError("Conflicting market quote identity")
        seen.add(key)
        names[key] = name
        gems = numeric(row.get("gems"), "market quote price", 1e12)
        if gems <= 0:
            raise ValueError("Market quote must be positive")
        try:
            at = datetime.fromisoformat(row["at"])
            if at.tzinfo is None or at > observed + timedelta(seconds=30) or at < observed - timedelta(days=1):
                raise ValueError()
        except (TypeError, ValueError, KeyError):
            raise ValueError("Invalid market quote time")
        prior = quotes.get(key)
        # A stale or duplicate observation must not override a newer price.
        if prior and prior.get("at"):
            try:
                previous_at = datetime.fromisoformat(prior["at"])
                if previous_at.tzinfo is None:
                    previous_at = previous_at.replace(tzinfo=at.tzinfo)
                if previous_at >= at:
                    continue
            except (TypeError, ValueError):
                pass
        quotes[key] = quote_with_price_change(prior, {"gems":gems, "at":at.isoformat(), "name":name, "source":"Game market average"})

def _share_rare_quotes(accounts, quotes, observed, *, reference_backfill=False):
    """Revalue holdings and today's unsettled drop income, never past price accruals."""
    day = observed.astimezone(PACIFIC).date().isoformat()
    updated = {}
    for identity, prior in accounts.items():
        account = deepcopy(prior)
        lots = account.get("rareDropLots", [])
        notifications = account.get("dropNotifications", [])
        changed_income = False
        # The gross value of all unsold drops earned today follows the market,
        # even if an item was consumed. Sold portions retain actual settlement.
        # Earlier acquisition dates retain their stored unit price.
        for lot in lots:
            if lot.get("date") != day or lot["quantity"] <= lot.get("sold", 0):
                continue
            quote = quotes.get(lot["itemId"])
            if quote is not None and lot["unitGems"] != quote["gems"]:
                lot["unitGems"] = quote["gems"]
                changed_income = True
        for item in account.get("rareItems", []):
            key = item["itemId"]
            quote = quotes.get(key)
            if quote is None:
                continue
            item["averageGemPrice"] = quote["gems"]
            pending = [e for e in notifications if e.get("itemId") == key
                       and e.get("unitGems") is None
                       and (e.get("date") == day or (
                           # Preserve the existing explicitly documented Dec 29
                           # Sacrifice Bone correction, not a live market reprice.
                           reference_backfill and identity == "cloud96"
                           and key == "i70018"
                           and e.get("at") == "2026-12-29T13:42:31.251000+00:00"
                           and quote.get("at") == "2026-12-29T13:45:48+00:00"))
                       and e.get("source") == "estimated-inventory-increase"
                       and not any(l["itemId"] == key and l.get("detectedAt") == e["at"] for l in lots)]
            spare = item["quantity"] - sum(l["held"] for l in lots if l["itemId"] == key)
            # If the holding cannot cover all pending quantities, or a later
            # transaction could have sold/replaced them, leave them unpriced.
            if not pending or spare < sum(e["quantity"] for e in pending):
                continue
            earliest = min(e["at"] for e in pending)
            trades = [*account.get("walletRows", {}).values(), *account.get("marketRows", {}).values()]
            if any(r.get("kind") in ("sale","purchase") and r.get("at", "") >= earliest for r in trades):
                continue
            for event in pending:
                event["unitGems"] = quote["gems"]
                lots.append({"itemId":key, "name":event["name"], "date":event["date"],
                    "quantity":event["quantity"], "held":event["quantity"],
                    "unitGems":quote["gems"], "source":"estimated-inventory-increase",
                    "detectedAt":event["at"]})
                changed_income = True
        if changed_income:
            account["rareDropLots"] = lots
            _apply_drop_income(account)
        updated[identity] = account
    return updated


def apply_confirmed_pokeidle_drop(tracker, user_id, observed=None):
    tracker = _apply_confirmed_key_fragment(tracker, user_id)
    if not isinstance(tracker, dict) or not isinstance(tracker.get("accounts"), dict):
        return tracker
    accounts = tracker["accounts"]
    quotes = _known_rare_quotes(accounts, tracker.get("rareItemQuotes"))
    # Owner's Dec 29 screenshot independently shows the 7-day RMT
    # Sacrifice Bone average of 5 Gems. Seed once, never override fresh quotes.
    if user_id == 1 and "i70018" not in quotes:
        quotes["i70018"] = {"gems":5, "at":"2026-12-29T13:45:48+00:00"}
    if not quotes:
        return tracker
    return _aggregate_accounts(_share_rare_quotes(
        accounts, quotes, observed or datetime.now(PACIFIC), reference_backfill=user_id == 1), quotes)


def _aggregate_accounts(accounts, quotes=None):
    # Keep provider-facing top-level fields compatible with all accounting
    # consumers; only confirmed wallet credits enter these sums.
    entries = list(accounts.values())
    result = {"accounts": accounts, "accountCount": len(entries)}
    if quotes:
        result["rareItemQuotes"] = quotes
    for key in ("gems", "salesGems", "purchaseGems", "depositGems",
                "withdrawalGems", "pvpRewardGems", "walletUnparsedRows"):
        result[key] = sum(a.get(key, 0) or 0 for a in entries)
    result["balanceUsd"] = round(result["gems"] * .009, 6)
    for key in ("earnedDailyUsd", "netDailyUsd", "dropDailyUsd", "rareSaleFeeDailyUsd"):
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


def merge_observation(provider, previous, payload, observed, *, valuation_at=None):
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
    if identity not in accounts and len(accounts) >= 12:
        raise ValueError("Twelve PokeIdle accounts already tracked")
    quotes = _known_rare_quotes(accounts, previous.get("rareItemQuotes"))
    if "rareMarketQuotes" in payload:
        _merge_market_quotes(quotes, accounts, payload["rareMarketQuotes"], observed)
    prior = accounts.get(identity, {})
    if prior.get("lastSyncedAt") and datetime.fromisoformat(prior["lastSyncedAt"]) >= observed:
        return previous
    account = _merge_single_observation(provider, prior, payload, observed)
    account["username"] = username
    if "pcName" in payload:
        pc = payload["pcName"]
        if not isinstance(pc, str) or not 1 <= len(pc.strip()) <= 60 or any(ord(c) < 32 for c in pc):
            raise ValueError("Invalid PC name")
        account["pcName"] = pc.strip()
    if payload.get("rareItemsSeen") is True:
        inventory = _rare_items(payload.get("rareItems"))
        baseline_ids = set()
        if payload.get("rareItemsPartial") is True:
            rows = payload["rareItems"]
            known_boss = dict(prior.get("bossItemIdsSeen", {}))
            # Validate even zero-count rows before accepting learned identities.
            for row in rows:
                key, name = row["itemId"], row["name"].strip()
                if key in OUTLAND_IDS:
                    if name in BOSS_GEM_AVERAGES:
                        raise ValueError("Boss reward conflicts with an Outland item ID")
                    continue
                if name not in BOSS_GEM_AVERAGES:
                    raise ValueError("Invalid tracked rare item")
                if key in known_boss and known_boss[key] != name:
                    raise ValueError("Conflicting boss item name")
                if name in known_boss.values() and known_boss.get(key) != name:
                    raise ValueError("Conflicting boss item ID")
                if key not in known_boss:
                    baseline_ids.add(key)
                    known_boss[key] = name
                if key not in quotes:
                    quotes[key] = {"gems": BOSS_GEM_AVERAGES[name], "at": NEW_RARE_QUOTE_DATE if name in NEW_RARE_NAMES else BOSS_QUOTE_DATE}
            account["bossItemIdsSeen"] = known_boss
        explicit_quote_ids = {row["itemId"] for row in payload.get("rareMarketQuotes", [])}
        for item in inventory:
            price, key = item["averageGemPrice"], item["itemId"]
            # Do not let an inventory fallback undo an explicit market quote
            # received in the same sync (or produce a spurious price change).
            if key not in explicit_quote_ids and price is not None and (key not in quotes or observed.isoformat() >= quotes[key]["at"]):
                old_quote = quotes.get(key, {})
                quotes[key] = quote_with_price_change(old_quote, {**old_quote, "gems":price, "at":observed.isoformat()})
        if payload.get("rareItemsPartial") is True:
            allowed = OUTLAND_IDS | set(account.get("bossItemIdsSeen", {}))
            touched = {row["itemId"] for row in payload["rareItems"]}
            inventory = [dict(item) for item in prior.get("rareItems", []) if item["itemId"] in allowed and item["itemId"] not in touched] + inventory
        for item in inventory:
            key = item["itemId"]
            if key == "i70011" and key not in quotes:
                quotes[key] = {"gems":143, "at":"2026-12-29T07:19:31.242000+00:00"}
            if key in quotes:
                item["averageGemPrice"] = quotes[key]["gems"]
        _update_rare_drops(prior, account, inventory, observed, baseline_ids,
                           touched if payload.get("rareItemsPartial") is True else None)
        account["rareItems"] = inventory
        account["rareItemsSeenAt"] = observed.isoformat()
    _apply_drop_income(account)
    accounts[identity] = account
    return _aggregate_accounts(_share_rare_quotes(accounts, quotes, valuation_at or observed), quotes)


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




