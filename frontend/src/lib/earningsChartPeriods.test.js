import { earningsWeekStart, shiftEarningsDay, shiftEarningsMonth, earningsPeriodLabel, historicalEarningsWeek } from "./earningsChartPeriods";
test("week navigation crosses year and DST boundaries", () => {
  expect(earningsWeekStart("2027-01-01")).toBe("2026-12-28");
  expect(shiftEarningsDay("2026-12-28",7)).toBe("2027-01-04");
  expect(earningsWeekStart("2027-03-14")).toBe("2027-03-08");
  expect(earningsPeriodLabel("weekly","2026-12-28")).toBe("Dec 28, 2026 – Jan 3, 2027");
});
test("month navigation handles year rollover", () => {
  expect(shiftEarningsMonth("2027-01",-1)).toBe("2026-12");
  expect(shiftEarningsMonth("2028-02",1)).toBe("2028-03");
  expect(earningsPeriodLabel("monthly","2026-12")).toBe("Dec 2026");
});
test("historical weeks merge dated earnings across both months and keep gaps unknown", () => {
  const week = historicalEarningsWeek("2026-12-28","2027-01-01",[
    {key:"2026-12-31",sources:{Minocraft:1.5},value:1.5},
    {key:"2027-01-01",sources:{Minocraft:2},value:2},
  ]);
  expect(week.length).toBe(7);
  expect(week.map(d=>d.value)).toEqual([null,null,null,1.5,2,null,null]);
  expect(week[4].sources.Minocraft).toBe(2);
  expect(week[5].future).toBe(true);
});
