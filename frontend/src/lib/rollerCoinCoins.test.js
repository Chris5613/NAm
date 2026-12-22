import {describe,it,expect} from "vitest";
import {updateRollerCoinCoinWallet,rollerCoinWalletValue,rollerCoinTotalWalletValue,rollerCoinCombinedTracker} from "./rollerCoinCoins";
describe("RollerCoin multi-coin tracking",()=>{
  it("keeps TRX separate and does not count the first BNB balance as income",()=>{
    let t={selectedCoin:"BNB",currentTrxBalance:10,lastTrxPrice:.25,daily:{"2026-12-22":{usd:1}}};
    const p=(balance,at)=>({currency:"BNB",current_balance:balance,coin_usd_price:600,balance_synced_at:at});
    t=updateRollerCoinCoinWallet(t,p(.01,"2026-12-22T18:00:00Z"));
    expect(t.coinWallets.BNB.daily).toEqual({});
    expect(rollerCoinWalletValue(t)).toBe(6);
    t=updateRollerCoinCoinWallet(t,p(.012,"2026-12-22T19:00:00Z"));
    expect(rollerCoinTotalWalletValue(t)).toBeCloseTo(9.7);
    expect(rollerCoinCombinedTracker(t).walletDaily["2026-12-22"].usd).toBeCloseTo(2.2);
    expect(updateRollerCoinCoinWallet(t,p(1,"2026-12-22T18:00:00Z"))).toBe(t);
    t=updateRollerCoinCoinWallet(t,p(0,"2026-12-22T20:00:00Z"));
    expect(t.coinWallets.BNB.daily["2026-12-22"].usd).toBeCloseTo(1.2);
    expect(t.currentTrxBalance).toBe(10);
  });
});
