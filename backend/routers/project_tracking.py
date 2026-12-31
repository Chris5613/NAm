"""Authenticated project balance ingestion, validation and recovery candidates.

Readings are reference data, not independently verified rewards. Currency-price
moves and transfers must never be silently recorded as mining earnings.
"""
import asyncio
from urllib.parse import quote as url_quote
from datetime import datetime, timezone
import re
from math import isfinite
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import current_user
from ..bixberry import KEY as BIXBERRY_KEY, observe as observe_bixberry
from datetime import timedelta
from fastapi import Header
import hashlib
import secrets
import hmac
from ..db import get_db
from ..models import Setting, User, Wallet, Project, ProjectTransaction
from ..project_accounting import portfolio_summary, daily_income_summary, monotonic_daily_sources
from ..earnings_dashboard import (
    build_backend_earnings_dashboard, compare_monthly_snapshot,
    TRACKERS as DASHBOARD_TRACKERS,
)
from ..hardware_credit_audit import hardware_credit_audit
from ..hardware_payback_lifetime import build_lifetime_hardware_payback
from ..hardware_checkpoint_preview import preview_hardware_edit, HardwareEditConflict
from ..project_freshness import is_project_stale
from ..project_feed_sources import PROVIDER_TRACKERS, from_tracker
from ..crypto_dashboard_snapshot import crypto_dashboard_snapshot
from ..bitcoin_valuation import wallet_evidence, combine_crypto_valuation
from ..provider_stats import current_keys, provider_stats, rollercoin_stats
from ..provider_monthly_income import monthly_provider_income
from ..reward_tracker import overlay_pokeidle_income, apply_confirmed_pokeidle_drop
from ..minocraft import KEY as MINOCRAFT_KEY, merge_minocraft, sol_snapshot, overlay_income as overlay_minocraft_income
from ..rollercoin_gap_allocation import corrected_rollercoin_day
from ..rollercoin_wallet_observations import observe_wallet, TRACKER as ROLLERCOIN_TRACKER_KEY
from .resources import lock_setting_key
from ..financial_current_journal import current_financial_ledger
from ..financial_close_readiness import financial_close_readiness
from ..financial_historical_ledger import (historical_trial_balance, persisted_historical_trial_inputs,
                                           HISTORICAL_SOURCE_KEYS)
from ..home_business_snapshot import financial_statement_openings, home_business_snapshot
from ..private_accounting import private_accounting_profile
from .market import acurast_price_usd, cached_get, neb_price
from ..financial_core import evaluate_statement, calculate_net_worth, project_break_even, phone_asset_rows, sum_business_rows
from ..persisted_income_snapshot import source_income_history, project_history_rows
from ..manual_income_history import manual_income_for_user
from ..financial_balance_rows import financial_balance_rows, with_journal_equipment
from ..monthly_snapshot_guard import guard_monthly_snapshots
from ..legacy_income_reconciliation import confirmed_november_sources
from ..lifetime_income import (lifetime_earned_from_snapshots, chart_history_with_booked_months,
                               lifetime_earned_from_history,
                               reconcile_rollercoin_lifetime_display)
from ..integration_audit import audit_integration_settings
from ..cross_page_integrity import cross_page_integrity
from ..kryptex_earnings_audit import reconcile_kryptex_rewards, audit_kryptex_days

router = APIRouter(prefix="/api/project-tracking", tags=["project tracking"])
LATEST_KEY = "yield_project_latest_balance_feed_v1"
ALERT_KEY = "yield_project_sync_alerts_v1"
BACKUP_PREFIX = "yield_project_balance_backup_"
KRYPTEX_MACHINES_KEY = "yield_kryptex_machine_snapshots_v1"
KRYPTEX_TRACKER_KEY = "project_income_kryptex_tracker_v1"
KRYPTEX_MACHINE_STALE_SECONDS = 5 * 60
KRYPTEX_MACHINE_RETENTION_SECONDS = 24 * 60 * 60
ACURAST_BALANCE_KEY = "acurast_balance_v1"
ACURAST_DAILY_PREFIX = "acurast_daily_balance_v1_"
ACURAST_OPENING_KEY = "acurast_opening_earnings_v1"


NEB_WITHDRAWAL_KEY = "project_neb_withdrawal_v1"
RABID_EARNINGS_PREFIX = "yield_rabid_daily_earned_v1_"
NEB_PAYOUT_START_DAY = "2026-12-01"
RABID_POOL_API = "https://pool.rabidmining.com/api/pool/"


async def read_rabid_pool(path):
    try:
        result = await cached_get("rabid:" + path, RABID_POOL_API + path, {}, timeout=5)
    except (HTTPException, ValueError):
        return None
    return result if isinstance(result, dict) else None


async def rabid_neb_miner(address):
    return await read_rabid_pool("neb/miner/" + url_quote(address, safe=""))


def neb_paid_units_by_day(miner, today):
    payouts = miner.get("payouts") if miner and miner.get("known") else None
    if not isinstance(payouts, list):
        return {}
    pacific = ZoneInfo("America/Los_Angeles")
    totals = {today: 0}
    for payout in payouts:
        if not isinstance(payout, dict):
            return {}
        if payout.get("status") not in ("sent", "confirmed"):
            continue
        created = number(payout.get("created_unix"))
        if created is None or created <= 0:
            return {}
        try:
            payout_day = datetime.fromtimestamp(created, pacific).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return {}
        if not NEB_PAYOUT_START_DAY <= payout_day <= today:
            continue
        units = payout.get("amount_planck")
        if type(units) is not int or units < 0:
            return {}
        totals[payout_day] = totals.get(payout_day, 0) + units
    return totals


def prl_reward_units(miner, day):
    rewards = miner.get("block_history") if miner and miner.get("known") else None
    if not isinstance(rewards, list):
        return None
    start = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("America/Los_Angeles"))
    start_time, end_time = start.timestamp(), (start + timedelta(days=1)).timestamp()
    total = 0
    for reward in rewards:
        if not isinstance(reward, dict):
            return None
        if reward.get("status") in ("orphan", "orphaned", "rejected", "invalid"):
            continue
        found = number(reward.get("found_unix"))
        if not found or found < 0:
            return None
        if start_time <= found < end_time:
            amount = reward.get("amount_sats")
            if type(amount) is not int or amount < 0:
                return None
            total += amount
    return total


async def read_rabid_earnings_inputs(user, day, *, include_prl=True):
    profile = private_accounting_profile()
    neb_address = profile.get("rabidNebAddress")
    rental_neb_address = profile.get("rabidRentalNebAddress")
    if neb_address and rental_neb_address and neb_address.lower() == rental_neb_address.lower():
        rental_neb_address = None
    prl_address = profile.get("rabidPrlAddress") if include_prl else None
    inputs_by_day = {day: {}}

    async def neb():
        wallets = [(label, address) for label, address in (
            ("NEB_PAID", neb_address), ("NEB_RENTALS", rental_neb_address),
        ) if address]
        if not wallets:
            return
        price, *miners = await asyncio.gather(
            neb_price(user), *(rabid_neb_miner(address) for _, address in wallets),
        )
        usd_price = (price.get("quote") or {}).get("price")
        for (label, _), miner in zip(wallets, miners):
            for payout_day, units in neb_paid_units_by_day(miner, day).items():
                if label == "NEB_PAID" or units > 0:
                    inputs_by_day.setdefault(payout_day, {})[label] = (units, usd_price)

    async def prl():
        miner, summary = await asyncio.gather(
            read_rabid_pool("prl/miner/" + url_quote(prl_address, safe="")),
            read_rabid_pool("prl/summary"),
        )
        config = (summary or {}).get("config")
        price = config.get("prl_usd") if isinstance(config, dict) else None
        units = prl_reward_units(miner, day)
        inputs_by_day[day]["PRL"] = (units, price)

    await asyncio.gather(neb(), *([prl()] if prl_address else []))
    return inputs_by_day


def accrue_rabid_earnings(saved, inputs):
    updated = dict(saved)
    for coin, (units, raw_price) in inputs.items():
        previous = saved.get(coin, {"units": 0, "usd": 0})
        if units is None or (coin in saved and units <= previous["units"]):
            continue
        delta = units - previous["units"]
        price = number(raw_price)
        if delta and (price is None or price <= 0):
            continue
        usd = previous["usd"] + delta / 100_000_000 * (price or 0)
        if isfinite(usd):
            updated[coin] = {"units": units, "usd": usd}
    # The payout window supersedes the old truncated credit window.
    if "NEB_PAID" in updated:
        updated.pop("NEB", None)
    return updated


async def refresh_rabid_earnings(user, db, day, *, include_prl=True):
    inputs_by_day = await read_rabid_earnings_inputs(user, day, include_prl=include_prl)
    changed = {}
    for payout_day, inputs in inputs_by_day.items():
        if not inputs:
            continue
        key = RABID_EARNINGS_PREFIX + payout_day
        saved = setting(db, user.id, key) or {}
        if accrue_rabid_earnings(saved, inputs) != saved:
            changed[key] = inputs
    if not changed:
        return

    # Concurrent refreshes must only price each increase in credited units once.
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    for key, inputs in changed.items():
        saved = db.scalar(select(Setting.value).where(
            Setting.user_id == user.id, Setting.key == key,
        )) or {}
        updated = accrue_rabid_earnings(saved, inputs)
        if updated != saved:
            save_setting(db, user.id, key, updated)
    db.commit()


def recorded_rabid_earnings(db, user_id, start, end):
    rows = db.execute(select(Setting.key, Setting.value).where(
        Setting.user_id == user_id,
        Setting.key >= RABID_EARNINGS_PREFIX + start,
        Setting.key <= RABID_EARNINGS_PREFIX + end,
    )).all()
    mining, rentals = {}, {}
    for key, saved in rows:
        day = key.removeprefix(RABID_EARNINGS_PREFIX)
        mining_values = [coin["usd"] for name, coin in saved.items() if name != "NEB_RENTALS"]
        if mining_values:
            mining[day] = round(sum(mining_values), 8)
        if "NEB_RENTALS" in saved:
            rentals[day] = round(saved["NEB_RENTALS"]["usd"], 8)
    return mining, rentals


def neb_paid_planck(miner):
    paid = miner.get("paid_planck") if miner and miner.get("known") else None
    return paid if type(paid) is int and 0 <= paid <= 2**53 - 1 else None


def neb_withdrawn_planck(db, user_id, address):
    saved = setting(db, user_id, NEB_WITHDRAWAL_KEY)
    if not isinstance(saved, dict) or saved.get("address") != address:
        return 0
    paid = saved.get("paidPlanck")
    return paid if type(paid) is int and 0 <= paid <= 2**53 - 1 else 0


@router.get("/rabid-neb")
async def read_rabid_neb(
    response: Response, user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict:
    """Read the configured NEB miner and its tracked-balance checkpoint."""
    response.headers["Cache-Control"] = "private, no-store"
    address = private_accounting_profile()["rabidNebAddress"]
    miner = await rabid_neb_miner(address) if address else None
    return {
        "miner": miner,
        "withdrawnPlanck": neb_withdrawn_planck(db, user.id, address) if address else 0,
    }


@router.post("/rabid-neb/withdraw")
async def record_neb_withdrawal(
    user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict:
    """Reset the project card from the pool's cumulative paid counter."""
    address = private_accounting_profile()["rabidNebAddress"]
    paid = neb_paid_planck(await rabid_neb_miner(address)) if address else None
    if paid is None:
        raise HTTPException(503, "The confirmed NEB balance is unavailable. Try again when the pool reconnects.")
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    previous = neb_withdrawn_planck(db, user.id, address)
    withdrawn = max(previous, paid)
    if withdrawn > previous:
        save_setting(db, user.id, NEB_WITHDRAWAL_KEY, {"address": address, "paidPlanck": withdrawn})
    db.commit()
    return {"withdrawnPlanck": withdrawn}


async def neb_holding(user):
    address = private_accounting_profile()["rabidNebAddress"]
    if not address:
        return None
    miner, price = await asyncio.gather(rabid_neb_miner(address), neb_price(user))
    # Use Passive Income's cumulative Paid amount for the NEB asset.
    planck = neb_paid_planck(miner)
    quantity = planck / 100_000_000 if planck is not None else None
    quote = price.get("quote")
    value = quantity * quote["price"] if quantity is not None and quote else (
        0 if quantity == 0 else None
    )
    return {"quantity": quantity, "valueUsd": value}


def setting(db: Session, uid: int, key: str) -> Any:
    row = db.scalar(select(Setting).where(Setting.user_id == uid, Setting.key == key))
    return apply_confirmed_pokeidle_drop(row.value, uid) if row and key == "pokeidle_tracker_observation_v1" else (row.value if row else None)


def save_setting(db: Session, uid: int, key: str, value: Any) -> None:
    row = db.scalar(select(Setting).where(Setting.user_id == uid, Setting.key == key))
    if row is None:
        db.add(Setting(user_id=uid, key=key, value=value))
    else:
        row.value = value


def timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    except (TypeError, ValueError):
        return None


def number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if isfinite(result) else None
    except (ValueError, TypeError):
        return None


def validate_item(item: dict, old: dict | None, now: datetime) -> dict | None:
    project_id = str(item.get("id") or "")[:128]
    if not project_id:
        return None
    prior = old or {}
    synced_at = timestamp(item.get("sourceLastSyncedAt"))
    prior_synced_at = timestamp(prior.get("sourceLastSyncedAt"))
    balance = number(item.get("balanceUsd"))
    # Reject a missing, future-dated, or regressed source reading, but keep
    # existing last good data. Zero is legitimate only with a fresh reading.
    if balance is None or balance < 0 or (
        synced_at and synced_at > now
    ) or (prior_synced_at and (synced_at is None or synced_at < prior_synced_at)):
        return prior or None
    if balance == 0 and synced_at is None and number(prior.get("balanceUsd")) not in (None, 0):
        return prior
    # Identical source timestamps carry no new provider observation. Ignore
    # changed amounts from stale tabs, while still accepting deliberate
    # inactive/active metadata edits and repricing verified RollerCoin TRX.
    if prior_synced_at and synced_at == prior_synced_at:
        prior_balance = number(prior.get("balanceUsd"))
        if prior_balance is not None and abs(balance - prior_balance) > 0.00000001:
            prev_trx = number(prior.get("balanceTrx"))
            next_trx = number(item.get("balanceTrx"))
            next_price = number(item.get("trxUsdPrice"))
            price_only = (
                project_id == "rollercoin-project" and
                prev_trx is not None and next_trx is not None and
                abs(prev_trx - next_trx) < 0.00000001 and
                next_price is not None and next_price > 0
            )
            # Minocraft comes exclusively from its canonical server-owned
            # tracker (from_tracker), so SOL-only migration/repricing is safe
            # even without a new wallet quantity timestamp.
            if project_id == "minocraft-project" and item.get("balanceSource") == "backend-provider-tracker":
                pass
            else:
                balance = round(next_trx * next_price, 8) if price_only else prior_balance
    normalized = {
        "id": project_id,
        "name": str(item.get("name") or project_id)[:128],
        "balanceUsd": balance,
        "inactive": bool(item.get("inactive", False)),
        "sourceLastSyncedAt": synced_at.isoformat() if synced_at else None,
        "observedAt": now.isoformat(),
        "requiresLiveSync": bool(item.get("requiresLiveSync", False)),
        "stale": False,  # Recompute after normalizing inactive/source metadata.
    }
    for attr in ("balanceTrx", "trxUsdPrice", "lifetimeEarnedUsd"):
        val = number(item.get(attr))
        if val is not None and val >= 0:
            normalized[attr] = val
    assets = item.get("assetBalances")
    if isinstance(assets, list):
        normalized["assetBalances"] = [
            {
                "symbol": str(a.get("symbol") or "")[:32],
                "amount": number(a.get("amount")),
                "balanceUsd": number(a.get("balanceUsd")),
            }
            for a in assets[:100] if isinstance(a, dict)
        ]
    normalized["stale"] = is_project_stale(normalized, now)
    normalized["balanceSource"] = str(item.get("balanceSource") or "validated-project-observation")[:64]
    return normalized


def _kryptex_miners(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        return []
    cleaned = []
    numeric_fields = (
        "hashrate", "profitability_usd_day", "accepted_shares", "rejected_shares",
        "temperature_c", "power_w", "fan_percent",
    )
    text_fields = ("device", "device_type", "miner", "coin", "algorithm", "state")
    for item in raw[:128]:
        if not isinstance(item, dict):
            continue
        row: dict[str, Any] = {}
        for field in text_fields:
            if item.get(field) is not None:
                row[field] = str(item.get(field))[:160]
        for field in numeric_fields:
            value = number(item.get(field))
            if value is not None:
                row[field] = value
        cleaned.append(row)
    return cleaned


def _kryptex_machine_record(payload: dict, now: datetime) -> tuple[str, dict, dict]:
    machine = payload.get("machine") if isinstance(payload.get("machine"), dict) else {}
    machine_id = str(machine.get("id") or "legacy").strip()[:128]
    if not machine_id:
        raise HTTPException(status_code=422, detail="Kryptex machine ID is required.")
    status = payload.get("status")
    if not isinstance(status, dict):
        raise HTTPException(status_code=422, detail="Kryptex status is required.")

    profitability = number(status.get("profitability_usd_day"))
    balance = number(status.get("balance_usd"))
    withdrawable = number(status.get("withdrawable_usd"))
    if profitability is None or profitability < 0:
        raise HTTPException(status_code=422, detail="Invalid Kryptex profitability.")
    if balance is not None and balance < 0:
        raise HTTPException(status_code=422, detail="Invalid Kryptex balance.")
    if withdrawable is not None and withdrawable < 0:
        raise HTTPException(status_code=422, detail="Invalid Kryptex withdrawable balance.")

    received = now.isoformat()
    record = {
        "id": machine_id,
        "name": str(machine.get("name") or "Kryptex PC")[:128],
        "serverReceivedAt": received,
        # Keep the client timestamp for diagnostics only. It never determines
        # freshness, so clock skew between mining PCs cannot evict a machine.
        "clientObservedAt": str(payload.get("synced_at") or "")[:64] or None,
        "profitabilityUsdDay": profitability,
        "miners": _kryptex_miners(status.get("miners")),
    }
    account_status = {
        "balanceUsd": balance,
        "withdrawableUsd": withdrawable,
        "serverReceivedAt": received,
    }
    return machine_id, record, account_status


def _kryptex_aggregate(saved: Any, now: datetime) -> dict:
    root = saved if isinstance(saved, dict) else {}
    machines = root.get("machines") if isinstance(root.get("machines"), dict) else {}
    active = []
    for machine_id, raw in machines.items():
        if not isinstance(raw, dict):
            continue
        seen = timestamp(raw.get("serverReceivedAt"))
        if seen is None:
            continue
        age = (now - seen).total_seconds()
        if 0 <= age <= KRYPTEX_MACHINE_STALE_SECONDS:
            active.append({**raw, "id": str(machine_id)})

    active.sort(key=lambda row: str(row.get("id") or ""))
    miners = []
    for machine in active:
        for miner in machine.get("miners") or []:
            if isinstance(miner, dict):
                miners.append({
                    **miner,
                    "machine_id": machine.get("id"),
                    "machine_name": machine.get("name") or "Kryptex PC",
                })

    latest = root.get("latestAccountStatus")
    latest = latest if isinstance(latest, dict) else {}
    profitability = sum(max(0.0, number(row.get("profitabilityUsdDay")) or 0.0) for row in active)
    return {
        "status": {
            "balance_usd": max(0.0, number(latest.get("balanceUsd")) or 0.0),
            "withdrawable_usd": max(0.0, number(latest.get("withdrawableUsd")) or 0.0),
            "profitability_usd_day": round(profitability, 8),
            "miners": miners,
        },
        "machine_count": len(active),
        "machines": [
            {
                "id": row.get("id"),
                "name": row.get("name"),
                "last_seen_at": row.get("serverReceivedAt"),
                "profitability_usd_day": max(0.0, number(row.get("profitabilityUsdDay")) or 0.0),
            }
            for row in active
        ],
        "received_at": latest.get("serverReceivedAt"),
    }


@router.post("/rollercoin/wallet")
async def receive_rollercoin_wallet(
    payload: dict, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Accept an extension reading and increment only the saved wallet anchor."""
    lock_setting_key(db, user.id, ROLLERCOIN_TRACKER_KEY)
    current = setting(db, user.id, ROLLERCOIN_TRACKER_KEY)
    try:
        next_tracker = observe_wallet(current, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if next_tracker != current:
        save_setting(db, user.id, ROLLERCOIN_TRACKER_KEY, next_tracker)
        db.commit()
    return {"ok": True, "changed": next_tracker != current}


@router.post("/kryptex/machine")
async def receive_kryptex_machine(
    payload: dict, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Merge an earnings chart, a mining PC snapshot, or both."""
    now = datetime.now(timezone.utc)
    earnings = payload.get("earnings")
    earnings = earnings if isinstance(earnings, dict) else {}
    status = payload.get("status")
    if status is None and not any(
        isinstance(earnings.get(key), dict) and earnings[key]
        for key in ("daily_sats", "daily_usd", "worker_chart")
    ):
        raise HTTPException(status_code=422, detail="Kryptex status or earnings are required.")

    # Serialize updates to the machine snapshots and the account earnings.
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    saved = setting(db, user.id, KRYPTEX_MACHINES_KEY)
    saved = saved if isinstance(saved, dict) else {}
    if status is not None:
        machine_id, record, account_status = _kryptex_machine_record(payload, now)
        existing = saved.get("machines") if isinstance(saved.get("machines"), dict) else {}
        machines = dict(existing)
        machines[machine_id] = record

        # Bound durable telemetry while keeping a useful offline history.
        retained = {}
        for key, value in machines.items():
            if not isinstance(value, dict):
                continue
            seen = timestamp(value.get("serverReceivedAt"))
            if seen is not None and 0 <= (now - seen).total_seconds() <= KRYPTEX_MACHINE_RETENTION_SECONDS:
                retained[str(key)] = value
        if len(retained) > 32:
            retained = dict(sorted(
                retained.items(),
                key=lambda item: str(item[1].get("serverReceivedAt") or ""),
                reverse=True,
            )[:32])

        saved = {
            "machines": retained,
            "latestAccountStatus": account_status,
            "updatedAt": now.isoformat(),
        }
        save_setting(db, user.id, KRYPTEX_MACHINES_KEY, saved)
    aggregate = _kryptex_aggregate(saved, now)

    # Preserve dated earnings/account history, but make live machine telemetry
    # server-owned so every browser receives exactly the same combined rate.
    tracker = setting(db, user.id, KRYPTEX_TRACKER_KEY)
    tracker = dict(tracker) if isinstance(tracker, dict) else {}

    # The account earnings chart is account-wide, not machine-specific. Merge
    # it here under the same lock so PC 1 and PC 2 cannot race tracker history.
    # Dated satoshi observations are retained even when BTC conversion is
    # missing. Only positive confirmed daily USD rewards count as income.
    # Existing records never decrease when BTC/USD falls.
    # The extension's rolling hourly chart can later supply only a partial
    # reading for a historical day. Preserve the six independently verified
    # full-day satoshi rewards from the prior audited recovery.
    recovery = setting(db, user.id, "kryptex_recovery_verified_2026_11_01_06_v1")
    if isinstance(recovery, dict) and isinstance(recovery.get("days"), dict):
        sats_history = dict(tracker.get("kryptexMiningSatsDaily") or {})
        for day, row in recovery["days"].items():
            sats = number(row.get("minedSats")) if isinstance(row, dict) else None
            if sats is not None and sats >= 0:
                sats_history[day] = max(
                    sats, number(sats_history.get(day)) or 0
                )
        tracker["kryptexMiningSatsDaily"] = sats_history
    reward_reconciliation = reconcile_kryptex_rewards(tracker, earnings, now)

    tracker.update(reward_reconciliation)
    if status is not None:
        tracker.update({
            "initialized": True,
            "currentBalance": aggregate["status"]["balance_usd"],
            "lastBalance": aggregate["status"]["balance_usd"],
            "withdrawableUsd": aggregate["status"]["withdrawable_usd"],
            "profitabilityUsdDay": aggregate["status"]["profitability_usd_day"],
            "miners": aggregate["status"]["miners"],
            "activeMachineCount": aggregate["machine_count"],
            "reachable": aggregate["machine_count"] > 0,
            "lastSyncedAt": now.isoformat(),
        })
    save_setting(db, user.id, KRYPTEX_TRACKER_KEY, tracker)
    db.commit()
    return {**aggregate, "tracker": tracker}


@router.get("/integration-audit")
async def project_integration_audit(
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Authenticated, read-only snapshot of cross-page/provider invariants."""
    keys = (
        "project_income_kryptex_tracker_v1",
        BIXBERRY_KEY,
        ACURAST_OPENING_KEY,
        "project_income_salad_tracker_v1",
        "project_income_rollercoin_tracker_v2",
        "project_income_unetwork_tracker_v1",
        "yield_monthly_snapshots_v1",
        "yield_backend_source_wallets_v1",
        "yield_backend_source_snapshots_v1",
        "financials_journal_v1",
        "monthly_business_changes_v1",
        "daily_net_worth_baseline_pst",
        "daily_category_baseline_pst",
        "monthly_net_worth_history_v2",
        "financial_core_parity_v1",
        "hardware_payback_devices_v1",
        "yield_project_latest_balance_feed_v1",
        "project_income_portfolio_summary_v1",
        "networth_crypto_cache",
        "passive_income_monthly_chart_total_v1",
        "kryptex_recovery_verified_2026_11_01_06_v1",
    )
    rows = db.scalars(
        select(Setting).where(Setting.user_id == user.id, Setting.key.in_(keys))
    ).all()
    return audit_integration_settings({row.key: row.value for row in rows})


@router.get("/cross-page-integrity")
async def read_cross_page_integrity(
    response: Response, user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Full read-only integrity report from the same persisted page sources.

    Never adjusts earned income, historical closes, wallets, journal entries
    or device checkpoints. Inactive portfolios and repeated device credits
    are reported separately from genuine source mismatches.
    """
    now = datetime.now(timezone.utc)
    pacific = now.astimezone(ZoneInfo("America/Los_Angeles"))
    month, day = pacific.strftime("%Y-%m"), pacific.strftime("%Y-%m-%d")
    keys = (
        "yield_monthly_snapshots_v1",
        "yield_project_latest_balance_feed_v1",
        "project_income_portfolio_summary_v1",
        "monthly_business_changes_v1",
        "financials_journal_v1",
        "financials_month_closes_v1",
        "financials_bank_openings_v1",
        "financials_confirmed_movements_v1",
        "financials_power_estimates_v1",
        "financials_unetwork_business_phones_v1",
        "hardware_payback_devices_v1",
        "yield_project_quick_cache_v1",
        BIXBERRY_KEY,
        "project_income_salad_tracker_v1",
        "project_income_unetwork_tracker_v1",
        "project_income_kryptex_tracker_v1",
        "project_income_rollercoin_tracker_v2",
    )
    stored = db.scalars(select(Setting).where(
        Setting.user_id == user.id, Setting.key.in_(keys)
    )).all()
    values = {row.key: row.value for row in stored}
    dates = []
    from datetime import date
    for row in values.get("hardware_payback_devices_v1") or []:
        if not isinstance(row, dict):
            continue
        try:
            start = date.fromisoformat(str(row.get("earningsStartDay") or ""))
            if start <= pacific.date() and (pacific.date() - start).days <= 1096:
                dates.append(start)
        except (TypeError, ValueError):
            continue
    earliest = min(dates) if dates else pacific.date()
    prefix = "yield_server_daily_income_"
    daily_rows = db.scalars(select(Setting).where(
        Setting.user_id == user.id,
        Setting.key >= prefix + earliest.isoformat(),
        Setting.key <= prefix + day,
    )).all()
    daily = {
        row.key.removeprefix(prefix): row.value
        for row in daily_rows if isinstance(row.value, dict)
    }
    source_months = await source_owned_income_history(user=user, db=db)
    trackers = {name: values.get(key) or {}
                for name, key in DASHBOARD_TRACKERS.items()}
    live_kryptex = _kryptex_aggregate(
        setting(db, user.id, KRYPTEX_MACHINES_KEY), now)
    current_daily = (
        live_kryptex["status"]["profitability_usd_day"]
        if live_kryptex["machine_count"] > 0 else None
    )
    valuation = await bitcoin_valuation(response, user, db)
    bitcoin_usd = (valuation.get("bitcoin") or {}).get("valueUsd")
    rabid_daily, rental_neb_daily = recorded_rabid_earnings(
        db, user.id, earliest.isoformat(), day,
    )
    report = cross_page_integrity(
        values, month, day, bitcoin_usd,
        source_months.get("months"), daily, trackers,
        current_kryptex_daily=current_daily,
        neb_holding=await neb_holding(user),
        rabid_daily_usd=rabid_daily, rental_neb_daily_usd=rental_neb_daily,
        acurast_opening=values.get(ACURAST_OPENING_KEY),
        acurast_daily_usd=recorded_acurast_earnings(
            db, user.id, earliest.isoformat(), day,
            setting(db, user.id, ACURAST_BALANCE_KEY), values.get(ACURAST_OPENING_KEY),
        ),
    )
    response.headers["Cache-Control"] = "private, no-store"
    return {**report, "calculatedAt": now.isoformat()}


@router.get("/kryptex/earnings-audit")
async def kryptex_earnings_audit(
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Read-only last-30-day health check for dated Kryptex mining rewards."""
    now = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).date()
    from datetime import timedelta
    saved = setting(db, user.id, KRYPTEX_TRACKER_KEY)
    tracker = saved if isinstance(saved, dict) else {}
    rows = audit_kryptex_days(tracker, (now - timedelta(days=29)).isoformat(), now.isoformat())
    review_days = [row["date"] for row in rows if row["status"] == "needs-review"]
    return {
        "checkedThrough": now.isoformat(),
        "days": rows,
        "needsReview": review_days,
        "confirmedDays": sum(row["confirmed"] for row in rows),
        "lastChartSyncAt": tracker.get("kryptexLastChartSyncAt"),
    }


@router.get("/kryptex/aggregate")
async def read_kryptex_aggregate(
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    aggregate = _kryptex_aggregate(
        setting(db, user.id, KRYPTEX_MACHINES_KEY), datetime.now(timezone.utc)
    )
    tracker = setting(db, user.id, KRYPTEX_TRACKER_KEY)
    return {**aggregate, "tracker": tracker if isinstance(tracker, dict) else {}}


@router.put("/latest")
async def receive_latest(payload: dict, user: User = Depends(current_user),
                         db: Session = Depends(get_db)) -> dict:
    now = datetime.now(timezone.utc)
    # Serialize concurrent browser tabs. Read the freshest persisted feed
    # under an account lock before merging independent source readings.
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    old = setting(db, user.id, LATEST_KEY)
    old = old if isinstance(old, dict) else {}
    previous = {str(p.get("id")): p for p in old.get("projects", [])
                if isinstance(p, dict) and p.get("id")}
    incoming = payload.get("projects")
    if not isinstance(incoming, list):
        return {"status": "ignored", "reason": "invalid projects"}
    projects = dict(previous)
    # Each extension provider has one persisted backend source. A stale tab
    # cannot override its balance by sending a locally calculated aggregate.
    trackers = {
        project_id: setting(db, user.id, tracker_key)
        for project_id, tracker_key in PROVIDER_TRACKERS.items()
    }
    for item in incoming[:100]:
        if not isinstance(item, dict):
            continue
        source_item = from_tracker(item, trackers)
        if source_item is None:
            continue
        current = validate_item(source_item, projects.get(str(item.get("id"))), now)
        if current:
            projects[current["id"]] = current
    # Owner-confirmed Lulo withdrawal: the inactive reporting asset is zero,
    # regardless of an old browser's cached provider balance. Do not alter
    # provider observations, transactions, or booked earnings.
    inactive_config = setting(db, user.id, "yield_inactive_project_ids_v1")
    inactive_ids = set(inactive_config.get("ids", [])) if isinstance(inactive_config, dict) and isinstance(inactive_config.get("ids"), list) else set()
    # Re-evaluate all preserved rows, even when their next source reading has
    # not arrived. An inactive project must never appear in stale alerts.
    for project in projects.values():
        if (str(project.get("id", "")).startswith("lulo-project-")
                and project.get("id") in inactive_ids):
            project.update(balanceUsd=0, assetBalances=[], inactive=True,
                           balanceSource="owner-confirmed-withdrawal")
        project["stale"] = is_project_stale(project, now)
    stored = {"receivedAt": now.isoformat(), "projects": list(projects.values())}
    save_setting(db, user.id, LATEST_KEY, stored)
    stale = [p["id"] for p in projects.values() if p.get("stale")]
    save_setting(db, user.id, ALERT_KEY, {
        "lastCheckedAt": now.isoformat(), "staleProjects": stale,
        "lastGoodFeedAt": now.isoformat(),
    })
    computed = portfolio_summary(list(projects.values()))
    if computed["complete"]:
        # One authoritative writer of the saved Project Income summary; no
        # browser page can replace the provider sum with a local estimate.
        value = {
            "portfolioBalance": computed["totalUsd"],
            "activePortfolioBalance": computed["activeTotalUsd"],
            "activePositions": sum(1 for p in projects.values() if not p.get("inactive")),
            "projectCount": computed["projectCount"],
            "source": "backend-project-feed",
            "updatedAt": now.isoformat(),
        }
        save_setting(db, user.id, "project_income_portfolio_summary_v1", value)
    db.commit()
    return {"status": "ok", "staleProjects": stale,
            "portfolio": computed,
            "receivedAt": now.isoformat()}


def recorded_acurast_earnings(db, user_id, start, end, observation, opening):
    from datetime import date

    preceding_day = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    rows = db.execute(select(Setting.key, Setting.value).where(
        Setting.user_id == user_id,
        Setting.key >= ACURAST_DAILY_PREFIX + preceding_day,
        Setting.key <= ACURAST_DAILY_PREFIX + end,
    )).all()
    snapshots = {key.removeprefix(ACURAST_DAILY_PREFIX): value for key, value in rows}
    opening = opening or {}
    observation = observation or {}
    opening_day = opening.get("date")
    if opening_day and opening_day not in snapshots:
        snapshots[opening_day] = {"balanceAcu": observation.get("startingBalanceAcu")}

    observed = timestamp(observation.get("observedAt"))
    if observed:
        observed_day = observed.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
        snapshot = snapshots.setdefault(observed_day, observation.copy())
        balance = number(observation.get("balanceAcu"))
        usd = number(observation.get("balanceUsd"))
        if snapshot.get("priceUsd") is None and balance and usd is not None:
            snapshot["priceUsd"] = usd / balance

    earnings = {}
    for day, snapshot in snapshots.items():
        if not start <= day <= end:
            continue
        prior_day = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        prior = number(snapshots.get(prior_day, {}).get("balanceAcu"))
        balance = number(snapshot.get("balanceAcu"))
        price = number(snapshot.get("priceUsd"))
        if prior is not None and balance is not None and price is not None:
            earnings[day] = round(max(0, balance - prior) * price, 8)
    return earnings


@router.post("/acurast/observe")
async def receive_acurast_balance(
    payload: dict, user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict:
    balance = number(payload.get("balanceAcu"))
    observed = timestamp(payload.get("observedAt"))
    now = datetime.now(timezone.utc)
    if balance is None or balance < 0 or not observed or not (
        now - timedelta(minutes=5) <= observed <= now + timedelta(seconds=30)
    ):
        raise HTTPException(status_code=422, detail="A recent ACU balance is required.")
    price = await acurast_price_usd()
    pacific = ZoneInfo("America/Los_Angeles")
    day = observed.astimezone(pacific).date().isoformat()
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    previous = setting(db, user.id, ACURAST_BALANCE_KEY) or {}
    prior_observation = timestamp(previous.get("observedAt"))
    if prior_observation is None or observed > prior_observation:
        if prior_observation:
            prior_day = prior_observation.astimezone(pacific).date().isoformat()
            prior_key = ACURAST_DAILY_PREFIX + prior_day
            if prior_day != day and setting(db, user.id, prior_key) is None:
                save_setting(db, user.id, prior_key, previous)
        day_key = ACURAST_DAILY_PREFIX + day
        previous_daily = setting(db, user.id, day_key) or {}
        save_setting(db, user.id, day_key, {
            "balanceAcu": balance,
            "priceUsd": price if price is not None else previous_daily.get("priceUsd"),
        })
        save_setting(db, user.id, ACURAST_BALANCE_KEY, {
            "balanceAcu": balance, "observedAt": observed.isoformat(),
            "startingBalanceAcu": previous.get("startingBalanceAcu")
            or previous.get("balanceAcu") or balance,
        })
        db.commit()
    return {"accepted": True}


async def acurast_dashboard_observation(db, user_id, day):
    observation = setting(db, user_id, ACURAST_BALANCE_KEY)
    opening = setting(db, user_id, ACURAST_OPENING_KEY)
    if not isinstance(observation, dict):
        return None, opening

    balance = number(observation.get("balanceAcu"))
    starting_balance = number(observation.get("startingBalanceAcu", balance))
    price = await acurast_price_usd() if balance or (starting_balance and not opening) else None
    balance_usd = 0 if balance == 0 else (
        number(balance * price) if balance is not None and price is not None else None
    )
    if not opening and starting_balance and starting_balance > 0 and price is not None:
        opening_usd = number(starting_balance * price)
        if opening_usd is not None:
            # Price the opening once, even if multiple tabs refresh together.
            db.scalar(select(User.id).where(User.id == user_id).with_for_update())
            opening = db.scalar(select(Setting.value).where(
                Setting.user_id == user_id, Setting.key == ACURAST_OPENING_KEY,
            ))
            if not opening:
                opening = {"date": day, "amountUsd": round(opening_usd, 8)}
                save_setting(db, user_id, ACURAST_OPENING_KEY, opening)
            db.commit()
    return {**observation, "balanceUsd": balance_usd}, opening


@router.put("/daily-earnings")
async def store_daily_earnings(
    payload: dict, user: User = Depends(current_user),
    db: Session = Depends(get_db)
) -> dict:
    """Persist authenticated cumulative per-source daily earnings as audit history."""
    now = datetime.now(timezone.utc)
    day = str(payload.get("date") or "")
    pacific_day = now.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
    if day != pacific_day or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(status_code=422, detail="Can only update the current Pacific day.")
    sources = payload.get("sources")
    if not isinstance(sources, dict) or len(sources) > 100:
        raise HTTPException(status_code=422, detail="Invalid project sources.")
    incoming = daily_income_summary(sources)
    if not incoming["complete"]:
        raise HTTPException(status_code=422, detail="Invalid daily project amount.")
    key = f"yield_server_daily_income_{day}"
    existing = setting(db, user.id, key)
    existing = existing if isinstance(existing, dict) else {}

    history = existing.get("observations")
    history = history if isinstance(history, list) else []
    raw_history = existing.get("rawObservations")
    raw_history = raw_history if isinstance(raw_history, list) else []

    # Preserve the provider-derived observation exactly as received after
    # validation. This is accounting/audit truth and may move down or negative.
    raw_observation = {
        "observedAt": now.isoformat(),
        "totalUsd": incoming["totalUsd"],
        "sources": incoming["sources"],
    }
    if (not raw_history or
        abs(float(raw_history[-1].get("totalUsd") or 0) - incoming["totalUsd"]) > 0.000001 or
        raw_history[-1].get("sources") != incoming["sources"]):
        raw_history.append(raw_observation)
        raw_history = raw_history[-300:]

    # Recover the highest accepted per-source values from every display
    # observation already recorded today. This is a presentation/accrual rule,
    # not a rewrite of the raw provider observations above.
    historical_highs: dict[str, float] = {}
    for observation in history:
        if isinstance(observation, dict):
            historical_highs = monotonic_daily_sources(
                historical_highs, observation.get("sources")
            )

    # Today's visible earnings counter may increase or stay flat, never fall.
    monotonic_sources = monotonic_daily_sources(
        historical_highs, existing.get("sources")
    )
    monotonic_sources = monotonic_daily_sources(
        monotonic_sources, incoming["sources"]
    )
    # A user-approved date reallocation is an exception to display high-water;
    # stale browser receipts must not restore the misdated income.
    rollercoin_corrected = corrected_rollercoin_day(setting(db,user.id,"project_income_rollercoin_tracker_v2"),day)
    if rollercoin_corrected is not None:
        monotonic_sources["RollerCoin"] = rollercoin_corrected
    calculated = daily_income_summary(monotonic_sources)
    if (not history or
        abs(float(history[-1].get("totalUsd") or 0) - calculated["totalUsd"]) > 0.000001 or
        history[-1].get("sources") != calculated["sources"]):
        history.append({
            "observedAt": now.isoformat(),
            "totalUsd": calculated["totalUsd"],
            "sources": calculated["sources"],
        })
        history = history[-300:]

    record = {
        "date": day,
        "firstRecordedAt": existing.get("firstRecordedAt") or now.isoformat(),
        "lastRecordedAt": now.isoformat(),
        # Display/high-water fields kept for backward-compatible UI reads.
        "totalUsd": calculated["totalUsd"],
        "sources": calculated["sources"],
        "observations": history,
        # Raw provider-derived fields retain corrections and negative changes.
        "rawTotalUsd": incoming["totalUsd"],
        "rawSources": incoming["sources"],
        "rawObservations": raw_history,
    }
    save_setting(db, user.id, key, record)
    db.commit()
    return {
        "date": day,
        **calculated,
        "rawTotalUsd": incoming["totalUsd"],
        "rawSources": incoming["sources"],
        "receivedAt": now.isoformat(),
    }


@router.get("/daily-earnings/{day}")
async def read_daily_earnings(
    day: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(status_code=422, detail="Invalid date.")
    return setting(db, user.id, f"yield_server_daily_income_{day}") or {
        "date": day,
        "sources": {},
        "observations": [],
        "rawSources": {},
        "rawObservations": [],
    }


@router.get("/monthly-daily-earnings/{month}")
async def read_monthly_daily_earnings(
    month: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Return the recorded daily earnings ledger for one YYYY-MM month."""
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise HTTPException(status_code=422, detail="Invalid month.")

    prefix = f"yield_server_daily_income_{month}-"
    rows = db.scalars(select(Setting).where(
        Setting.user_id == user.id,
        Setting.key.like(f"{prefix}%")
    )).all()

    days = []
    total = 0.0
    for row in rows:
        value = row.value if isinstance(row.value, dict) else {}
        day = str(value.get("date") or row.key.removeprefix("yield_server_daily_income_"))
        amount = number(value.get("totalUsd"))
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or amount is None:
            continue
        days.append({
            "date": day,
            "totalUsd": amount,
            "sources": value.get("sources") if isinstance(value.get("sources"), dict) else {},
            "lastRecordedAt": value.get("lastRecordedAt"),
        })
        total += amount

    days.sort(key=lambda item: item["date"])
    return {
        "month": month,
        "totalUsd": round(total, 8),
        "days": days,
        "calculatedAt": datetime.now(timezone.utc).isoformat(),
    }



@router.get("/earnings-dashboard/{month}")
async def earnings_dashboard(
    month: str, user: User = Depends(current_user), db: Session = Depends(get_db),
    projects_only: bool = False,
) -> dict:
    """One backend-owned view for all daily/weekly/monthly earnings surfaces.

    Historic display receipts are provisional until independently reconciled
    to dated provider trackers. They are not changed or overwritten here.
    """
    import calendar
    from datetime import date, timedelta
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise HTTPException(status_code=422, detail="Invalid month.")
    try:
        year, month_number = map(int, month.split("-"))
        calendar.monthrange(year, month_number)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid month.") from exc
    today = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).date()
    # Include neighboring dates for the current Pacific week's edge.
    start = date(year, month_number, 1) - timedelta(days=7)
    end = date(year, month_number, calendar.monthrange(year, month_number)[1]) + timedelta(days=7)
    prefix = "yield_server_daily_income_"
    keys = db.scalars(select(Setting).where(
        Setting.user_id == user.id,
        Setting.key >= prefix + start.isoformat(),
        Setting.key <= prefix + end.isoformat(),
    )).all()
    daily = {
        row.key.removeprefix(prefix): row.value
        for row in keys
        if row.key.startswith(prefix) and isinstance(row.value, dict)
    }
    trackers = {name: setting(db, user.id, key) or {}
                for name, key in DASHBOARD_TRACKERS.items()}
    if projects_only:
        daily = {day: {**record, "sources": {
            name: amount for name, amount in (record.get("sources") or {}).items()
            if name != "Stocks"
        }} for day, record in daily.items()}
    await refresh_rabid_earnings(user, db, today.isoformat())
    rabid_daily, rental_neb_daily = recorded_rabid_earnings(
        db, user.id, min(start, today - timedelta(days=7)).isoformat(),
        max(end, today).isoformat(),
    )
    acurast, acurast_opening = await acurast_dashboard_observation(db, user.id, today.isoformat())
    dashboard = build_backend_earnings_dashboard(
        month, today.isoformat(), daily, trackers,
        rabid_daily_usd=rabid_daily, rental_neb_daily_usd=rental_neb_daily,
        acurast_opening=acurast_opening,
        acurast_daily_usd=recorded_acurast_earnings(
            db, user.id, min(start, today - timedelta(days=7)).isoformat(),
            max(end, today).isoformat(), acurast, acurast_opening,
        ),
    )
    # The Bixberry and Honeygain cards use the SAME authenticated, cached
    # dashboard response as other projects. These are saved BALANCE
    # observations, never additional daily/monthly/lifetime earned income.
    # Keep original provider timestamps; a page refresh is not a new reading.
    bixberry_observation = setting(db, user.id, BIXBERRY_KEY) or {}
    honeygain_saved = setting(db, user.id, "honeygain_jumptask_balance_v1") or {}
    from .honeygain import combined_wallet_observation
    honeygain_observation = combined_wallet_observation(honeygain_saved, setting(db, user.id, "honeygain_regular_balance_v1") or {})
    rabid_today = setting(db, user.id, RABID_EARNINGS_PREFIX + today.isoformat()) or {}
    neb_today = rabid_today.get("NEB_PAID") or rabid_today.get("NEB") or {}
    dashboard["projectObservations"] = {
        "neb": {"todayUsd": neb_today.get("usd")},
        "acurast": acurast,
        "bixberry": {
            "currentBalance": bixberry_observation.get("currentBalance"),
            "lastSyncedAt": bixberry_observation.get("lastSyncedAt"),
        } if isinstance(bixberry_observation, dict) else None,
        "honeygain": honeygain_observation,
        "grass": setting(db, user.id, "grass_tracker_observation_v2"),
        "pokeidle": setting(db, user.id, "pokeidle_tracker_observation_v1"),
        "minocraft": sol_snapshot(setting(db, user.id, MINOCRAFT_KEY)),
    }
    monthly_snapshots = setting(db, user.id, "yield_monthly_snapshots_v1")
    if isinstance(monthly_snapshots, dict):
        # The browser may have saved a partially hydrated current-month
        # snapshot before extensions caught up. Project the authoritative
        # provider totals for display without mutating any saved history.
        today_month = today.strftime("%Y-%m")
        canonical = monthly_provider_income(
            {key.lower(): value for key, value in trackers.items()},
            today_month)
        confirmed_legacy = confirmed_november_sources(
            daily, month, today.isoformat()) if month == today_month else {}
        normalized = guard_monthly_snapshots(
            monthly_snapshots, monthly_snapshots, canonical, today_month,
            confirmed_legacy=confirmed_legacy)
        if projects_only:
            normalized = {key: {**value, "platforms": [
                row for row in value.get("platforms", []) if row.get("platform") != "Stocks"
            ], "total": round(sum(row.get("amount", 0) for row in value.get("platforms", [])
                                   if row.get("platform") != "Stocks"), 8)}
                if isinstance(value, dict) and isinstance(value.get("platforms"), list)
                else value for key, value in normalized.items()}
        comparison = compare_monthly_snapshot(
            dashboard, normalized.get(month))
        if comparison is not None:
            comparison["snapshotNeedsReconciliation"] = (
                normalized.get(month) != monthly_snapshots.get(month))
            dashboard["monthAccountingComparison"] = comparison
    # The Passive Income page consumes one coherent backend response for
    # Monthly, Weekly, and Yearly. Booked historical income is calculated by
    # the same source-owned function used by Financials; it is not reconstructed
    # from daily receipts or browser wallet balances.
    history = await source_owned_income_history(user=user, db=db)
    if projects_only:
        history = {**history, "months": [
            {**row, "sources": {name: amount for name, amount in row["sources"].items()
                               if name != "Stocks"},
             "total": row["projectTotal"], "stocks": 0}
            for row in history["months"]]}
    # The Lifetime Earned card and historical charts must share the exact
    # same internally reconciled booked month amounts. Do not drop recorded
    # months or merge duplicate legacy earnings into an already booked month.
    if isinstance(monthly_snapshots, dict):
        history = chart_history_with_booked_months(
            history, normalized, today.strftime("%Y-%m"))
    history = overlay_pokeidle_income(history, trackers.get("PokeIdle"), today.strftime("%Y-%m"))
    history = overlay_minocraft_income(history, trackers.get("Minocraft"), today.strftime("%Y-%m"))
    # Match RollerCoin's lifetime-earned number on Project Break Even. The
    # difference is the old undated TRX rewards baseline, NOT another monthly
    # earning or a new ledger entry. All Years displays it as one RollerCoin
    # total, while Jan-Dec continues to show only dated/booked months.
    if today.year == 2026:
        lifetime_rollercoin = rollercoin_stats(
            trackers.get("RollerCoin") or {},
            today.isoformat(), today.strftime("%Y-%m")).get("lifetimeUsd")
        history = reconcile_rollercoin_lifetime_display(history, lifetime_rollercoin)
    dashboard["incomeHistory"] = history
    # Lifetime Earned represents every dated earning from 2025 onward, plus
    # independently recorded annual-only history. Derive it from the exact
    # same audited months as Yearly and All Years, not a Sept-2026 cutoff.
    dashboard["lifetimeEarned"] = lifetime_earned_from_history(
        history, today.strftime("%Y-%m"))
    return dashboard


@router.get("/hardware-credit-audit/{month}")
async def hardware_payback_source_audit(
    month: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Read-only distinction between per-GPU credits and provider revenue.

    Reuse exactly the backend earnings projection used by Crypto Dashboard,
    rather than accepting local checkpoints or browser source totals.
    """
    month_income = await earnings_dashboard(month, user, db)
    devices = setting(db, user.id, "hardware_payback_devices_v1")
    return hardware_credit_audit(month, devices, month_income)


@router.post("/hardware-payback/checkpoint-preview")
async def hardware_checkpoint_preview(
    payload: dict, response: Response,
    user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict:
    """Validate hardware edits without writing device or accounting records.

    The complete prior register must match authenticated saved settings.
    Existing checkpoints are immutable during ordinary edits; provider source
    changes fail closed pending segmented historical attribution.
    """
    if len(str(payload)) > 850_000:
        raise HTTPException(status_code=413, detail="Hardware edit too large")
    now = datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
    saved = setting(db, user.id, "hardware_payback_devices_v1") or []
    try:
        result = preview_hardware_edit(
            saved, payload.get("expectedDevices"), payload.get("proposedDevices"),
            today, now.isoformat(),
        )
    except HardwareEditConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    response.headers["Cache-Control"] = "private, no-store"
    return result


@router.get("/hardware-payback-lifetime")
async def hardware_payback_lifetime(
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Reconcile cumulative per-device credits to dated backend provider evidence.

    Legacy per-device checkpoint baselines can be stale after Kryptex
    recovery; the explicit earningsStartDay always wins over the checkpoint.
    This read-only preview does not rewrite user-selected payback recovery.
    """
    today = datetime.now(timezone.utc).astimezone(
        ZoneInfo("America/Los_Angeles")).date()
    devices = setting(db, user.id, "hardware_payback_devices_v1")
    if not isinstance(devices, list):
        response.headers["Cache-Control"] = "private, no-store"
        return build_lifetime_hardware_payback(devices, {}, {}, today.isoformat())
    starts = []
    from datetime import date
    for item in devices:
        if not isinstance(item, dict):
            continue
        try:
            val = date.fromisoformat(str(item.get("earningsStartDay") or ""))
            if val <= today and (today-val).days <= 1096:
                starts.append(val)
        except (TypeError, ValueError):
            continue
    earliest = min(starts) if starts else today
    prefix = "yield_server_daily_income_"
    low = prefix + earliest.isoformat()
    high = prefix + today.isoformat()
    daily_rows = db.scalars(select(Setting).where(
        Setting.user_id == user.id, Setting.key >= low, Setting.key <= high
    )).all()
    daily = {row.key.removeprefix(prefix): row.value
             for row in daily_rows if isinstance(row.value, dict)}
    trackers = {name: setting(db, user.id, key) or {}
                for name, key in DASHBOARD_TRACKERS.items()}
    # Device recovery uses Honeygain's dated observations, not its wallet balance.
    trackers["Honeygain"] = setting(db, user.id, "honeygain_jumptask_balance_v1") or {}
    # The *same* server-owned five-minute-active machine aggregate used by
    # Mining Power is the live Kryptex projection. No stale browser estimate,
    # account balance, BTC price change, or daily observation is booked here.
    live_kryptex = _kryptex_aggregate(
        setting(db, user.id, KRYPTEX_MACHINES_KEY),
        datetime.now(timezone.utc))
    current_daily = (
        live_kryptex["status"]["profitability_usd_day"]
        if live_kryptex["machine_count"] > 0 else None
    )
    response.headers["Cache-Control"] = "private, no-store"
    return build_lifetime_hardware_payback(
        devices, daily, trackers, today.isoformat(),
        current_kryptex_daily=current_daily)


@router.get("/financial-core/close-readiness/{month}")
async def financial_close_readiness_report(
    month: str, response: Response,
    user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict:
    """Historical close readiness, never a fabricated certified month close."""
    today_month = datetime.now(timezone.utc).astimezone(
        ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")
    keys = (
        "yield_monthly_snapshots_v1",
        "monthly_business_changes_v1",
        "financials_month_closes_v1",
        "financials_bank_openings_v1",
        "financials_journal_v1",
    )
    rows = db.scalars(select(Setting).where(
        Setting.user_id == user.id, Setting.key.in_(keys),
    )).all()
    try:
        result = financial_close_readiness(
            {row.key: row.value for row in rows}, month, today_month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    response.headers["Cache-Control"] = "private, no-store"
    return result


@router.get("/financial-core/closed-month/{month}")
async def financial_closed_month(
    month: str, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Authoritative immutable month-close records, never browser math.

    Only an explicitly posted and stored close is returned as certified
    frozen accounting. Missing closes stay unknown, not manufactured zero.
    """
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise HTTPException(status_code=422, detail="Invalid accounting month")
    closes = setting(db, user.id, "financials_month_closes_v1")
    closes = closes if isinstance(closes, dict) else {}
    closed = closes.get(month)
    if not isinstance(closed, dict) or not isinstance(closed.get("rows"), list):
        return {"sourceOfCalculation": "backend-financial-closed-month",
                "month": month, "complete": False, "rows": None}
    recorded = closed.get("entries")
    return {
        "sourceOfCalculation": "backend-financial-closed-month",
        "month": month, "complete": True,
        "rows": closed["rows"],
        "entries": recorded if isinstance(recorded, list) else None,
        "revenue": closed.get("revenue"),
        "expenses": closed.get("expenses"),
        "pnlProfit": closed.get("pnlProfit"),
        "statementBusiness": sum_business_rows(closed["rows"]),
        "calculatedAt": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/financial-core/historical-trial-balance")
async def evaluate_financial_historical_trial_balance(
    payload: dict, user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Read-only historical trial balance from authenticated server records.

    Only the currently displayed unposted entries and account labels come
    from the browser. Previous periods, locked closes, source income,
    equipment and approved transfers always come from durable server state.
    """
    if len(str(payload)) > 700_000:
        raise HTTPException(status_code=413, detail="Current journal preview too large")
    now = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
    rows = db.scalars(select(Setting).where(
        Setting.user_id == user.id,
        Setting.key.in_(list(HISTORICAL_SOURCE_KEYS.values())),
    )).all()
    saved = {row.key: row.value for row in rows}
    history = await source_owned_income_history(user=user, db=db)
    projection = persisted_historical_trial_inputs(
        payload, saved, history.get("months"),
        now.strftime("%Y-%m"), now.strftime("%Y-%m-%d"))
    try:
        return historical_trial_balance(projection)
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/financial-core/current-ledger")
async def evaluate_financial_current_ledger(
    payload: dict, user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Server-assembled, nonposting current-month General Ledger.

    The current manual journal may be a browser editing preview. Frozen
    month closes, equipment phone history and approved movements are read
    directly from authenticated settings; revenue is from source-owned
    provider history. No financial record is created, saved or changed.
    """
    if len(str(payload)) > 1_000_000:
        raise HTTPException(status_code=413, detail="Ledger preview too large")
    keys = (
        "financials_month_closes_v1",
        "financials_unetwork_business_phones_v1",
        "financials_confirmed_movements_v1",
    )
    stored = db.scalars(select(Setting).where(
        Setting.user_id == user.id, Setting.key.in_(keys),
    )).all()
    source = {row.key: row.value for row in stored}
    now = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
    history = await source_owned_income_history(user=user, db=db)
    source_month = next((
        row for row in history.get("months", [])
        if isinstance(row, dict) and row.get("monthKey") == payload.get("month")
    ), None)
    # The open month's journal uses the same dated earnings as Passive Income.
    # Preserve separately recorded stock dividends and all frozen month closes.
    month = payload.get("month")
    closes = source.get("financials_month_closes_v1") or {}
    if month == now.strftime("%Y-%m") and not (closes.get(month) or {}).get("entries"):
        dashboard = await earnings_dashboard(month, user, db, projects_only=True)
        # Mirror buildDatedMonthDisplay: observed Honeygain daily growth,
        # never the accumulated wallet balance or a duplicate legacy receipt.
        from math import isfinite
        sources = {name: amount for name, amount in dashboard["monthlySources"].items()
                   if name not in ("Stocks", "Honeygain")}
        observation = dashboard.get("projectObservations", {}).get("honeygain") or {}
        daily_history = observation.get("dailyHistory") or {}
        honeygain = 0.0
        for row in dashboard["days"]:
            if row.get("future") or row["key"] > now.strftime("%Y-%m-%d"):
                continue
            entry = daily_history.get(row["key"])
            if not isinstance(entry, dict):
                continue
            try:
                first, last = float(entry["firstCredits"]), float(entry["lastCredits"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if isfinite(first) and isfinite(last) and first >= 0 and last >= 0:
                honeygain += max(0.0, (last - first) / 1000)
        if honeygain:
            sources["Honeygain"] = honeygain
        stocks = ((source_month or {}).get("sources") or {}).get("Stocks", 0)
        if stocks:
            sources["Stocks"] = stocks
        source_month = {
            "monthKey": month,
            "sources": sources,
            "total": round(sum(sources.values()), 8),
        }
    projection = {
        **payload,
        "currentMonth": now.strftime("%Y-%m"),
        "todayKey": now.strftime("%Y-%m-%d"),
        "incomeMonth": source_month,
        "closedMonths": source.get("financials_month_closes_v1"),
        "phones": source.get("financials_unetwork_business_phones_v1"),
        "confirmedMovements": source.get("financials_confirmed_movements_v1"),
        "pokeidleFeeEntries": [],
    }
    if isinstance(month, str) and re.fullmatch(r"\d{4}-\d{2}", month):
        from ..reward_tracker import rare_sale_fee_journal
        projection["pokeidleFeeEntries"] = rare_sale_fee_journal(
            setting(db, user.id, "pokeidle_tracker_observation_v1") or {}, month)
    try:
        result = current_financial_ledger(projection)
        return {**result, "calculatedAt": datetime.now(timezone.utc).isoformat()}
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/financial-core/evaluate")
async def evaluate_financial_core(
    payload: dict, user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Read-only financial statement with server-owned bank/payable openings.

    The browser still supplies the current unposted journal preview, but
    cannot override historical opening cash, payable or approved movements.
    No saved financial transaction or bank balance is changed.
    """
    if len(str(payload)) > 1_000_000:
        raise HTTPException(status_code=413, detail="Financial input too large")
    source_keys = (
        "financials_bank_openings_v1",
        "financials_journal_v1",
        "financials_confirmed_movements_v1",
        "financials_month_closes_v1",
    )
    saved = db.scalars(select(Setting).where(
        Setting.user_id == user.id,
        Setting.key.in_(source_keys),
    )).all()
    source = {row.key: row.value for row in saved}
    month = payload.get("month")
    # This creates an independent evaluation payload: never mutate request
    # input and never trust browser-computed historical opening balances.
    if not isinstance(month, str) or not re.fullmatch(
            r"\d{4}-(0[1-9]|1[0-2])", month):
        raise HTTPException(status_code=422, detail="Invalid reporting month")
    owned = {**payload, **financial_statement_openings(source, month)}
    # Historical archived Financials statements are immutable source records.
    # Never allow caller-supplied closing rows to set their display totals.
    closes = source.get("financials_month_closes_v1")
    close = closes.get(month) if isinstance(closes, dict) else None
    if isinstance(close, dict) and isinstance(close.get("rows"), list):
        owned["displayRows"] = close["rows"]
    else:
        owned.pop("displayRows", None)
    # Match the current open-month Balance Sheet's retired/withdrawn asset
    # visibility. User-customized section order is not an accounting input.
    pacific_month = datetime.now(timezone.utc).astimezone(
        ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")
    owned["hideWithdrawnLulo"] = month == pacific_month and not (
        isinstance(close, dict) and isinstance(close.get("rows"), list))
    owned["hideNebHolding"] = month == pacific_month and "displayRows" not in owned
    try:
        return evaluate_statement(owned)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/financial-core/balance-rows")
async def evaluate_financial_asset_rows(
    payload: dict, user: User = Depends(current_user),
) -> dict:
    """Nonposting backend Balance Sheet asset construction and equipment joins."""
    month = payload.get("month")
    today = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).date()
    current = payload.get("currentMonth") or today.strftime("%Y-%m")
    if (not isinstance(month, str) or not
            re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month)):
        raise HTTPException(status_code=422, detail="Invalid reporting month")
    if len(str(payload)) > 1_500_000:
        raise HTTPException(status_code=413, detail="Financial records too large")
    records = payload.get("records") or {}
    live = payload.get("live") or {}
    devices = payload.get("hardwareDevices") or []
    journal = payload.get("journal") or []
    if (not isinstance(records, dict) or not isinstance(live, dict) or
            not isinstance(devices, list) or not isinstance(journal, list)):
        raise HTTPException(status_code=422, detail="Invalid financial inputs")
    try:
        rows = financial_balance_rows(month, records, live, devices, current)
        locked = bool((records.get(month) or {}).get("locked"))
        if not locked:
            rows += phone_asset_rows(payload.get("phones") or [], month)
        rows = with_journal_equipment(rows, journal, month, locked, as_of=today.isoformat())
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail="Invalid financial asset record") from exc
    return {
        "sourceOfCalculation": "backend-financial-core",
        "month": month, "rows": rows,
        "business": sum_business_rows(rows),
    }


@router.get("/financial-core/source-income-history")
async def source_owned_income_history(
    user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict:
    """Read-only history from the current durable provider/accounting stores.

    Dividends are accepted only when their dated payout records are present.
    Lulo/Loopscale balances cannot be inferred as earned income.
    """
    month = datetime.now(timezone.utc).astimezone(
        ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")
    # Read all source-income settings in a single indexed database query,
    # rather than separately fetching snapshots, payouts, and four trackers.
    tracker_keys = {
        "bixberry": BIXBERRY_KEY,
        "pokeidle": "pokeidle_tracker_observation_v1",
        "minocraft": MINOCRAFT_KEY,
        "salad": "project_income_salad_tracker_v1",
        "unetwork": "project_income_unetwork_tracker_v1",
        "kryptex": "project_income_kryptex_tracker_v1",
        "rollercoin": "project_income_rollercoin_tracker_v2",
    }
    settings_keys = (
        "yield_monthly_snapshots_v1",
        "yield_stock_dividend_payouts_v1",
        *tracker_keys.values(),
    )
    saved = {
        row.key: row.value for row in db.scalars(select(Setting).where(
            Setting.user_id == user.id,
            Setting.key.in_(settings_keys),
        )).all()
    }
    snapshots = saved.get("yield_monthly_snapshots_v1")
    dividends = saved.get("yield_stock_dividend_payouts_v1")
    # No browser supplied financial totals or temporary Quick Cache inputs.
    projects = db.scalars(select(Project).where(Project.user_id == user.id)).all()
    transactions = db.scalars(select(ProjectTransaction).where(
        ProjectTransaction.user_id == user.id
    )).all()
    per_project = {}
    for entry in transactions:
        info = entry.data if isinstance(entry.data, dict) else {}
        per_project.setdefault(entry.project_id, []).append({
            **info, "id": entry.id,
            "date": entry.occurred_at, "type": entry.type,
            "amount": entry.amount,
        })
    project_rows = project_history_rows(projects, per_project)
    # Keep provider projections entirely server-owned.
    trackers = {
        name: (apply_confirmed_pokeidle_drop(saved.get(key), user.id) if name == "pokeidle" else saved.get(key)) or {} for name, key in tracker_keys.items()
    }
    prefix = "yield_server_daily_income_" + month + "-"
    dated = {
        row.key.removeprefix("yield_server_daily_income_"): row.value
        for row in db.scalars(select(Setting).where(
            Setting.user_id == user.id,
            Setting.key.like(prefix + "%"),
        )).all()
        if isinstance(row.value, dict)
    }
    day = datetime.now(timezone.utc).astimezone(
        ZoneInfo("America/Los_Angeles")).date().isoformat()
    result = source_income_history(
        snapshots, dividends, project_rows,
        manual_income_for_user(user.id), month,
        current_provider_months=monthly_provider_income(trackers, month),
        confirmed_legacy=confirmed_november_sources(dated, month, day),
        provider_daily={"unetwork": trackers.get("unetwork", {}).get("daily", {})},
    )
    result = overlay_pokeidle_income(result, trackers.get("pokeidle"), month)
    result = overlay_minocraft_income(result, trackers.get("minocraft"), month)
    return {**result, "calculatedAt": datetime.now(timezone.utc).isoformat()}


@router.get("/financial-core/home-business")
async def source_owned_home_business(
    response: Response, user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Reconstruct business assets from saved server records, not browser math.

    Uses the existing authenticated wallet valuation for consistent current
    BTC quantity and quote, without relabeling portfolio balances as income.
    """
    pacific_today = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).date()
    month = pacific_today.strftime("%Y-%m")
    keys = (
        "monthly_business_changes_v1", "financials_journal_v1",
        "hardware_payback_devices_v1", "financials_unetwork_business_phones_v1",
        "financials_month_closes_v1", "financials_confirmed_movements_v1",
        "financials_bank_openings_v1", "financials_power_estimates_v1",
        "yield_project_latest_balance_feed_v1", "yield_project_quick_cache_v1",
        BIXBERRY_KEY,
        "project_income_salad_tracker_v1", "project_income_unetwork_tracker_v1",
        "project_income_kryptex_tracker_v1",
        "project_income_rollercoin_tracker_v2",
        "pokeidle_tracker_observation_v1",
    )
    rows = db.scalars(select(Setting).where(
        Setting.user_id == user.id, Setting.key.in_(keys)
    )).all()
    source = {row.key: row.value for row in rows}
    # The Financials page must not wait for an external BTC price request.
    # Use authenticated, previously observed wallet quantities and their
    # recorded quote. An unavailable quote stays unknown (never $0).
    now = datetime.now(timezone.utc)
    wallets = db.scalars(select(Wallet).where(Wallet.user_id == user.id)).all()
    wallet_cache = setting(db, user.id, "crypto_wallet_balance_cache")
    evidence = wallet_evidence(wallets, wallet_cache, now)
    valuation = combine_crypto_valuation(
        evidence, None, user_id=user.id, now=now
    )
    btc = valuation.get("bitcoin") or {}
    holding = await neb_holding(user)
    result = home_business_snapshot(
        source, month, btc.get("valueUsd"), holding, as_of=pacific_today.isoformat(),
    )
    response.headers["Cache-Control"] = "private, no-store"
    return {
        **result,
        "nebHolding": holding,
        "cryptoTotalUsd": valuation.get("cryptoTotalUsd"),
        "bitcoinQuoteSource": btc.get("quoteSource"),
        "bitcoinEvidenceComplete": (
            btc.get("valueUsd") is not None and
            btc.get("missingWalletCount") == 0
        ),
    }


@router.post("/financial-core/net-worth")
async def evaluate_net_worth(
    payload: dict, user: User = Depends(current_user),
) -> dict:
    """Non-mutating parity calculation while Home migrates to backend."""
    if len(str(payload)) > 200_000:
        raise HTTPException(status_code=413, detail="Net worth input too large")
    result = calculate_net_worth(
        payload.get("assets"), payload.get("business"), payload.get("cryptoTotal")
    )
    return {"sourceOfCalculation": "backend-financial-core", **result}


@router.get("/project-break-even")
async def backend_project_break_even(
    user: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict:
    """Server-owned lifetime earnings to paid-in capital; no inferred income."""
    today, month = current_keys()
    sources = {
        "bixberry": BIXBERRY_KEY,
        "salad": "project_income_salad_tracker_v1",
        "rollercoin": "project_income_rollercoin_tracker_v2",
        "unetwork": "project_income_unetwork_tracker_v1",
        "kryptex": "project_income_kryptex_tracker_v1",
    }
    trackers = {
        key: setting(db, user.id, name) or {}
        for key, name in sources.items()
    }
    stats = provider_stats(trackers, today, month)
    result = project_break_even(
        setting(db, user.id, "networth_yield_positions") or [],
        stats, setting(db, user.id, "yield_project_payback_v1") or {},
        setting(db, user.id, "yield_project_quick_cache_v1") or {},
    )
    return {"month": month, "calculatedAt": datetime.now(timezone.utc).isoformat(),
            **result}


@router.get("/provider-stats")
async def calculate_provider_stats(
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Compute current provider earnings and projections from persisted trackers.

    This reads PostgreSQL's durable per-provider tracker settings, not a
    client-supplied total or a browser-timed calculation. The UI may fall back
    to its locally newer reading until the backend has saved the latest sync.
    """
    today, month = current_keys()
    keys = {
        "bixberry": BIXBERRY_KEY,
        "salad": "project_income_salad_tracker_v1",
        "unetwork": "project_income_unetwork_tracker_v1",
        "kryptex": "project_income_kryptex_tracker_v1",
        "rollercoin": "project_income_rollercoin_tracker_v2",
    }
    trackers = {}
    for source, key in keys.items():
        raw = setting(db, user.id, key)
        trackers[source] = raw if isinstance(raw, dict) else {}
    calculated = provider_stats(trackers, today, month)
    return {
        "todayKey": today,
        "monthKey": month,
        "calculatedAt": datetime.now(timezone.utc).isoformat(),
        "stats": calculated,
    }


@router.get("/bitcoin-valuation")
async def bitcoin_valuation(
    response: Response,
    user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Read-only BTC quantity and single-quote valuation from server records.

    Wallet data is previously observed, not a promise of live on-chain
    ownership. Price changes affect USD holdings, NEVER mining income.
    """
    from .market import cached_get
    now = datetime.now(timezone.utc)
    wallets = db.scalars(select(Wallet).where(Wallet.user_id == user.id)).all()
    evidence = wallet_evidence(
        wallets, setting(db, user.id, "crypto_wallet_balance_cache"), now
    )
    feed = setting(db, user.id, LATEST_KEY) or {}
    project_rows = feed.get("projects") if isinstance(feed, dict) else None
    projects = portfolio_summary(project_rows) if isinstance(project_rows, list) else {}
    project_balance = projects.get("totalUsd") if (
        isinstance(feed, dict) and feed.get("receivedAt") and projects.get("complete")
    ) else None
    quote = None
    quote_source = None
    quote_at = None
    if evidence["btcAmount"] is not None and evidence["walletCount"] > 0:
        try:
            price = await cached_get(
                "coingecko:btc:usd",
                "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd",
                {},
            )
            price = price.get("bitcoin", {}).get("usd") if isinstance(price, dict) else None
            if price is not None and float(price) > 0:
                quote = price
                quote_source = "coingecko-backend"
                quote_at = datetime.now(timezone.utc).isoformat()
        except (HTTPException, TypeError, ValueError, OverflowError):
            # Preserve a clearly marked previous wallet quote if the upstream
            # fails. Unknown price must never be coerced into $0.
            pass
    response.headers["Cache-Control"] = "private, no-store"
    return combine_crypto_valuation(
        evidence, project_balance, quote, quote_source, quote_at, user.id, now
    )


@router.get("/crypto-dashboard")
async def crypto_dashboard(
    response: Response, user: User = Depends(current_user),
    db: Session = Depends(get_db)
) -> dict:
    """Small authenticated source snapshot for the Crypto Dashboard cache.

    Explicitly disable shared/proxy HTTP caches. The frontend manages a short
    user-scoped session cache for *display only*, and revalidates in the back.
    """
    response.headers["Cache-Control"] = "private, no-store"
    return crypto_dashboard_snapshot(user.id, setting(db, user.id, LATEST_KEY))


@router.get("/recovery")
async def recovery_candidates(user: User = Depends(current_user),
                              db: Session = Depends(get_db)) -> dict:
    """Compare latest quantities with the most recent persisted nightly backup.
    Returns candidates for safe review, never auto-books transfers as earnings.
    """
    rows = db.scalars(select(Setting).where(
        Setting.user_id == user.id,
        Setting.key.like(f"{BACKUP_PREFIX}%")
    ).order_by(Setting.key.desc())).all()
    latest = setting(db, user.id, LATEST_KEY) or {}
    current = {p["id"]: p for p in latest.get("projects", [])
               if isinstance(p, dict) and p.get("id")}
    for row in rows:
        snapshot = row.value or {}
        before = snapshot.get("projects", [])
        if not isinstance(before, list) or not before:
            continue
        candidates = []
        captured = timestamp(snapshot.get("capturedAt"))
        # A catch-up backup taken after midnight is useful evidence but is
        # not a true 11:58 PM starting balance for the next day's earnings.
        local_capture = captured.astimezone(ZoneInfo("America/Los_Angeles")) if captured else None
        timely_night_backup = bool(
            local_capture and local_capture.date().isoformat() == snapshot.get("date")
            and local_capture.hour == 23 and local_capture.minute >= 58
            and snapshot.get("incomplete") is False
        )
        for earlier in before:
            now = current.get(earlier.get("id"))
            if not now:
                continue
            old_trx = number(earlier.get("balanceTrx"))
            new_trx = number(now.get("balanceTrx"))
            price = number(now.get("trxUsdPrice"))
            if old_trx is not None and new_trx is not None and price and price > 0:
                delta = new_trx - old_trx
                old_price = number(earlier.get("trxUsdPrice"))
                # This separation is accounting-only: market P/L on existing
                # holdings must not be mixed with the new token quantity.
                market_pnl = old_trx * (price - old_price) if old_price and old_price > 0 else None
                reference_time = timestamp(earlier.get("sourceLastSyncedAt"))
                recent_reference = reference_time and (
                    datetime.now(timezone.utc) - reference_time
                ).total_seconds() < 36 * 3600
                # RollerCoin's user-reported baseline: 1.403988 TRX/day.
                # Guard against large external transfers or false scraping.
                max_possible = 1.403988 * 1.5
                eligible = bool(
                    timely_night_backup and earlier.get("stale") is False and recent_reference and
                    not now.get("stale") and 0 <= delta <= max_possible
                )
                candidates.append({
                    "id": now["id"], "quantityDeltaTrx": round(delta, 8),
                    "usdAtCurrentPrice": round(delta * price, 8),
                    "marketPnlOnPriorTrxUsd": round(market_pnl, 8) if market_pnl is not None else None,
                    "eligibleForGuardedRecovery": eligible if now["id"] == "rollercoin-project" else False,
                    "status": "unverified-wallet-change",
                })
            else:
                old_amounts = {a.get("symbol"): number(a.get("amount"))
                               for a in earlier.get("assetBalances", [])
                               if isinstance(a, dict) and a.get("symbol")}
                new_amounts = {a.get("symbol"): number(a.get("amount"))
                               for a in now.get("assetBalances", [])
                               if isinstance(a, dict) and a.get("symbol")}
                deltas = {symbol: round(value - old_amounts[symbol], 8)
                          for symbol, value in new_amounts.items()
                          if value is not None and old_amounts.get(symbol) is not None}
                if deltas:
                    old_assets = {a.get("symbol"): a for a in earlier.get("assetBalances", [])
                                  if isinstance(a, dict) and a.get("symbol")}
                    new_assets = {a.get("symbol"): a for a in now.get("assetBalances", [])
                                  if isinstance(a, dict) and a.get("symbol")}
                    earned_at_market = 0.0
                    market_pnl = 0.0
                    priced_symbols = 0
                    for symbol, delta in deltas.items():
                        old_qty = old_amounts.get(symbol)
                        new_qty = new_amounts.get(symbol)
                        old_usd = number(old_assets[symbol].get("balanceUsd"))
                        new_usd = number(new_assets[symbol].get("balanceUsd"))
                        if not old_qty or not new_qty or old_usd is None or new_usd is None:
                            continue
                        old_price, new_price = old_usd / old_qty, new_usd / new_qty
                        earned_at_market += delta * new_price
                        market_pnl += old_qty * (new_price - old_price)
                        priced_symbols += 1
                    candidates.append({
                        "id": now["id"], "assetQuantityDeltas": deltas,
                        "quantityChangeUsd": round(earned_at_market, 8) if priced_symbols else None,
                        "marketPnlOnPriorHoldingsUsd": round(market_pnl, 8) if priced_symbols else None,
                        "status": "unverified-asset-change",
                    })
        return {"referenceDate": snapshot.get("date"),
                "referenceCapturedAt": snapshot.get("capturedAt"),
                "candidates": candidates}
    return {"referenceDate": None, "candidates": []}


@router.post("/bixberry/pair")
def pair_bixberry(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Issue a revocable, write-only bridge credential; store only its digest."""
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    token = secrets.token_urlsafe(32)
    save_setting(db, user.id, "bixberry_bridge_digest_v1", hashlib.sha256(token.encode()).hexdigest())
    db.commit()
    return {"bridgeToken": token}


@router.get("/bixberry")
def read_bixberry(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return setting(db, user.id, BIXBERRY_KEY) or {}


@router.post("/bixberry/observe")
def receive_bixberry(payload: dict, authorization: str = Header(default=""), db: Session = Depends(get_db)):
    if not authorization.startswith("Bearer ") or len(authorization) > 200:
        raise HTTPException(401, "Invalid bridge credential")
    digest = hashlib.sha256(authorization[7:].encode()).hexdigest()
    pairings = db.scalars(select(Setting).where(Setting.key == "bixberry_bridge_digest_v1")).all()
    pairing = next((row for row in pairings if isinstance(row.value, str) and hmac.compare_digest(row.value, digest)), None)
    if pairing is None:
        raise HTTPException(401, "Invalid bridge credential")
    uid = pairing.user_id
    db.scalar(select(User).where(User.id == uid).with_for_update())
    db.refresh(pairing)
    if not hmac.compare_digest(str(pairing.value), digest):
        raise HTTPException(401, "Bridge credential replaced")
    now = datetime.now(timezone.utc)
    at = timestamp(payload.get("observedAt"))
    if at is None or at > now or at < now - timedelta(minutes=5):
        raise HTTPException(422, "Observation must be recent")
    try:
        old = setting(db, uid, BIXBERRY_KEY) or {}
        next_tracker = observe_bixberry(old, payload.get("balanceUsd"), at)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    save_setting(db, uid, BIXBERRY_KEY, next_tracker)
    feed = setting(db, uid, LATEST_KEY) or {}
    projects = {str(p["id"]): p for p in feed.get("projects", []) if isinstance(p, dict) and p.get("id")}
    item = from_tracker({"id": "bixberry-project", "name": "Bixberry"}, {"bixberry-project": next_tracker})
    if item:
        normalized = validate_item(item, projects.get("bixberry-project"), now)
        if normalized:
            projects["bixberry-project"] = normalized
    for project in projects.values():
        project["stale"] = is_project_stale(project, now)
    save_setting(db, uid, LATEST_KEY, {"receivedAt": now.isoformat(), "projects": list(projects.values())})
    computed = portfolio_summary(list(projects.values()))
    if computed["complete"]:
        save_setting(db, uid, "project_income_portfolio_summary_v1", {
            "portfolioBalance": computed["totalUsd"], "activePortfolioBalance": computed["activeTotalUsd"],
            "activePositions": sum(1 for p in projects.values() if not p.get("inactive")),
            "projectCount": computed["projectCount"], "source": "backend-project-feed", "updatedAt": now.isoformat()})
    db.commit()
    return {"accepted": True, "lastSyncedAt": next_tracker.get("lastSyncedAt")}


REWARD_TRACKER_KEYS = {"grass": "grass_tracker_observation_v2", "pokeidle": "pokeidle_tracker_observation_v1", "minocraft": MINOCRAFT_KEY}

def reward_tracker_key(provider):
    if provider not in REWARD_TRACKER_KEYS:
        raise HTTPException(404, "Unknown reward tracker")
    return REWARD_TRACKER_KEYS[provider]

@router.post("/reward-tracker/{provider}/pair")
def pair_reward_tracker(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    reward_tracker_key(provider)
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    token = secrets.token_urlsafe(32)
    save_setting(db, user.id, provider + "_reward_bridge_digest_v1", hashlib.sha256(token.encode()).hexdigest())
    db.commit()
    return {"bridgeToken": token}

@router.get("/reward-tracker/{provider}")
def read_reward_tracker(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    snapshot = setting(db, user.id, reward_tracker_key(provider)) or {}
    if provider == "minocraft":
        return sol_snapshot(snapshot)
    if provider == "pokeidle":
        from ..pokeidle_public_market import CACHE_KEY
        scan = setting(db, user.id, CACHE_KEY)
        if isinstance(scan, dict):
            # Display-only public quotes are separate from recorded income,
            # inventory quantities, and authenticated game observations.
            snapshot = {**snapshot, "publicMarketScan": scan}
    return snapshot

@router.post("/reward-tracker/pokeidle/confirm-decrease")
def confirm_pokeidle_decrease(payload: dict, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from ..reward_tracker import confirm_rare_item_decrease
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    key = reward_tracker_key("pokeidle")
    try:
        result = confirm_rare_item_decrease(
            setting(db, user.id, key) or {}, payload.get("username"),
            payload.get("eventId"), payload.get("action"), datetime.now(timezone.utc),
            gross_gems=payload.get("grossGems"), fee_gems=payload.get("feeGems"),
            wallet_id=payload.get("walletId"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    save_setting(db, user.id, key, result)
    db.commit()
    return {"accepted": True}


@router.post("/reward-tracker/{provider}/observe")
def receive_reward_tracker(provider: str, payload: dict, authorization: str = Header(default=""), db: Session = Depends(get_db)):
    from ..reward_tracker import merge_observation
    key = reward_tracker_key(provider)
    if not authorization.startswith("Bearer ") or len(authorization) > 200:
        raise HTTPException(401, "Invalid bridge credential")
    digest = hashlib.sha256(authorization[7:].encode()).hexdigest()
    pairings = db.scalars(select(Setting).where(Setting.key == provider + "_reward_bridge_digest_v1")).all()
    pairing = next((r for r in pairings if isinstance(r.value, str) and hmac.compare_digest(r.value, digest)), None)
    if pairing is None:
        raise HTTPException(401, "Invalid bridge credential")
    uid = pairing.user_id
    db.scalar(select(User).where(User.id == uid).with_for_update())
    db.refresh(pairing)
    if not hmac.compare_digest(str(pairing.value), digest):
        raise HTTPException(401, "Bridge credential replaced")
    now = datetime.now(timezone.utc)
    at = timestamp(payload.get("observedAt"))
    if at is None or at > now + timedelta(seconds=30) or at < now - timedelta(minutes=10):
        raise HTTPException(422, "Observation must be recent")
    try:
        result = (merge_minocraft(setting(db, uid, key) or {}, payload, at) if provider == "minocraft" else
                  merge_observation(provider, setting(db, uid, key) or {}, payload, at, valuation_at=now))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    save_setting(db, uid, key, result)
    if provider == "minocraft" and result.get("balanceComplete"):
        feed = setting(db, uid, LATEST_KEY) or {}
        projects = {str(p["id"]): p for p in feed.get("projects", []) if isinstance(p, dict) and p.get("id")}
        prior = projects.get("minocraft-project", {})
        item = from_tracker({"id": "minocraft-project", "name": "Minocraft", "inactive": prior.get("inactive", False)}, {"minocraft-project": result})
        normalized = validate_item(item, prior, now) if item else None
        if normalized:
            projects["minocraft-project"] = normalized
            for project in projects.values():
                project["stale"] = is_project_stale(project, now)
            save_setting(db, uid, LATEST_KEY, {"receivedAt": now.isoformat(), "projects": list(projects.values())})
            computed = portfolio_summary(list(projects.values()))
            if computed["complete"]:
                save_setting(db, uid, "project_income_portfolio_summary_v1", {
                    "portfolioBalance": computed["totalUsd"], "activePortfolioBalance": computed["activeTotalUsd"],
                    "activePositions": sum(1 for p in projects.values() if not p.get("inactive")),
                    "projectCount": computed["projectCount"], "source": "backend-project-feed", "updatedAt": now.isoformat()})
    db.commit()
    if provider == "minocraft":
        return {"accepted": True, "lastSyncedAt": result["lastSyncedAt"],
                "balanceCaptured": "SOL" in payload.get("balances", {}),
                "solBalance": result.get("balances", {}).get("SOL"),
                "balanceSyncedAt": result.get("balanceSyncedAt"),
                "balanceUsd": result.get("currentBalance")}
    return {"accepted": True, "lastSyncedAt": result["lastSyncedAt"]}




