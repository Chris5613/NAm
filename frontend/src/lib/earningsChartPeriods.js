// Use UTC arithmetic on Pacific calendar date keys to avoid DST shifts.
const dateAt = key => new Date(key + "T12:00:00Z");
const dayKey = date => date.toISOString().slice(0, 10);
export function shiftEarningsDay(key, days) {
  const date = dateAt(key);
  date.setUTCDate(date.getUTCDate() + days);
  return dayKey(date);
}
export function earningsWeekStart(key) {
  const weekday = dateAt(key).getUTCDay();
  return shiftEarningsDay(key, -((weekday + 6) % 7));
}
export function shiftEarningsMonth(key, months) {
  const date = dateAt(key + "-01");
  date.setUTCMonth(date.getUTCMonth() + months);
  return dayKey(date).slice(0, 7);
}
export function earningsPeriodLabel(range, key) {
  if (range === "yearly") return key;
  const format = (date, options) => new Intl.DateTimeFormat("en-US", { ...options, timeZone: "UTC" }).format(date);
  if (range === "monthly") return format(dateAt(key + "-01"), { month:"short", year:"numeric" });
  const endKey = shiftEarningsDay(key, 6);
  const start = dateAt(key), end = dateAt(endKey);
  if (key.slice(0,7) === endKey.slice(0,7))
    return format(start,{month:"short",day:"numeric"}) + "–" + end.getUTCDate() + ", " + end.getUTCFullYear();
  const startOptions = key.slice(0,4) === endKey.slice(0,4) ? {month:"short",day:"numeric"} : {month:"short",day:"numeric",year:"numeric"};
  return format(start,startOptions) + " – " + format(end,{month:"short",day:"numeric",year:"numeric"});
}
export function historicalEarningsWeek(startKey, todayKey, monthDays) {
  const byDay = new Map(monthDays.map(day => [day.key, day]));
  return Array.from({length:7}, (_, i) => {
    const key = shiftEarningsDay(startKey, i);
    const row = byDay.get(key);
    const date = dateAt(key);
    const future = key > todayKey;
    return { ...row, key, day: new Intl.DateTimeFormat("en-US",{weekday:"short",timeZone:"UTC"}).format(date),
      date: new Intl.DateTimeFormat("en-US",{month:"short",day:"numeric",timeZone:"UTC"}).format(date),
      future, sources: future ? {} : row?.sources || {}, value: future ? null : row?.value ?? null };
  });
}
