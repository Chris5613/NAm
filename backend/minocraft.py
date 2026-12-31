"""Read-only Minocraft observations: wallet balances, projections, and dated credits."""
from copy import deepcopy
from datetime import datetime, timedelta
from math import isfinite
from zoneinfo import ZoneInfo
import re

KEY = "minocraft_tracker_observation_v1"
COINS = {"SOL", "ETH", "LTC", "TRX", "POL", "GOMINING", "USDT"}
PACIFIC = ZoneInfo("America/Los_Angeles")

def amount(value, limit=1e12):
    if type(value) not in (int,float) or not isfinite(value) or not 0 <= value <= limit:
        raise ValueError("Invalid Minocraft amount")
    return value

def coin_map(rows, allowed, limit=1e12):
    if not isinstance(rows,dict) or set(rows)-allowed:
        raise ValueError("Invalid Minocraft currency data")
    return {coin:amount(value,limit) for coin,value in rows.items()}

def sol_snapshot(previous):
    """Normalize old multi-coin readings without inventing a missing SOL balance."""
    result=deepcopy(previous or {})
    if not result:
        return result
    old_balances=result.get("balances",{})
    old_prices=result.get("prices",{})
    balances={k:v for k,v in old_balances.items() if k=="SOL"}
    prices={k:v for k,v in old_prices.items() if k=="SOL" and v>0}
    result["balances"]=balances
    result["prices"]=prices
    sol=balances.get("SOL")
    price=prices.get("SOL")
    result["balanceComplete"]=sol is not None and (sol==0 or price is not None)
    result["currentBalance"]=round(sol*price,8) if sol is not None and price is not None else (0 if sol==0 else None)
    result["unpricedCoins"]=["SOL"] if sol is not None and sol>0 and price is None else []
    result["trackedCurrency"]="SOL"
    # Historical confirmed earnings remain unchanged. Discard unnecessary live
    # projections and other currencies from the current wallet view.
    for k in ("pools","poolRanking","powerPh","powerSyncedAt","rewards","rewardSyncedAt","estimatedDailyUsd"):
        result.pop(k,None)
    return result

def merge_minocraft(previous, payload, observed):
    result=sol_snapshot(previous)
    stamp=observed.isoformat()
    if result.get("lastSyncedAt") and datetime.fromisoformat(result["lastSyncedAt"])>=observed:
        return result
    # Accept old extension payloads but only record SOL. A zero SOL balance
    # is a real observation; an absent SOL balance is not.
    prices=coin_map(payload.get("prices",{}),COINS,1e7)
    balances=coin_map(payload.get("balances",{}),COINS|{"MINO"})
    if "SOL" in prices and prices["SOL"]>0:
        result.setdefault("prices",{})["SOL"]=prices["SOL"]
    if "SOL" in balances:
        result["balances"]={"SOL":balances["SOL"]}
        result["balanceSyncedAt"]=stamp
    result=sol_snapshot(result)
    prices=result.get("prices",{})
    # Only explicitly identified mining credits become actual earnings. A
    # wallet balance increase, a deposit, or a projected reward is NOT income.
    ledger=deepcopy(result.get("miningCredits",{}))
    credit_rows=payload.get("credits",[])
    if not isinstance(credit_rows,list) or len(credit_rows)>500: raise ValueError("Invalid credits")
    start=result.get("trackingStartDate") or observed.astimezone(PACIFIC).date().isoformat()
    result["trackingStartDate"]=start
    for row in credit_rows:
        if not isinstance(row,dict) or not re.fullmatch(r"[a-f0-9]{64}",str(row.get("id",""))) or row.get("coin") not in COINS:
            raise ValueError("Invalid credit identity")
        if row["coin"]!="SOL":
            continue
        try:
            booked=datetime.fromisoformat(row["at"])
            if booked.tzinfo is None or booked>observed+timedelta(seconds=30): raise ValueError()
        except (TypeError,KeyError,ValueError): raise ValueError("Invalid credit date")
        day=booked.astimezone(PACIFIC).date().isoformat()
        qty=amount(row["amount"])
        if not qty or day<start: continue
        old=ledger.get(row["id"])
        if old:
            if (old["coin"],old["amount"],old["date"])!=(row["coin"],qty,day): raise ValueError("Credit identity conflict")
            continue
        ledger[row["id"]]={"coin":row["coin"],"amount":qty,"date":day,"usd":round(qty*prices[row["coin"]],8) if row["coin"] in prices else None}
    if len(ledger)>100000: raise ValueError("Credit ledger capacity reached")
    result["miningCredits"]=ledger
    daily={}
    for row in ledger.values():
        if row["usd"] is not None: daily[row["date"]]=round(daily.get(row["date"],0)+row["usd"],8)
    result["earnedDailyUsd"]=daily
    result["lifetimeEarnedUsd"]=round(sum(daily.values()),8)
    result["lastSyncedAt"]=stamp
    return result

def overlay_income(history, tracker, current_month):
    totals={}
    for day,value in (tracker or {}).get("earnedDailyUsd",{}).items():
        if day[:7]<=current_month:
            totals[day[:7]]=totals.get(day[:7],0)+value
    rows={row["monthKey"]:row for row in history.get("months",[])}
    for month,total in totals.items():
        old=rows.get(month,{"monthKey":month,"sources":{},"projectTotal":0,"stocks":0,"total":0})
        sources=dict(old["sources"])
        delta=total-sources.get("Minocraft",0)
        sources["Minocraft"]=round(total,8)
        rows[month]={**old,"sources":sources,"projectTotal":round(old["projectTotal"]+delta,8),"total":round(old["total"]+delta,8)}
    return {**history,"months":[rows[k] for k in sorted(rows)]}
