import {
  earningsCacheKey, validateBackendEarningsSnapshot,
  readBackendEarningsCache, writeBackendEarningsCache,
  clearBackendEarningsCache, EARNINGS_DASHBOARD_MAX_AGE_MS,
} from "./backendEarningsCache";

function store() {
  const entries = new Map();
  return {
    get length() { return entries.size; },
    key: i => [...entries.keys()][i] || null,
    getItem: k => entries.get(k) || null,
    setItem: (k, v) => entries.set(k, v),
    removeItem: k => entries.delete(k),
  };
}
function backend(month = "2026-11", todayKey = "2026-11-14") {
  const days = [...Array(30)].map((_, i) => ({
    key: month + "-" + String(i + 1).padStart(2,"0"), day: String(i + 1),
    date: month + "-" + String(i + 1).padStart(2, "0"), label: "Nov " + (i+1),
    value: i === 13 ? 5.81 : i < 13 ? 0 : null,
    future: i > 13, sources: i === 13 ? {Kryptex:3.43,Loopscale:2.38} : {},
  }));
  return { sourceOfCalculation:"backend-postgres", month, todayKey,
    days, weekDays: [...Array(7)].map((_,i) => ({
      key:"2026-11-"+String(9+i).padStart(2,"0"),day:"Mon",date:"Nov",value:i===5?5.81:0,
    })), monthTotalUsd: 5.81, todayTotalUsd: 5.81, yesterdayTotalUsd: 0,
    weeklyTotalUsd:5.81, yesterdayDay:"2026-11-13",
    todaySources:{Kryptex:3.43,Loopscale:2.38},
    monthlySources:{Kryptex:3.43,Loopscale:2.38},
    calculatedAt:"2026-11-15T03:50:00Z",
  };
}
test("backend only and source-total parity validation", () => {
  const data = backend();
  expect(validateBackendEarningsSnapshot(data,"2026-11","2026-11-14")).not.toBeNull();
  expect(validateBackendEarningsSnapshot({...data,sourceOfCalculation:"browser"},"2026-11","2026-11-14")).toBeNull();
  expect(validateBackendEarningsSnapshot({...data,monthTotalUsd:200},"2026-11","2026-11-14")).toBeNull();
  expect(validateBackendEarningsSnapshot({...data,todayTotalUsd:6},"2026-11","2026-11-14")).toBeNull();
});
test("the cache retains recorded NEB and PRL rental earnings separately", () => {
  const storage = store(), data = backend();
  data.rentalEarnings = {today: {nebUsd: .60}, month: {nebUsd: 1, kryptexPrlUsd: 1.25}};
  writeBackendEarningsCache(7, "2026-11", data, storage);
  const cached = readBackendEarningsCache(7, "2026-11", "2026-11-14", storage);
  expect(cached.data.rentalEarnings).toEqual({
    today: {nebUsd: .60, kryptexPrlUsd: null},
    month: {nebUsd: 1, kryptexPrlUsd: 1.25},
  });
});
test("cached dashboard is account-specific and not reused on Pacific midnight", () => {
  const storage = store(), data = backend(), now = Date.parse("2026-11-15T04:00:00Z");
  writeBackendEarningsCache(7,"2026-11",data,storage,now);
  expect(readBackendEarningsCache(7,"2026-11","2026-11-14",storage,now+1).data.todayTotalUsd).toBe(5.81);
  expect(readBackendEarningsCache(8,"2026-11","2026-11-14",storage,now+1)).toBeNull();
  expect(readBackendEarningsCache(7,"2026-11","2026-11-15",storage,now+1)).toBeNull();
});
test("delayed lower timestamp response cannot replace newer earnings", () => {
  const storage=store(), data=backend(), now=Date.parse("2026-11-15T04:00:00Z");
  const newer={...data,calculatedAt:"2026-11-15T04:00:00Z"};
  writeBackendEarningsCache(7,"2026-11",newer,storage,now);
  const written=writeBackendEarningsCache(7,"2026-11",data,storage,now+1);
  expect(written.data.calculatedAt).toBe(newer.calculatedAt);
});
test("cache expires and logout only clears current user", () => {
  const storage=store(), data=backend(), now=Date.parse("2026-11-15T04:00:00Z");
  writeBackendEarningsCache(7,"2026-11",data,storage,now);
  writeBackendEarningsCache(8,"2026-11",data,storage,now);
  expect(readBackendEarningsCache(7,"2026-11","2026-11-14",storage,now+EARNINGS_DASHBOARD_MAX_AGE_MS+1)).toBeNull();
  clearBackendEarningsCache(8,storage);
  expect(storage.getItem(earningsCacheKey(8,"2026-11"))).toBeNull();
  expect(earningsCacheKey(7,"2026-11")).not.toBe(earningsCacheKey(8,"2026-11"));
});

test("provisional source evidence survives validation and session caching", () => {
  const storage = store();
  const data = backend();
  const row = data.days.find(item => item.key === "2026-11-14");
  row.sources = { Kryptex: 3.43, Loopscale: 2.38 };
  row.provenance = {
    Kryptex: "confirmed-kryptex-mining-day",
    Loopscale: "legacy-server-receipt",
  };
  row.provisionalSources = ["Loopscale"];
  row.correctedSourcesUsd = { Kryptex: -0.7 };
  data.fullyVerified = false;
  const saved = writeBackendEarningsCache(7, "2026-11", data, storage);
  expect(saved.data.fullyVerified).toBe(false);
  expect(saved.data.reviewDays).toEqual([{
    date: "2026-11-14", sources: ["Loopscale"],
    corrections: { Kryptex: -0.7 },
  }]);
  const reloaded = readBackendEarningsCache(7, "2026-11",
    "2026-11-14", storage);
  expect(reloaded.data.days[13].provenance.Loopscale).toBe("legacy-server-receipt");
  expect(reloaded.data.days[13].provisionalSources).toEqual(["Loopscale"]);
  expect(reloaded.data.fullyVerified).toBe(false);
});

test("confirmed corrections are retained without inventing unresolved receipts", () => {
  const data = backend();
  const row = data.days.find(item => item.key === "2026-11-14");
  row.provisionalSources = [];
  row.correctedSourcesUsd = { Kryptex: 0.12 };
  data.fullyVerified = true;
  const normalized = validateBackendEarningsSnapshot(data, "2026-11", "2026-11-14");
  expect(normalized.fullyVerified).toBe(true);
  expect(normalized.reviewDays[0].corrections.Kryptex).toBe(0.12);
  expect(normalized.reviewDays[0].sources).toEqual([]);
});

test("backend ledger comparison survives the earnings dashboard cache", () => {
  const storage = store();
  const data = backend();
  data.monthAccountingComparison = {
    source: "yield_monthly_snapshots_v1",
    status: "different-basis",
    bookedTotalUsd: 4.4,
    datedTotalUsd: 5.81,
    differenceUsd: 1.41,
    locked: false,
    providerDifferences: [
      { provider: "Lulo", differenceUsd: 1.41, provisionalDaily: true },
    ],
  };
  writeBackendEarningsCache(7, "2026-11", data, storage);
  const cached = readBackendEarningsCache(7, "2026-11",
    "2026-11-14", storage);
  expect(cached.data.monthAccountingComparison.bookedTotalUsd).toBe(4.4);
  expect(cached.data.monthAccountingComparison.differenceUsd).toBe(1.41);
  expect(cached.data.monthAccountingComparison.providerDifferences[0].provisionalDaily)
    .toBe(true);
  expect(cached.data.monthTotalUsd).toBe(5.81);
});

test("server lifetime income is preserved but never recalculated from daily rows", () => {
  const data = backend();
  data.lifetimeEarned = {
    totalUsd: 615.693122, fromMonth: "2026-09",
    throughMonth: "2026-11", source: "recorded-income-history-v1",
  };
  const cached = writeBackendEarningsCache(7, "2026-11", data, store());
  expect(cached.data.lifetimeEarned.totalUsd).toBe(615.693122);
  const wrong = {...data, lifetimeEarned: {...data.lifetimeEarned, source: "browser"}};
  expect(validateBackendEarningsSnapshot(wrong, "2026-11", "2026-11-14").lifetimeEarned).toBeNull();
});

test("invalid backend comparison never becomes the booked monthly total", () => {
  const data = backend();
  data.monthAccountingComparison = {
    source: "yield_monthly_snapshots_v1", status: "invalid-snapshot",
    bookedTotalUsd: 1000000, differenceUsd: -999999,
  };
  const validated = validateBackendEarningsSnapshot(data, "2026-11", "2026-11-14");
  expect(validated.monthAccountingComparison).toBeNull();
  expect(validated.monthTotalUsd).toBe(5.81);
});

test("unified backend response preserves booked month history in session cache", () => {
  const storage = store();
  const data = backend();
  data.incomeHistory = {
    sourceOfCalculation: "backend-persisted-income-history",
    currentMonth: "2026-11",
    months: [
      { monthKey: "2026-09", total: 14.75, sources: { Kryptex: 14.75 } },
      { monthKey: "2026-10", total: 31.5, sources: { Kryptex: 20, Salad: 11.5 } },
      { monthKey: "2026-11", total: 12.25, sources: { Kryptex: 12.25 } },
    ],
  };
  const saved = writeBackendEarningsCache(7, "2026-11", data, storage);
  expect(saved.data.incomeHistory.months.map(row => row.total))
    .toEqual([14.75, 31.5, 12.25]);
  const read = readBackendEarningsCache(7, "2026-11", "2026-11-14", storage);
  expect(read.data.incomeHistory).toEqual(saved.data.incomeHistory);
  expect(read.data.monthTotalUsd).toBe(5.81);
  expect(read.data.weeklyTotalUsd).toBe(5.81);
});

test("untrusted or cross-month source history cannot populate the yearly chart", () => {
  const data = backend();
  data.incomeHistory = {
    sourceOfCalculation: "browser",
    currentMonth: "2026-11",
    months: [{monthKey: "2026-10", total: 999, sources: { Fake: 999 }}],
  };
  expect(validateBackendEarningsSnapshot(data, "2026-11", "2026-11-14")
    .incomeHistory).toBeNull();
  data.incomeHistory.sourceOfCalculation = "backend-persisted-income-history";
  data.incomeHistory.currentMonth = "2026-10";
  expect(validateBackendEarningsSnapshot(data, "2026-11", "2026-11-14")
    .incomeHistory).toBeNull();
  data.incomeHistory.currentMonth = "2026-11";
  data.incomeHistory.months[0].total = Infinity;
  expect(validateBackendEarningsSnapshot(data, "2026-11", "2026-11-14")
    .incomeHistory).toBeNull();
});

test("earnings load immediately from durable saved backend snapshot after tab session is lost", () => {
  const session = store(), durable = store();
  const previousWindow = global.window;
  global.window = {sessionStorage: session, localStorage: durable};
  try {
    const data = backend();
    const now = Date.parse("2026-11-15T04:00:00Z");
    writeBackendEarningsCache(7, "2026-11", data, undefined, now);
    expect(session.length).toBe(1);
    expect(durable.length).toBe(1);
    session.removeItem(earningsCacheKey(7, "2026-11"));
    const saved = readBackendEarningsCache(7, "2026-11", "2026-11-14",
      undefined, now + 5_000);
    expect(saved.data.todayTotalUsd).toBe(5.81);
    expect(readBackendEarningsCache(8, "2026-11", "2026-11-14",
      undefined, now + 5_000)).toBeNull();
    expect(readBackendEarningsCache(7, "2026-11", "2026-11-15",
      undefined, now + 5_000)).toBeNull();
    clearBackendEarningsCache(7);
    expect(session.length).toBe(0);
    expect(durable.length).toBe(0);
  } finally {
    global.window = previousWindow;
  }
});

test("Bixberry and Honeygain share authenticated cached load without inflating earnings", () => {
  const storage = store();
  const data = backend();
  data.projectObservations = {
    bixberry: {currentBalance:0.3912,lastSyncedAt:"2026-11-14T15:42:00Z"},
    honeygain: {
      latest:{jumpTaskBalanceCredits:620.3,balanceUsd:0.6203,
        evidenceLabel:"JumpTask",observedAt:"2026-11-14T15:41:00Z"},
      balanceUsd:0.6203,
      dailyHistory:{"2026-11-14":{lastCredits:620.3}},
      sourceOfCalculation:"backend-jumptask-observed-balance",
      bookedFinancialIncome:false,
    },
  };
  const saved = writeBackendEarningsCache(7,"2026-11",data,storage);
  expect(saved.data.projectObservations.bixberry.currentBalance).toBe(0.3912);
  expect(saved.data.projectObservations.honeygain.balanceUsd).toBe(0.6203);
  expect(saved.data.todayTotalUsd).toBe(5.81);
  expect(saved.data.todaySources.Honeygain).toBeUndefined();
  const preview = readBackendEarningsCache(7,"2026-11","2026-11-14",storage);
  expect(preview.data.projectObservations).toEqual(saved.data.projectObservations);
  const invalid = validateBackendEarningsSnapshot({...data,
    projectObservations:{...data.projectObservations,
      honeygain:{...data.projectObservations.honeygain,
        bookedFinancialIncome:true}}},"2026-11","2026-11-14");
  expect(invalid.projectObservations.honeygain).toBeNull();
});

test("the Neb card receives its own dated earnings without changing dashboard totals", () => {
  const data = backend();
  data.projectObservations = {neb: {todayUsd: .31}};
  const snapshot = validateBackendEarningsSnapshot(data, "2026-11", "2026-11-14");
  expect(snapshot.projectObservations.neb).toEqual({todayUsd: .31});
  expect(snapshot.todaySources).toEqual(data.todaySources);

  data.projectObservations.neb.todayUsd = -1;
  expect(validateBackendEarningsSnapshot(data, "2026-11", "2026-11-14")
    .projectObservations.neb).toBeNull();
});

test("weekly sources survive validation and cache reload, including older responses", () => {
  const data = backend(), storage = store();
  data.days[9].sources = {Kryptex: 3.58, Loopscale: .86};
  data.days[9].value = 4.44;
  data.monthTotalUsd += 4.44;
  data.weekDays[1].value = 4.44;
  data.weeklyTotalUsd += 4.44;
  const saved = writeBackendEarningsCache(7, "2026-11", data, storage);
  expect(saved.data.weekDays[1].sources).toEqual({Kryptex:3.58, Loopscale:.86});
  const cached = readBackendEarningsCache(7, "2026-11", "2026-11-14", storage);
  expect(cached.data.weekDays[1].sources).toEqual({Kryptex:3.58, Loopscale:.86});
  expect(cached.data.weekDays[5].sources).toEqual(data.todaySources);
});

test("weekly sources outside the displayed month are retained from the backend", () => {
  const data = backend();
  data.weekDays[0] = {key:"2026-10-31", day:"Sat", value:4.5, sources:{Kryptex:4.5}};
  data.weekDays[6] = {key:"2026-11-15", day:"Sun", future:true, value:null, sources:{Kryptex:99}};
  const result = validateBackendEarningsSnapshot(data, "2026-11", "2026-11-14");
  expect(result.weekDays[0].sources).toEqual({Kryptex:4.5});
  expect(result.weekDays[6].sources).toEqual({});
});


test("Grass and PokeIdle observations survive both dashboard validation and cache round-trip", () => {
  const data = backend(), storage = store(), stamp = "2026-11-14T15:42:00Z";
  data.projectObservations = {
    grass: {lastSyncedAt:stamp, uptimeSeconds:506760, uptimePoints:30270.4, networkPoints:954.9871,
      networks:[{name:"Home",status:"Online",score:"100%",uptimeSeconds:500,secret:"exclude"}], daily:{secret:"exclude"}},
    pokeidle: {lastSyncedAt:stamp, gems:0,balanceUsd:0, walletHistorySeenAt:stamp,
      salesGems:100,purchaseGems:120,depositGems:20,withdrawalGems:0,pvpRewardGems:0,
      lifetimeEarnedUsd:.9,lifetimeNetUsd:-.18,walletUnparsedRows:2,walletRows:{secret:"exclude"}},
  };
  const saved = writeBackendEarningsCache(7,"2026-11",data,storage);
  const cached = readBackendEarningsCache(7,"2026-11","2026-11-14",storage).data;
  expect(cached.projectObservations).toEqual(saved.data.projectObservations);
  expect(cached.projectObservations.grass.uptimeSeconds).toBe(506760);
  expect(cached.projectObservations.grass.uptimePoints).toBe(30270.4);
  expect(cached.projectObservations.grass.networkPoints).toBe(954.9871);
  expect(cached.projectObservations.grass.networks[0].secret).toBeUndefined();
  expect(cached.projectObservations.grass.daily).toBeUndefined();
  expect(cached.projectObservations.pokeidle.gems).toBe(0);
  expect(cached.projectObservations.pokeidle.balanceUsd).toBe(0);
  expect(cached.projectObservations.pokeidle.lifetimeNetUsd).toBe(-.18);
  expect(cached.projectObservations.pokeidle.walletRows).toBeUndefined();
  expect(cached.projectObservations.pokeidle.walletHistorySeenAt).toBe(stamp);
  expect(cached.todayTotalUsd).toBe(5.81);
  expect(cached.todaySources.PokeIdle).toBeUndefined();
  expect(cached.todaySources.Grass).toBeUndefined();
});

test("invalid or absent reward observations do not become zero or invalidate the earnings snapshot", () => {
  const data = backend();
  data.projectObservations = {grass:{lastSyncedAt:"invalid",uptimeSeconds:1,uptimePoints:0,networkPoints:0},
    pokeidle:{lastSyncedAt:"2026-11-14T15:42:00Z",gems:-1,balanceUsd:0}};
  const checked = validateBackendEarningsSnapshot(data,"2026-11","2026-11-14");
  expect(checked.projectObservations.grass).toBeNull();
  expect(checked.projectObservations.pokeidle).toBeNull();
  expect(checked.monthTotalUsd).toBe(5.81);
});


test("PokeIdle rare inventories survive cache round-trip with distinct usernames", () => {
  const data = backend(), stamp = "2026-11-14T15:42:00Z";
  const account = {username:"Cloud98",lastSyncedAt:stamp,gems:10,balanceUsd:.09,
    rareItemsSeenAt:stamp,rareItems:[{itemId:"i70000",name:"Boss Token",quantity:1,averageGemPrice:7,secret:"drop"}],
    walletRows:{secret:{}},lifetimeEarnedUsd:0};
  data.projectObservations = {pokeidle:{lastSyncedAt:stamp,gems:10,balanceUsd:.09,accounts:{
    cloud98:account, second:{...account,username:"Second",gems:0,balanceUsd:0,rareItems:[]}
  }}};
  const first=validateBackendEarningsSnapshot(data,"2026-11","2026-11-14");
  const second=validateBackendEarningsSnapshot(first,"2026-11","2026-11-14");
  expect(first.projectObservations.pokeidle.accounts.length).toBe(2);
  expect(second.projectObservations.pokeidle.accounts).toEqual(first.projectObservations.pokeidle.accounts);
  expect(first.projectObservations.pokeidle.accounts[0].rareItems[0].averageGemPrice).toBe(7);
  expect(first.projectObservations.pokeidle.accounts[0].rareItems[0].secret).toBeUndefined();
  expect(first.projectObservations.pokeidle.accounts[0].walletRows).toBeUndefined();
  expect(first.todayTotalUsd).toBe(data.todayTotalUsd);
});

test("Grass current stage totals and distinct epochs survive live validation and cache round-trip", () => {
  const data = backend(), storage = store(), stamp = "2026-11-14T15:42:00Z";
  data.projectObservations = {grass:{lastSyncedAt:stamp, uptimeSeconds:751320, uptimePoints:44126.9,
    networkPoints:1370.7505, currentStage:3, currentEpoch:7, stageHistoryCurrent:true,
    stageNetworkPoints:2307.7973, stages:{"3":{stage:3, observedAt:stamp,
      networkPoints:2307.7973, epochs:{"6":{epoch:6,networkPoints:937.0468},
        "7":{epoch:7,networkPoints:1370.7505}}}}}};
  const checked = validateBackendEarningsSnapshot(data,"2026-11","2026-11-14");
  expect(checked.projectObservations.grass.stageNetworkPoints).toBe(2307.7973);
  expect(checked.projectObservations.grass.currentStage).toBe(3);
  expect(checked.projectObservations.grass.stages["3"].epochs["6"].networkPoints).toBe(937.0468);
  expect(checked.projectObservations.grass.networkPoints).toBe(1370.7505);
  writeBackendEarningsCache(7,"2026-11",data,storage);
  const cached = readBackendEarningsCache(7,"2026-11","2026-11-14",storage).data;
  expect(cached.projectObservations.grass).toEqual(checked.projectObservations.grass);
  expect(cached.todaySources.Grass).toBeUndefined();
  data.projectObservations.grass.stageHistoryCurrent = false;
  expect(validateBackendEarningsSnapshot(data,"2026-11","2026-11-14").projectObservations.grass.stageHistoryCurrent).toBe(false);
  data.projectObservations.grass.stageNetworkPoints = 99999;
  expect(validateBackendEarningsSnapshot(data,"2026-11","2026-11-14").projectObservations.grass.stageNetworkPoints).toBeUndefined();
});


test("PokeIdle includes all 12 inventories in live and cached totals", () => {
  const data = backend(), storage = store(), stamp = "2026-11-14T15:42:00Z";
  const accounts = Object.fromEntries(Array.from({length:12}, (_, i) => [
    "account" + i, {username:"Account " + i, lastSyncedAt:stamp, gems:0, balanceUsd:0,
      rareItemsSeenAt:stamp, rareItems:[{itemId:"i70000", name:"Boss Token", quantity:i+1, averageGemPrice:8}],
      walletRows:{secret:"excluded"}}
  ]));
  data.projectObservations = {pokeidle:{lastSyncedAt:stamp,gems:0,balanceUsd:0,accounts}};
  const live = validateBackendEarningsSnapshot(data,"2026-11","2026-11-14");
  writeBackendEarningsCache(7,"2026-11",data,storage);
  const cached = readBackendEarningsCache(7,"2026-11","2026-11-14",storage).data;
  for (const snapshot of [live,cached]) {
    const rows = snapshot.projectObservations.pokeidle.accounts;
    expect(rows.length).toBe(12);
    expect(rows[11].username).toBe("Account 11");
    expect(rows[11].walletRows).toBeUndefined();
    const gems = rows.flatMap(a => a.rareItems).reduce((sum,i)=>sum+i.quantity*i.averageGemPrice,0);
    expect(gems).toBe(624);
    expect(snapshot.todayTotalUsd).toBe(data.todayTotalUsd);
  }
});
