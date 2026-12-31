"""Source-owned, read-only Home business Balance Sheet projection.

Never turns earned income into an asset twice, never adds a wallet balance to
revenue, and never writes an inferred bank opening or financial transaction.
"""
import re
from .rollercoin_coins import wallet_values, total_wallet_value
from .financial_core import (
    cents, number, maybe_number, normalize_lines, activity,
    phone_asset_rows, build_statement_rows, sum_business_rows, neb_journal_activity,
)
from .financial_balance_rows import financial_balance_rows, with_journal_equipment
from .financial_historical_ledger import movement_entries
from .reward_tracker import BOSS_GEM_AVERAGES, OUTLAND_IDS

def obj(value):
    return value if isinstance(value, dict) else {}


def arr(value):
    return value if isinstance(value, list) else []


def current_live_assets(settings, bitcoin_usd, neb_holding=None):
    feed = obj(settings.get("yield_project_latest_balance_feed_v1"))
    latest = {}
    for row in arr(feed.get("projects")):
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip().lower()
        amount = maybe_number(row.get("balanceUsd"))
        # Preserve all saved project holdings, including new providers.
        # Known dedicated trackers below override the general feed only when
        # they contain usable observations. Do not infer income from balances.
        if name == "grass":
            continue  # Removed provider must not reappear as a financial asset.
        if name and len(name) <= 100 and amount is not None and amount >= 0:
            latest[name] = amount
    quick = obj(settings.get("yield_project_quick_cache_v1"))
    loop = maybe_number(obj(quick.get("loopscaleSnapshot")).get("positionValueUsd"))
    if loop is not None:
        latest["loopscale"] = loop
    ratex = maybe_number(obj(quick.get("ratexSnapshot")).get("currentValueUsd"))
    if ratex is not None and ratex >= 0:
        latest["ratex"] = ratex
    for name, key in (
        ("salad", "project_income_salad_tracker_v1"),
        ("bixberry", "project_income_bixberry_tracker_v1"),
        ("unetwork", "project_income_unetwork_tracker_v1"),
        ("kryptex", "project_income_kryptex_tracker_v1"),
    ):
        tracker = obj(settings.get(key))
        current = maybe_number(tracker.get("currentBalance"))
        if current is not None and (tracker.get("initialized") or
                                    tracker.get("lastSyncedAt")):
            latest[name] = current
    pokeidle = obj(settings.get("pokeidle_tracker_observation_v1"))
    gems_value = maybe_number(pokeidle.get("balanceUsd"))
    # Add held rare items at the same recorded market averages as the
    # PokeIdle inventory page, not the cumulative income ledger.
    inventory_gems = 0.0
    inventory_seen = False
    quotes = obj(pokeidle.get("rareItemQuotes"))
    for account in obj(pokeidle.get("accounts")).values():
        account = obj(account)
        if not account.get("rareItemsSeenAt") or not isinstance(account.get("rareItems"), list):
            continue
        inventory_seen = True
        for item in account["rareItems"]:
            if not isinstance(item, dict):
                continue
            key, name = item.get("itemId"), item.get("name")
            if key not in OUTLAND_IDS and name not in BOSS_GEM_AVERAGES:
                continue
            qty = maybe_number(item.get("quantity"))
            price = maybe_number(obj(quotes.get(key)).get("gems"))
            if price is None:
                price = maybe_number(item.get("averageGemPrice"))
            if price is None:
                price = 36 if key == "i70012" else BOSS_GEM_AVERAGES.get(name)
            if qty is not None and qty > 0 and price is not None and price >= 0:
                inventory_gems += qty * price
    if inventory_seen or (pokeidle.get("lastSyncedAt") and gems_value is not None and gems_value >= 0):
        latest["pokeidle"] = round(max(0, gems_value or 0) + inventory_gems * .009, 6)
    roller = obj(settings.get("project_income_rollercoin_tracker_v2"))
    if any(row["syncedAt"] for row in wallet_values(roller).values()):
        latest["rollercoin"] = total_wallet_value(roller)
    # A confirmed Lulo withdrawal changed the *Financials reporting asset*
    # to zero. Keep the historical project ledger and performance unchanged.
    # The general project feed can still contain a pre-withdrawal holding.
    latest["lulo"] = 0
    if bitcoin_usd is not None:
        latest["btc"] = bitcoin_usd
    if neb_holding is not None:
        latest["neb"] = neb_holding["valueUsd"]
    return latest


def cash_opening(month, openings, journal, movements):
    values = obj(openings)
    direct = maybe_number(values.get(month))
    if direct is not None:
        return direct
    months = sorted(key for key in values
                    if re.fullmatch(r"\d{4}-\d{2}", str(key)) and
                    key < month and maybe_number(values[key]) is not None)
    if not months:
        return None
    start = months[-1]
    opening = maybe_number(values[start])
    manual = [entry for entry in arr(journal) if isinstance(entry, dict)]
    for entry in manual:
        date = str(entry.get("date") or "")[:7]
        if start <= date < month:
            opening += activity([entry], "cash")
    for movement in movements:
        if not isinstance(movement, dict):
            continue
        date = str(movement.get("date") or "")[:7]
        if not start <= date < month:
            continue
        is_fee = movement.get("type") in ("fee", "transaction_fee", "network_fee")
        amount = number(movement.get("amount"))
        duplicate = any(
            row.get("date") == movement.get("date") and
            abs(number(row.get("amount")) - amount) < .005 and
            row.get("creditAccount") == movement.get("from") and
            row.get("debitAccount") == (
                "fees" if is_fee else movement.get("to"))
            for row in manual)
        if duplicate:
            continue
        if movement.get("from") == "cash":
            opening -= amount
        if not is_fee and movement.get("to") == "cash":
            opening += amount
        if not is_fee and movement.get("from") == "cash":
            opening -= number(movement.get("feeUsd"))
    return cents(opening)


def payable_opening(month, journal):
    return cents(sum(
        -activity([entry], "payable") for entry in arr(journal)
        if isinstance(entry, dict) and str(entry.get("date") or "")[:7] < month
    ))


def neb_opening_adjustment(month, journal):
    return neb_journal_activity([
        entry for entry in journal if isinstance(entry, dict)
        and entry.get("date") and str(entry["date"])[:7] < month
    ])


def financial_statement_openings(settings, month):
    """Read-only statement openings from persisted, authenticated settings.

    Browser-provided openings are never accepted as evidence. A missing cash
    opening remains unknown; unpaid amounts use historical posted payable
    activity. The function never writes or synthesizes bank balances.
    """
    source = obj(settings)
    journal = arr(source.get("financials_journal_v1"))
    approved = source.get("financials_confirmed_movements_v1")
    movements = (list(approved.values()) if isinstance(approved, dict)
                 else arr(approved))
    return {
        "cashOpening": cash_opening(
            month, source.get("financials_bank_openings_v1"),
            journal, movements),
        "payableOpening": payable_opening(month, journal),
        "nebOpeningAdjustment": neb_opening_adjustment(month, journal),
    }


def home_business_snapshot(settings, month, bitcoin_usd=None, neb_holding=None, *, as_of=None):
    records = obj(settings.get("monthly_business_changes_v1"))
    journal = arr(settings.get("financials_journal_v1"))
    hardware = arr(settings.get("hardware_payback_devices_v1"))
    phones = arr(settings.get("financials_unetwork_business_phones_v1"))
    closed = obj(settings.get("financials_month_closes_v1"))
    saved = obj(closed.get(month))
    live = current_live_assets(settings, bitcoin_usd, neb_holding)
    if isinstance(saved.get("rows"), list):
        business = sum_business_rows(saved["rows"])
        return {"sourceOfCalculation": "backend-home-business",
                "month": month, "business": business, "live": live,
                "source": "locked-month-rows",
                "complete": (not business["incomplete"] and
                             not business["liabilitiesIncomplete"]),
                "bitcoinIncluded": bitcoin_usd is not None}
    base = financial_balance_rows(month, records, live, hardware, month)
    if not obj(records.get(month)).get("locked"):
        base += phone_asset_rows(phones, month)
    base = with_journal_equipment(
        base, journal, month, bool(obj(records.get(month)).get("locked")), as_of=as_of,
    )
    manual = [entry for entry in journal if isinstance(entry, dict) and
              str(entry.get("date") or "").startswith(month)]
    approved = settings.get("financials_confirmed_movements_v1")
    moves = list(approved.values()) if isinstance(approved, dict) else arr(approved)
    posted_ids = {entry.get("movementSourceId") for entry in manual
                  if entry.get("movementSourceId")}
    projected = movement_entries(moves, month, posted_ids, manual)
    estimates = obj(obj(settings.get("financials_power_estimates_v1")).get(month))
    saved_expense = maybe_number(obj(records.get(month)).get("expenses"))
    actual_power = any(activity([entry], "electric") > 0 for entry in manual)
    # Free power for mining from November 2026 onward is the user's booked
    # accounting policy. Earlier months use the saved nominal estimate only.
    power = 0 if (month >= "2026-11" or actual_power or
                  (saved_expense is not None and saved_expense > 0)) else (
                  maybe_number(estimates.get("cost")) or 0)
    power_entries = []
    if power > 0:
        power_entries.append({
            "id": "auto-power-estimate:" + month, "date": month + "-28",
            "automatic": True,
            "lines": [
                {"account": "electric", "debit": cents(power), "credit": 0},
                {"account": "payable", "debit": 0, "credit": cents(power)},
            ],
        })
    statement = build_statement_rows(
        base, [{**entry, "lines": normalize_lines(entry)} for entry in manual] +
        projected + power_entries,
        cash_opening(month, settings.get("financials_bank_openings_v1"),
                     journal, moves), payable_opening(month, journal),
        neb_opening_adjustment(month, journal))
    business = sum_business_rows(statement)
    # Unknown balances remain unknown: never replace missing wallet evidence
    # with a manufactured zero.
    return {
        "sourceOfCalculation": "backend-home-business",
        "month": month, "business": business, "live": live,
        "source": "saved-financial-ledger-and-provider-observations",
        "complete": (not business["incomplete"] and
                     not business["liabilitiesIncomplete"]),
        "bitcoinIncluded": bitcoin_usd is not None,
    }
