import { netWorthPeriodStart, shiftNetWorthPeriod, netWorthPeriodLabel, filterNetWorthPeriod } from "./netWorthChartPeriods";
test("weeks cross calendar years and months", () => {
  const start = netWorthPeriodStart("1W","2027-01-01");
  expect(start).toBe("2026-12-28");
  expect(shiftNetWorthPeriod("1W",start,-1)).toBe("2026-12-21");
  expect(netWorthPeriodLabel("1W",start)).toBe("Dec 28, 2026 – Jan 3, 2027");
});
test("months quarters and years navigate calendar boundaries", () => {
  expect(shiftNetWorthPeriod("1M","2027-01-01",-1)).toBe("2026-12-01");
  expect(netWorthPeriodStart("3M","2027-02-14")).toBe("2027-01-01");
  expect(shiftNetWorthPeriod("3M","2027-01-01",-1)).toBe("2026-10-01");
  expect(shiftNetWorthPeriod("YTD","2027-01-01",-1)).toBe("2026-01-01");
});
test("historical weeks only return observations inside the chosen period", () => {
  const points = ["2026-12-27","2026-12-28","2027-01-01","2027-01-02","2027-01-04"].map(dayKey=>({dayKey,value:1}));
  expect(filterNetWorthPeriod(points,"1W","2026-12-28","2027-01-01").map(p=>p.dayKey)).toEqual(["2026-12-28","2027-01-01"]);
  expect(filterNetWorthPeriod(points,"ALL",null,"2027-01-01").length).toBe(3);
});
