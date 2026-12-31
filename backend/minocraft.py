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

def merge_minocraft(previous, payload, observed):
    result=deepcopy(previous or {})
    stamp=observed.isoformat()
    if result.get("lastSyncedAt") and datetime.fromisoformat(result["lastSyncedAt"])>=observed:
        return result
    prices=coin_map(payload.get("prices",{}),COINS,1e7)
    prices={**result.get("prices",{}),**{k:v for k,v in prices.items() if v>0},"USDT":1}
    result["prices"]=prices
    if "balances" in payload:
        balances=coin_map(payload["balances"],COINS|{"MINO"})
        if balances:
            result["balances"]={**result.get("balances",{}),**balances}
            result["balanceSyncedAt"]=stamp
    balances=result.get("balances",{})
    crypto={k:v for k,v in balances.items() if k in COINS}
    result["unpricedCoins"]=[k for k,v in crypto.items() if v and k not in prices]
    result["balanceComplete"]=COINS.issubset(crypto) and not result["unpricedCoins"]
    result["currentBalance"]=round(sum(v*prices.get(k,0) for k,v in crypto.items()),8) if crypto else None
    if "powerPh" in payload:
        result["powerPh"]=amount(payload["powerPh"],1e9)
        result["powerSyncedAt"]=stamp
    pools=deepcopy(result.get("pools",{}))
    rows=payload.get("pools",{})
    if not isinstance(rows,dict) or set(rows)-(COINS|{"MINO"}):
        raise ValueError("Invalid pool list")
    for coin,row in rows.items():
        if not isinstance(row,dict): raise ValueError("Invalid pool")
        pools[coin]={"reward":amount(row.get("reward")),
                     "mine":amount(row.get("mine"),1e9),
                     "net":amount(row.get("net"),1e9),"at":stamp}
    result["pools"]=pools
    if "rewards" in payload:
        result["rewards"]=coin_map(payload["rewards"],COINS|{"MINO"})
        result["rewardSyncedAt"]=stamp
    # Use total fleet power and subtract the user's existing allocation before
    # simulating a move. Never infer a pool's total from participant count.
    power=result.get("powerPh")
    current=[]
    for coin,row in pools.items():
        if coin not in COINS or coin not in prices or power is None or not power: continue
        if observed-datetime.fromisoformat(row["at"])>timedelta(minutes=15): continue
        denominator=max(0,row["net"]-row["mine"])+power
        daily=48*row["reward"]*power/denominator
        current.append({"coin":coin,"dailyCoins":daily,"dailyUsd":round(daily*prices[coin],8),"networkPh":row["net"],"at":row["at"]})
    result["poolRanking"]=sorted(current,key=lambda r:-r["dailyUsd"])
    result["estimatedDailyUsd"]=round(48*sum(v*prices.get(k,0) for k,v in result.get("rewards",{}).items() if k in COINS),8) if result.get("rewardSyncedAt") else None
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
