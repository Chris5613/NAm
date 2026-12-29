import { describe, it, expect } from "vitest";
import { honeygainCardBalance } from "./honeygainCardBalance";

describe("Honeygain display-only balance", () => {
  it("subtracts the prior counter and old wallet transfer, even when regular wallet synced last", () => {
    const snapshot = { balanceUsd: 0, latest: { wallet: "honeygain" }, wallets: {
      jumptask: { evidenceLabel: "transferred-to-jumptask", balanceUsd: 46.67874 }
    }};
    expect(honeygainCardBalance(snapshot)).toBeCloseTo(1.16, 8);
    expect(snapshot.balanceUsd).toBe(0);
    snapshot.wallets.jumptask.balanceUsd += .10;
    expect(honeygainCardBalance(snapshot)).toBeCloseTo(1.26, 8);
  });
  it("keeps normal wallet balances and missing readings intact", () => {
    expect(honeygainCardBalance({ balanceUsd: 3.5 })).toBe(3.5);
    expect(honeygainCardBalance(null)).toBeNull();
  });
});
