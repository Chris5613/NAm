export const GEM_CASHOUT_USD = 0.009;
const RARE_ITEMS = [
  {id:"i70000", name:"Boss Token"},
  {id:"i70011", name:"Key Fragment"},
  {id:"i70012", name:"Shiny Stone Fragment"},
  {id:"i70013", name:"Bicycle Fragment"},
  {id:"i70018", name:"Sacrifice Bone"},
];
// User-reported market average for the regular Shiny Stone Fragment.
// Display-only fallback; synced quotes retain priority.
const RARE_MARKET_FALLBACKS = {
  i70012: {gems:36, at:"2026-12-30", source:"Market average reported Dec 30, 2026"},
};
export const NAMED_RARE_ITEMS = [
  {id:"boss:mega", name:"Mega Stone Fragment", gems:92},
  {id:"boss:mega-shiny", name:"Mega Shiny Stone Fragment", gems:607},
  {id:"boss:z-move", name:"Z-Move Fragment", gems:323},
  {id:"boss:aoe", name:"AoE TM Disk Piece", gems:415},
  {id:"rare:shiny-egg", name:"Shiny Egg Fragment", gems:411, boss:false, at:"2026-12-29"},
  {id:"boss:safari", name:"Safari Ticket", gems:294, at:"2026-12-29"},
  {id:"boss:mystic", name:"Mystic Ticket", gems:11000, at:"2026-12-29", source:"Community market 7-day average; only two sales in 30 days"},
];

export const gemAmount = value => typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;

// Persisted by the server; an identical refresh does not erase the last
// actual movement. A first quote has no movement unless a prior price exists.
function priceTrend(quote, older) {
  const stored = gemAmount(quote?.previousGems);
  const olderAt = Date.parse(older?.at || "");
  const currentAt = Date.parse(quote?.at || "");
  const comparison = stored ?? (Number.isFinite(olderAt) && olderAt < currentAt ? gemAmount(older?.gems) : null);
  return {previousGems:comparison, priceChangedAt:quote?.priceChangedAt || (comparison !== null && comparison !== quote?.gems ? quote?.at : null)};
}

// The server shares the newest recorded quote across all accounts. Fall back
// to the latest dated inventory quote only for snapshots without that cache.
export function rareItemValues(snapshot, accounts) {
  const regular = RARE_ITEMS.map(item => {
    const quote = snapshot?.rareItemQuotes?.[item.id];
    const price = gemAmount(quote?.gems);
    if (price !== null) return {...item, gems:price, at:quote.at || null, source:quote.source, ...priceTrend(quote,RARE_MARKET_FALLBACKS[item.id])};
    let fallback = null;
    for (const account of accounts) {
      const row = account.rareItems?.find(i => i.itemId === item.id);
      const gems = gemAmount(row?.averageGemPrice);
      const at = account.rareItemsSeenAt;
      if (gems !== null && at && Number.isFinite(Date.parse(at)) &&
          (!fallback || Date.parse(at) > Date.parse(fallback.at))) fallback = {gems, at};
    }
    if (fallback) return {...item, ...fallback};
    const market = RARE_MARKET_FALLBACKS[item.id];
    return market ? {...item, ...market} : {...item, gems:null, at:null};
  });
  const named = NAMED_RARE_ITEMS.map(item => {
    // Resolve real game IDs from named inventory rows; a catalog-only row
    // still displays the verified market average before anyone holds it.
    const holdings=accounts.flatMap(account=>(account.rareItems||[]).filter(row=>row.name===item.name).map(row=>({row,at:account.rareItemsSeenAt})));
    const latest=holdings.filter(h=>gemAmount(h.row.averageGemPrice)!==null).sort((a,b)=>String(b.at||"").localeCompare(String(a.at||"")))[0];
    const byName=Object.entries(snapshot?.rareItemQuotes||{}).filter(([,q])=>q.name===item.name && gemAmount(q.gems)!==null).sort((a,b)=>String(b[1].at||"").localeCompare(String(a[1].at||"")))[0];
    const actualId=byName?.[0]||latest?.row.itemId||holdings[0]?.row.itemId;
    const quote=actualId?snapshot?.rareItemQuotes?.[actualId]:null;
    const price=gemAmount(quote?.gems)??gemAmount(latest?.row.averageGemPrice)??item.gems;
    return {...item,id:actualId||item.id,gems:price,at:quote?.at||latest?.at||item.at||"2026-12-30",
      source:quote?.source||(quote||latest?undefined:item.source||`Community market 7-day average, ${item.at||"2026-12-30"}`), ...priceTrend(quote, {...item,at:item.at||"2026-12-30"})};
  });
  return [...regular,...named].map(item => {
    const quote = snapshot?.publicMarketScan?.quotes?.[item.name];
    const marketAt = Date.parse(quote?.at || "");
    const previousAt = Date.parse(item.at || "");
    if (gemAmount(quote?.gems) !== null && Number.isFinite(marketAt) &&
        (!Number.isFinite(previousAt) || marketAt > previousAt)) {
      return {...item, gems:quote.gems, at:quote.at, source:quote.source, ...priceTrend(quote,item)};
    }
    return {...item,...priceTrend(item,quote)};
  });
}

export function accountRareValues(accounts, quotes) {
  const prices = new Map(quotes.map(quote => [quote.id, quote.gems]));
  const namedPrices = new Map(quotes.filter(quote=>NAMED_RARE_ITEMS.some(item=>item.name===quote.name)).map(quote=>[quote.name,quote.gems]));
  return accounts.map(account => {
    if (!account.rareItemsSeenAt || !Array.isArray(account.rareItems))
      return {username:account.username, pcName:account.pcName, gems:null, unpriced:0, unscanned:true};
    let gems = 0, known = 0, unpriced = 0;
    for (const item of account.rareItems) {
      if ((!prices.has(item.itemId) && !namedPrices.has(item.name)) || !Number.isSafeInteger(item.quantity) || item.quantity <= 0) continue;
      const price = namedPrices.has(item.name) ? namedPrices.get(item.name) : prices.get(item.itemId);
      if (price == null) unpriced += item.quantity;
      else { gems += item.quantity * price; known += item.quantity; }
    }
    return {username:account.username, pcName:account.pcName, gems:known || !unpriced ? gems : null, unpriced, unscanned:false};
  });
}

// Always use the complete live account feed, never the dashboard preview.
export function pokeIdleCardSnapshot(snapshot) {
  if (!snapshot?.lastSyncedAt || !snapshot.accounts || typeof snapshot.accounts !== "object") return null;
  const accounts = Object.values(snapshot.accounts).filter(account => account && account.username);
  if (!accounts.length) return null;
  const quotes = rareItemValues(snapshot, accounts);
  const values = accountRareValues(accounts, quotes);
  const prices = new Map(quotes.map(quote => [quote.id, quote.gems]));
  const namedPrices = new Map(quotes.filter(quote => NAMED_RARE_ITEMS.some(item => item.name === quote.name)).map(quote => [quote.name, quote.gems]));
  const balanceUsd = accounts.reduce((sum, account) => sum + Number(account.balanceUsd || 0), 0);
  return {
    ...snapshot,
    accounts: accounts.map(account => ({
      ...account,
      rareItems: (account.rareItems || []).map(item => ({
        ...item,
        averageGemPrice: namedPrices.has(item.name) ? namedPrices.get(item.name) : prices.get(item.itemId) ?? null,
      })),
    })),
    balanceUsd,
    accountCount: accounts.length,
    rareEstimateUsd: values.reduce((sum, value) => sum + (value.gems ?? 0) * GEM_CASHOUT_USD, 0),
    hasPricedInventory: values.some(value => value.gems !== null && value.gems > 0),
  };
}
