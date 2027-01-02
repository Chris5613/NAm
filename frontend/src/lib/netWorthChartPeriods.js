import { earningsWeekStart, shiftEarningsDay, shiftEarningsMonth, earningsPeriodLabel } from "./earningsChartPeriods";

// All boundaries are Pacific calendar keys; date arithmetic is UTC-safe.
export function netWorthPeriodStart(range, day) {
  if (range === "1W") return earningsWeekStart(day);
  if (range === "1M") return day.slice(0,7) + "-01";
  if (range === "3M") {
    const month = Math.floor((Number(day.slice(5,7))-1)/3)*3+1;
    return day.slice(0,4) + "-" + String(month).padStart(2,"0") + "-01";
  }
  return day.slice(0,4) + "-01-01";
}
export function shiftNetWorthPeriod(range, start, direction) {
  if (range === "1W") return shiftEarningsDay(start, 7*direction);
  return shiftEarningsMonth(start.slice(0,7), (range === "1M" ? 1 : range === "3M" ? 3 : 12)*direction) + "-01";
}
export function netWorthPeriodLabel(range, start) {
  if (range === "1W") return earningsPeriodLabel("weekly", start);
  if (range === "1M") return earningsPeriodLabel("monthly", start.slice(0,7));
  if (range === "3M") {
    const first = earningsPeriodLabel("monthly",start.slice(0,7)).split(" ")[0];
    const last = earningsPeriodLabel("monthly",shiftEarningsMonth(start.slice(0,7),2)).split(" ")[0];
    return first + "–" + last + " " + start.slice(0,4);
  }
  return start.slice(0,4);
}
export function filterNetWorthPeriod(points, range, start, today) {
  const end = range === "ALL" ? null : shiftNetWorthPeriod(range,start,1);
  return points.filter(point => point.dayKey <= today &&
    (range === "ALL" || (point.dayKey >= start && point.dayKey < end)));
}
