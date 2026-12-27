import { rollerCoinWallet } from "./rollerCoinCoins.js";

// A persisted observation is evidence of account-level tracking, not proof
// that an extension is installed on the current browser or running right now.
export function trackedObservationTime(source, snapshot, selectedCoins = []) {
  const candidates = source === "rollercoin"
    ? selectedCoins.map(coin => rollerCoinWallet(snapshot, coin)?.syncedAt)
    : [snapshot?.lastSyncedAt];
  let newest = null;
  for (const timestamp of candidates) {
    if (typeof timestamp !== "string" || !Number.isFinite(Date.parse(timestamp))) continue;
    if (newest === null || Date.parse(timestamp) > Date.parse(newest)) newest = timestamp;
  }
  return newest;
}
