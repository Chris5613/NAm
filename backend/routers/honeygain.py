"""Read-only Honeygain bridge ingestion. Never stores Honeygain credentials.

This is an opt-in companion integration; the broker accepts already normalized
readings and never makes requests to undocumented Honeygain endpoints.
Honeygain and JumpTask values remain separate, non-booked observations.
"""
from datetime import datetime, timezone, timedelta
from math import isfinite
import hashlib
import hmac
import secrets
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import current_user
from ..db import get_db
from ..models import Setting, User

router = APIRouter(prefix="/api/honeygain", tags=["honeygain"])
TOKEN_KEY = "honeygain_bridge_token_v1"
DATA_KEY = "honeygain_bridge_observations_v1"
PACIFIC = ZoneInfo("America/Los_Angeles")
MAX_DAYS = 90


def _get(db: Session, uid: int, key: str) -> Setting | None:
    return db.scalar(select(Setting).where(Setting.user_id == uid, Setting.key == key))


def _save(db: Session, uid: int, key: str, value: dict) -> None:
    row = _get(db, uid, key)
    if row is None:
        db.add(Setting(user_id=uid, key=key, value=value))
    else:
        row.value = value


def _auth(db: Session, authorization: str | None) -> int:
    raw = (authorization or "").removeprefix("Bearer ").strip()
    if not authorization or not authorization.startswith("Bearer ") or "." not in raw:
        raise HTTPException(401, "Missing Honeygain bridge token.")
    user_id_str, secret = raw.split(".", 1)
    try:
        uid = int(user_id_str)
    except ValueError as e:
        raise HTTPException(401, "Invalid Honeygain bridge token.") from e
    if uid <= 0 or len(secret) < 24:
        raise HTTPException(401, "Invalid Honeygain bridge token.")
    row = _get(db, uid, TOKEN_KEY)
    expected = str((row.value if row else {}).get("sha256") or "")
    if not expected or not hmac.compare_digest(
        expected, hashlib.sha256(secret.encode()).hexdigest()
    ):
        raise HTTPException(401, "Invalid Honeygain bridge token.")
    return uid


def _credits(payload: dict, name: str) -> float | None:
    raw = payload.get(name)
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise HTTPException(422, f"{name} must be numeric.")
    try:
        value = float(raw)
    except (TypeError, ValueError) as error:
        raise HTTPException(422, f"{name} must be numeric.") from error
    if not isfinite(value) or value < 0 or value > 1_000_000_000:
        raise HTTPException(422, f"{name} out of range.")
    return round(value, 6)


@router.post("/token")
async def issue_token(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    secret = secrets.token_urlsafe(36)
    token = f"{user.id}.{secret}"
    _save(db, user.id, TOKEN_KEY, {"sha256": hashlib.sha256(secret.encode()).hexdigest()})
    db.commit()
    return {"token": token, "warning": "Keep this token private. Regenerating it disconnects the old bridge."}


@router.post("/browser-ingest")
async def browser_ingest(payload: dict[str, Any],
                         user: User = Depends(current_user),
                         db: Session = Depends(get_db)) -> dict:
    """Accept explicitly labeled earnings read from an opted-in dashboard tab.

    Cookie-authenticated browser route; server.py enforces same-origin CSRF.
    No Honeygain API credentials, browser session data, or raw DOM are accepted.
    """
    if payload.get("source") != "honeygain-dashboard-visible":
        raise HTTPException(422, "Invalid browser observation source.")
    if payload.get("evidenceLabel") not in ("jumptask-balance", "transferred-to-jumptask", "honeygain-balance", "current-balance"):
        raise HTTPException(422, "Expected an explicitly labeled wallet reading.")
    credits = _credits(payload, "jumpTaskBalanceCredits")
    if credits is None:
        raise HTTPException(422, "jumpTaskBalanceCredits is required.")
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    now = datetime.now(timezone.utc)
    latest = {
        "jumpTaskBalanceCredits": credits,
        "balanceUsd": round(credits / 1000, 6),
        "evidenceLabel": payload["evidenceLabel"],
        "observedAt": now.isoformat(),
        "source": "honeygain-chrome-jumptask",
    }
    # Separate namespace: legacy Honeygain-mode daily-credit observations
    # cannot contaminate JumpTask totals or reappear on the new card.
    key = ("honeygain_regular_balance_v1" if payload["evidenceLabel"] in
           ("honeygain-balance", "current-balance") else "honeygain_jumptask_balance_v1")
    latest["wallet"] = "honeygain" if key == "honeygain_regular_balance_v1" else "jumptask"
    stored = _get(db, user.id, key)
    old = dict(stored.value or {}) if stored else {}
    # Immutable UTC-date sample history is server-owned. We retain the first
    # and latest reported balance each day, plus high/low, without turning
    # transfers or differences into recognized daily income.
    history = dict(old.get("dailyHistory") or {})
    day = now.astimezone(PACIFIC).date().isoformat()
    previous = dict(history.get(day) or {})
    samples = int(previous.get("samples") or 0) + 1
    history[day] = {
        "firstCredits": previous.get("firstCredits", credits),
        "lastCredits": credits,
        "minCredits": min(float(previous.get("minCredits", credits)), credits),
        "maxCredits": max(float(previous.get("maxCredits", credits)), credits),
        "firstObservedAt": previous.get("firstObservedAt", latest["observedAt"]),
        "lastObservedAt": latest["observedAt"],
        "samples": samples,
    }
    history = dict(sorted(history.items())[-120:])
    _save(db, user.id, key, {"latest": latest, "dailyHistory": history})
    db.commit()
    return {"ok": True, "jumpTaskBalanceCredits": credits}


def _store_reading(db: Session, uid: int, payload: dict[str, Any], source: str) -> dict:
    db.scalar(select(User).where(User.id == uid).with_for_update())
    now = datetime.now(timezone.utc)
    day = now.astimezone(PACIFIC).strftime("%Y-%m-%d")
    if payload.get("day") != day:
        raise HTTPException(422, "Only current Pacific-day samples accepted.")
    today = _credits(payload, "todayCredits")
    if today is None:
        raise HTTPException(422, "todayCredits is required.")
    balance = _credits(payload, "unpaidBalanceCredits")
    transferred = _credits(payload, "jumpTaskTransferredCredits")
    row = _get(db, uid, DATA_KEY)
    old = dict(row.value or {}) if row else {}
    days = dict(old.get("days") or {})
    days[day] = max(float(days.get(day) or 0), today)
    days = dict(sorted(days.items())[-MAX_DAYS:])
    latest = {
        "day": day,
        "todayCredits": days[day],
        "unpaidBalanceCredits": balance,
        "jumpTaskTransferredCredits": transferred,
        "observedAt": now.isoformat(),
        "source": source,
    }
    _save(db, uid, DATA_KEY, {"latest": latest, "days": days})
    db.commit()
    return {"ok": True, "day": day, "todayCredits": days[day]}


@router.post("/ingest")
async def ingest(payload: dict[str, Any], authorization: str | None = Header(None),
                 db: Session = Depends(get_db)) -> dict:
    uid = _auth(db, authorization)
    return _store_reading(db, uid, payload, "local-honeygain-bridge")

def combined_wallet_observation(jump, regular):
    """Independent wallet deltas; never compare a balance across wallets."""
    wallets = {"jumptask": jump or {}, "honeygain": regular or {}}
    latests = {name: data.get("latest") for name, data in wallets.items()
               if isinstance(data.get("latest"), dict)}
    if not latests:
        return None
    active = max(latests, key=lambda name: str(latests[name].get("observedAt") or ""))
    latest = {**latests[active], "wallet": active}
    history = {}
    for name, data in wallets.items():
        daily = data.get("dailyHistory") or {}
        for day, row in daily.items():
            if not isinstance(row, dict):
                continue
            first, last = row.get("firstCredits"), row.get("lastCredits")
            if not isinstance(first, (int, float)) or not isinstance(last, (int, float)):
                continue
            # Carry the prior calendar day's closing observation forward.
            # This is a closing-to-closing estimate, not exact midnight data.
            # Never infer income across missing days or wallet balance resets.
            baseline = first
            basis = "first-observation"
            try:
                prior_day = (datetime.fromisoformat(day).date() - timedelta(days=1)).isoformat()
                prior = daily.get(prior_day) or {}
                prior_credits = prior.get("lastCredits")
                if (isinstance(prior_credits, (int, float)) and
                        0 <= prior_credits <= first and last >= first):
                    baseline = prior_credits
                    basis = "previous-day-close"
            except (ValueError, TypeError, OverflowError):
                pass
            target = history.setdefault(day, {"firstCredits": 0, "lastCredits": 0,
                                              "walletBaselines": {}})
            target["lastCredits"] += max(0, last - baseline)
            target["walletBaselines"][name] = basis
            # Preserve the signed movement so a transfer between wallets is
            # not treated as fresh earnings on the receiving counter.
            target.setdefault("walletChanges", {})[name] = last - baseline
    # A regular-wallet payout to JumpTask moves already-earned credits.
    # When both same-day observations show a matching debit and transfer
    # counter credit, subtract that debit from the positive counter growth.
    # Never deduct an unmatched outgoing movement from another day's income.
    if latests.get("jumptask", {}).get("evidenceLabel") == "transferred-to-jumptask":
        for row in history.values():
            changes = row.get("walletChanges", {})
            gain = max(0, changes.get("jumptask", 0))
            debit = max(0, -changes.get("honeygain", 0))
            if debit and gain >= debit:
                row["lastCredits"] = round(max(0, row["lastCredits"] - debit), 6)
                row["internalTransferOffsetCredits"] = round(debit, 6)
    # Owner-approved Dec 9 reconciliation: the combined balance at the
    # reconciliation reading was 32999.90 credits; 28415.53 credits were
    # accounted for through Dec 8, including the existing $3 adjustment.
    # Replace that day's observed delta with the reconciled amount plus
    # subsequent wallet growth. Do not modify other dates or wallet balances.
    reconciled = history.get("2026-12-09")
    if reconciled is not None:
        reconciled["lastCredits"] += 4179.74
        reconciled["reconciliationCredits"] = 4179.74
    # A lifetime transfer counter is earnings evidence, not spendable funds.
    # Keep it in the raw observations and historical growth, but never add it
    # to the current balance: JumpTask withdrawals do not reduce that counter.
    balance_rows = [row for row in latests.values()
                    if row.get("evidenceLabel") != "transferred-to-jumptask"]
    total_credits = sum(float(row.get("jumpTaskBalanceCredits") or 0) for row in balance_rows)
    total_usd = round(sum(float(row.get("balanceUsd") or 0) for row in balance_rows), 6)
    return {"latest": latest, "balanceCredits": total_credits,
            "balanceUsd": total_usd, "wallets": latests,
            "sourceOfCalculation": "backend-jumptask-observed-balance",
            "bookedFinancialIncome": False, "monthlyIncomeRecorded": False,
            "dailyHistory": history, "historyTimezone": "America/Los_Angeles"}


@router.get("/status")
async def status(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    jump = _get(db, user.id, "honeygain_jumptask_balance_v1")
    regular = _get(db, user.id, "honeygain_regular_balance_v1")
    return combined_wallet_observation(jump.value if jump else {}, regular.value if regular else {}) or {
        "latest": None, "balanceCredits": None, "balanceUsd": None,
        "sourceOfCalculation": "backend-jumptask-observed-balance",
        "bookedFinancialIncome": False, "monthlyIncomeRecorded": False, "dailyHistory": {},
    }


TRANSACTION_KEY = "honeygain_transactions_v1"

@router.post("/transactions")
def import_transactions(payload: dict[str, Any], user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = payload.get("transactions")
    if not isinstance(rows, list) or len(rows) > 3000:
        raise HTTPException(422, "Invalid transaction batch")
    clean = {}
    for row in rows:
        if not isinstance(row, dict):
            raise HTTPException(422, "Invalid transaction")
        tid = str(row.get("id", ""))
        account = row.get("account")
        kind = row.get("type")
        if not tid.isdigit() or len(tid) > 40 or account not in ("hg", "jt") or not isinstance(kind, str) or len(kind) > 80:
            raise HTTPException(422, "Invalid transaction identity")
        try:
            booked = datetime.strptime(row["booked_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            created = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            amount = float(row["amount_credits"])
            if not isfinite(amount) or abs(amount) > 1e9:
                raise ValueError()
        except (KeyError, TypeError, ValueError, OverflowError):
            raise HTTPException(422, "Invalid transaction values")
        clean[account + ":" + tid] = {"id": tid, "account": account, "type": kind,
            "amount_credits": amount, "booked_at": booked.isoformat(),
            "created_at": created.isoformat(), "createdPacificDay": created.astimezone(PACIFIC).date().isoformat()}
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    stored = _get(db, user.id, TRANSACTION_KEY)
    merged = dict((stored.value or {}).get("transactions", {})) if stored else {}
    merged.update(clean)
    _save(db, user.id, TRANSACTION_KEY, {"transactions": merged, "syncedAt": datetime.now(timezone.utc).isoformat()})
    db.commit()
    return {"ok": True, "count": len(merged)}

@router.get("/transactions")
def read_transactions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    stored = _get(db, user.id, TRANSACTION_KEY)
    data = stored.value if stored else {}
    rows = list(data.get("transactions", {}).values())
    totals = {}
    for row in rows:
        if row["type"] in ("traffic", "boost", "winning", "achievement") and row["amount_credits"] > 0:
            day = row["booked_at"][:10]
            totals[day] = round(totals.get(day, 0) + row["amount_credits"], 6)
    return {"transactions": rows, "bookedUtcCredits": totals, "syncedAt": data.get("syncedAt")}
