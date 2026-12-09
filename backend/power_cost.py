"""Backend-only power cost valuation. Metered energy is not a paid expense.

Existing NAm user policy: mining electricity supplied free from November 2026
until that policy is explicitly changed. A nominal utility estimate remains
visible for monitoring but MUST NOT become a bill, expense or income offset.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from calendar import monthrange
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
FREE_FROM = "2026-11"
FREE_THROUGH = None
TIME_OF_USE_FROM = "2026-12"
DEFAULT_RATES = {
    "basic": Decimal("0.1691"),
    "offPeak": Decimal("0.0893"),
    "midPeak": Decimal("0.1670"),
    "peak": Decimal("0.4313"),
}
KEYS = {"basic":"basicRate","offPeak":"offPeakRate",
        "midPeak":"midPeakRate","peak":"peakRate"}


def decimal_nonnegative(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return n if n.is_finite() and n >= 0 else None


def money(value):
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def is_free_month(month):
    return (isinstance(month, str) and
            len(month) == 7 and month[4] == "-" and
            month >= FREE_FROM and (FREE_THROUGH is None or month <= FREE_THROUGH))


def read_rates(settings):
    obj = settings if isinstance(settings, dict) else {}
    rates = {}
    for name, key in KEYS.items():
        raw = obj.get(key)
        val = DEFAULT_RATES[name] if raw is None else decimal_nonnegative(raw)
        if val is None or val > Decimal("10"):
            return None
        rates[name] = val
    return rates


def is_pge_holiday(day):
    def observed(d):
        return d + timedelta(days=-1 if d.weekday() == 5 else 1 if d.weekday() == 6 else 0)
    y = day.year
    may = date(y, 5, 31)
    sep = date(y, 9, 1)
    nov = date(y, 11, 1)
    return day in {observed(date(y, 1, 1)), observed(date(y+1, 1, 1)),
        may-timedelta(days=may.weekday()), observed(date(y, 7, 4)),
        sep+timedelta(days=(-sep.weekday())%7),
        nov+timedelta(days=(3-nov.weekday())%7+21), observed(date(y, 12, 25))}


def rate_for_now(now, rates=None):
    local = now.astimezone(PACIFIC)
    if local.strftime("%Y-%m") < TIME_OF_USE_FROM:
        return "basic"
    if local.weekday() >= 5 or is_pge_holiday(local.date()) or local.hour >= 21 or local.hour < 7:
        return "offPeak"
    if 17 <= local.hour < 21:
        return "peak"
    return "midPeak"


def legacy_tod_weights(usage):
    """Estimate old basic-bucket energy from daily kWh and local elapsed hours."""
    if not isinstance(usage, dict):
        return None
    names = ("offPeak", "midPeak", "peak")
    saved = usage.get("legacyTodWeights")
    if isinstance(saved, dict):
        values = {name: decimal_nonnegative(saved.get(name)) for name in names}
        if all(v is not None for v in values.values()):
            total = sum(values.values(), Decimal("0"))
            if total > 0:
                return {name: v/total for name,v in values.items()}
    try:
        end = datetime.fromisoformat(str(usage.get("lastUpdatedAt"))).astimezone(PACIFIC)
    except (ValueError, TypeError, OverflowError):
        return None
    days = usage.get("days")
    if not isinstance(days, dict):
        return None
    amounts = dict.fromkeys(names, Decimal("0"))
    for key, row in days.items():
        if not isinstance(row, dict):
            continue
        energy = decimal_nonnegative(row.get("kwh"))
        if not energy:
            continue
        try:
            day = date.fromisoformat(key)
        except (ValueError, TypeError):
            continue
        hours = dict.fromkeys(names, Decimal("0"))
        for hour in range(24):
            stamp = datetime(day.year, day.month, day.day, hour, tzinfo=PACIFIC)
            if stamp >= end:
                break
            length = min(3600, max(0, (end-stamp).total_seconds()))
            tier = rate_for_now(stamp)
            if tier in hours:
                hours[tier] += Decimal(str(length))
        seconds = sum(hours.values(), Decimal("0"))
        if seconds:
            for name in names:
                amounts[name] += energy * hours[name]/seconds
    total = sum(amounts.values(), Decimal("0"))
    return {name: amount/total for name,amount in amounts.items()} if total else None


def freeze_legacy_tod_weights(month):
    if (str(month.get("month") or "") >= TIME_OF_USE_FROM
            and not month.get("legacyTodWeights")
            and decimal_nonnegative((month.get("tiers") or {}).get("basic"))):
        weights = legacy_tod_weights(month)
        if weights:
            month["legacyTodWeights"] = {name: float(v) for name,v in weights.items()}


def usage_nominal_cost(usage, rates):
    if not isinstance(usage, dict):
        return None, "missing-meter-usage"
    month = str(usage.get("month") or "")
    if len(month) != 7 or month[4] != "-" or not ("01" <= month[5:7] <= "12"):
        return None, "invalid-month"
    kwh = decimal_nonnegative(usage.get("totalKwh", usage.get("kwh")))
    if kwh is None:
        return None, "unobserved-kwh"
    if month < TIME_OF_USE_FROM:
        return kwh * rates["basic"], None
    tiers = usage.get("tiers")
    if not isinstance(tiers, dict):
        return None, "missing-time-of-use-tiers"
    values = {}
    for name in KEYS:
        parsed = decimal_nonnegative(tiers.get(name, 0))
        if parsed is None:
            return None, "invalid-time-of-use-tier"
        values[name] = parsed
    # Tiers are cumulative observed energy, not a free second set of kWh.
    if abs(sum(values.values(), Decimal("0")) - kwh) > Decimal("0.05"):
        return None, "tier-kwh-do-not-reconcile"
    basic = values.pop("basic")
    if basic:
        weights = legacy_tod_weights(usage)
        if weights is None:
            return None, "missing-legacy-time-of-day-estimate"
        for name, fraction in weights.items():
            values[name] += basic * fraction
    return sum((value * rates[name] for name, value in values.items()), Decimal("0")), None


def server_power_cost_preview(usage, settings, latest=None, now=None, month_override=None):
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(PACIFIC)
    month = local.strftime("%Y-%m")
    rates = read_rates(settings)
    row = usage if isinstance(usage, dict) else None
    if month_override is not None:
        month = month_override
    elif row is not None and row.get("month"):
        month = str(row["month"])
    free = is_free_month(month)
    if rates is None:
        return {
            "sourceOfCalculation": "backend-power-meter-tariffs",
            "month": month, "complete": False, "reason": "invalid-power-rates",
            "nominalUsd": None, "outOfPocketUsd": None,
            "currentRate": None, "dailyOutOfPocketUsd": None,
            "freeMiningPower": free, "deviceCosts": {},
        }
    current_tier = rate_for_now(now, rates)
    nominal, reason = usage_nominal_cost(row, rates)
    if month_override is not None and isinstance(row, dict) and row.get("month") != month_override:
        nominal, reason = None, "meter-month-mismatch"
    nominal_usd = money(nominal) if nominal is not None else None
    # Even when electricity is supplied free, unknown metering is not a
    # verified $0 cost observation.
    paid_usd = None if nominal is None else (0.0 if free else nominal_usd)
    measured = decimal_nonnegative(row.get("totalKwh")) if row else None
    device_costs = {}
    for key, item in (row.get("devices") or {}).items() if row and isinstance(row.get("devices"), dict) else []:
        if not isinstance(item, dict):
            continue
        dev_usage = {
            "month": month, "totalKwh": item.get("kwh"),
            "tiers": item.get("tiers"),
            "legacyTodWeights": legacy_tod_weights(row),
        }
        value, fault = usage_nominal_cost(dev_usage, rates)
        device_costs[str(key)] = {
            "nominalUsd": money(value) if value is not None else None,
            "outOfPocketUsd": None if value is None else (0.0 if free else money(value)),
            "complete": fault is None,
        }
    observation = latest if isinstance(latest, dict) else {}
    try:
        observed = datetime.fromisoformat(str(observation.get("observedAt")))
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        age = (now - observed.astimezone(timezone.utc)).total_seconds()
    except (ValueError, TypeError, OverflowError):
        age = float("inf")
    watts = decimal_nonnegative(observation.get("totalWatts"))
    fresh = 0 <= age <= 90 and watts is not None
    if month != local.strftime("%Y-%m"):
        fresh = False
    daily_nominal = (watts / Decimal(1000) * sum((rates[rate_for_now(local.replace(hour=h, minute=0, second=0, microsecond=0))] for h in range(24)), Decimal("0"))) if fresh else None
    daily_paid = (0.0 if free else money(daily_nominal)) if daily_nominal is not None else None
    tracked_seconds = decimal_nonnegative(row.get("trackedSeconds")) if row else None
    tracked_days = tracked_seconds / Decimal(86400) if tracked_seconds else None
    days_in_month = monthrange(local.year, local.month)[1] if month == local.strftime("%Y-%m") else None
    projection = (
        money(Decimal(str(paid_usd)) / tracked_days * days_in_month)
        if paid_usd is not None and tracked_days is not None
        and tracked_seconds >= Decimal(900) and days_in_month is not None else None
    )
    return {
        "sourceOfCalculation": "backend-power-meter-tariffs",
        "month": month, "complete": reason is None,
        "reason": reason, "measuredKwh": float(measured) if measured is not None else None,
        "nominalUsd": nominal_usd, "outOfPocketUsd": paid_usd,
        "legacyTodEstimated": bool(row and month >= TIME_OF_USE_FROM and decimal_nonnegative((row.get("tiers") or {}).get("basic"))),
        "freeMiningPower": free,
        "currentRate": {
            "tier": current_tier,
            "label": {"basic":"Basic","offPeak":"Off-peak",
                      "midPeak":"Mid-peak","peak":"Peak"}[current_tier],
            "nominalUsdPerKwh": float(rates[current_tier]),
            "effectiveUsdPerKwh": 0.0 if is_free_month(local.strftime("%Y-%m"))
                                     else float(rates[current_tier]),
            "calculatedAt": now.isoformat(),
        },
        "dailyNominalUsd": money(daily_nominal) if daily_nominal is not None else None,
        "hourlyOutOfPocketUsd": (0.0 if free else round(float(watts / Decimal(1000) * rates[current_tier]), 5)) if fresh else None,
        "dailyOutOfPocketUsd": daily_paid,
        "projectedOutOfPocketMonthEndUsd": projection,
        "deviceCosts": device_costs,
        "calculatedAt": now.isoformat(),
        "isLiveMeter": fresh,
        "recordsFinancialExpense": False,
    }
