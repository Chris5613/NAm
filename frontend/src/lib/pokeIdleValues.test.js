import { pokeIdleCardSnapshot } from "./pokeIdleValues";

const syncedAt = "2027-01-02T00:00:00Z";
const accounts = Array.from({length:12}, (_, i) => ({
  username: "account" + i, gems: i, balanceUsd: i * .009,
  rareItemsSeenAt: syncedAt, lastSyncedAt: syncedAt,
  rareItems: [{itemId:"i70000", name:"Boss Token", quantity:i+1, averageGemPrice:1}],
}));
const snapshot = {lastSyncedAt:syncedAt, accounts:Object.fromEntries(accounts.map(a => [a.username,a])),
  balanceUsd:0, rareItemQuotes:{i70000:{gems:8, at:syncedAt}}};

test("card includes all 12 live accounts and the same quotes as Account Values", () => {
  const card = pokeIdleCardSnapshot(snapshot);
  expect(card.accounts).toHaveLength(12);
  expect(card.accountCount).toBe(12);
  expect(card.balanceUsd).toBeCloseTo(66 * .009);
  expect(card.rareEstimateUsd).toBeCloseTo(78 * 8 * .009);
  expect(card.accounts[11].rareItems[0].averageGemPrice).toBe(8);
  expect(card.hasPricedInventory).toBe(true);
});

test("missing account feed is not a zero-dollar synced balance", () => {
  expect(pokeIdleCardSnapshot(null)).toBeNull();
  expect(pokeIdleCardSnapshot({lastSyncedAt:syncedAt, accounts:{}})).toBeNull();
});

test("array snapshots are not capped at eight accounts", () => {
  expect(pokeIdleCardSnapshot({...snapshot, accounts}).accountCount).toBe(12);
});
