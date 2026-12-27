import { trackedObservationTime } from "./sharedTrackerStatus";

const old = "2026-12-26T01:00:00Z";
const recent = "2026-12-27T01:00:00Z";

test("account tracking uses a saved sync, including zero balance", () => {
  expect(trackedObservationTime("unetwork", { lastSyncedAt: recent, currentBalance: 0 })).toBe(recent);
  expect(trackedObservationTime("salad", null)).toBe(null);
  expect(trackedObservationTime("kryptex", { lastSyncedAt: "bad" })).toBe(null);
});

test("RollerCoin uses only selected wallet timestamp, including non-TRX coins", () => {
  const tracker = { balanceSyncedAt: old, coinWallets: {
    BTC: { syncedAt: recent, balance: 0 }, BNB: { syncedAt: old }
  }};
  expect(trackedObservationTime("rollercoin", tracker, ["BTC", "TRX"])).toBe(recent);
  expect(trackedObservationTime("rollercoin", tracker, ["BNB"])).toBe(old);
  expect(trackedObservationTime("rollercoin", tracker, ["ETH"])).toBe(null);
  expect(trackedObservationTime("rollercoin", tracker, [])).toBe(null);
});
