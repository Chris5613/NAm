import { nebBalanceUsd, nebTrackedQuantity } from "./useRabidMining";

test("withdrawing zeroes the tracked balance and later payouts increase it", () => {
  const reading = { neb: { paidPlanck: 450_000_000 }, nebPriceUsd: 0.20 };
  expect(nebBalanceUsd(reading)).toBeCloseTo(0.90);
  const withdrawn = { ...reading, withdrawnPlanck: 450_000_000 };
  expect(nebBalanceUsd(withdrawn)).toBe(0);
  expect(nebTrackedQuantity({ ...withdrawn, neb: { paidPlanck: 500_000_000 } })).toBe(0.5);
  expect(nebTrackedQuantity({ ...withdrawn, neb: { paidPlanck: 400_000_000 } })).toBe(0);
  expect(nebTrackedQuantity({ ...withdrawn, neb: null })).toBeNull();
});
