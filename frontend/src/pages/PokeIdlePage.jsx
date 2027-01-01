import { useEffect, useMemo, useRef, useState } from "react";
import { Bell, Monitor } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/lib/AuthContext";
import { api } from "@/lib/apiClient";
import { pokeIdleDropFeed, usePokeIdleSnapshot } from "@/lib/pokeIdleNotifications";
export { pokeIdleDropFeed };

const number = value => Number(value || 0).toLocaleString("en-US");
const time = stamp => stamp && Number.isFinite(Date.parse(stamp)) ? new Date(stamp).toLocaleString() : "Not synced";
const panel = "rounded-xl border border-[#292c32] bg-[#111419]";

const GEM_CASHOUT_USD = 0.009;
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
const NAMED_RARE_ITEMS = [
  {id:"boss:mega", name:"Mega Stone Fragment", gems:92},
  {id:"boss:mega-shiny", name:"Mega Shiny Stone Fragment", gems:607},
  {id:"boss:z-move", name:"Z-Move Fragment", gems:323},
  {id:"boss:aoe", name:"AoE TM Disk Piece", gems:415},
  {id:"rare:shiny-egg", name:"Shiny Egg Fragment", gems:411, boss:false, at:"2026-12-29"},
  {id:"boss:safari", name:"Safari Ticket", gems:294, at:"2026-12-29"},
  {id:"boss:mystic", name:"Mystic Ticket", gems:11000, at:"2026-12-29", source:"Community market 7-day average; only two sales in 30 days"},
];
const bossNames = new Set(NAMED_RARE_ITEMS.filter(item=>item.boss!==false).map(item=>item.name));
function ItemLabel({name}) {
  return <>{name}{bossNames.has(name) && <> <span className="text-[#fbcfe8]">(Boss Drop)</span></>}</>;
}
const gemAmount = value => typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
const usd = gems => gems == null ? "—" : new Intl.NumberFormat("en-US", {style:"currency", currency:"USD"}).format(gems * GEM_CASHOUT_USD);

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

export function sortPokeIdleValues(values) {
  return [...values].sort((a,b) => {
    if ((a.gems === null) !== (b.gems === null)) return a.gems === null ? 1 : -1;
    return (b.gems ?? 0) - (a.gems ?? 0) ||
      (a.username || a.name).localeCompare(b.username || b.name);
  });
}

// Combine the displayed balance rows without changing the underlying account inventories.
export function groupAccountRareValues(values) {
  const groups = new Map();
  for (const account of values) {
    const pc = String(account.pcName || "").trim().toLowerCase();
    const name = ["ny pc", "ny"].includes(pc) ? "NY" : /^cloud/i.test(account.username) ? "Cloud" : /^poki/i.test(account.username) ? "Poki" : account.username;
    const key = name.toLowerCase();
    const group = groups.get(key) || {username:name, gems:null, unpriced:0, unscanned:0, accountCount:0};
    if (account.gems !== null) group.gems = (group.gems ?? 0) + account.gems;
    group.unpriced += account.unpriced;
    group.unscanned += account.unscanned ? 1 : 0;
    group.accountCount += 1;
    groups.set(key, group);
  }
  return [...groups.values()];
}

function AccountValues({values, loading}) {
  const grouped = groupAccountRareValues(values);
  const known = values.filter(account => account.gems !== null);
  const total = known.length ? known.reduce((sum, account) => sum + account.gems, 0) : null;
  const unpriced = values.reduce((sum, account) => sum + account.unpriced, 0);
  const unscanned = values.filter(account => account.unscanned).length;
  return <section className={panel+" flex min-h-[112px] min-w-0 flex-col overflow-hidden p-4 xl:col-start-2 xl:row-start-2"} aria-label="Account values">
    <h2 className="shrink-0 text-lg font-semibold text-white">Account values</h2>
    <div className="mt-1 min-h-0 flex-1 overflow-y-auto text-[14px] leading-5">
      {loading ? <p className="py-1 text-[#9ca3af]">Loading accounts…</p> : !values.length ? <p className="py-1 text-[#9ca3af]">No accounts synced</p> : sortPokeIdleValues(grouped).map(account => <div key={account.username.toLowerCase()} className="flex items-center justify-between gap-2 py-0.5">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-1">
          <span className="break-words">{account.username}</span>
          {account.unscanned > 0 && <span className="text-[11px] text-[#9ca3af]">{account.unscanned===account.accountCount ? "Not scanned" : `(${account.unscanned} not scanned)`}</span>}
          {account.unpriced > 0 && <span className="text-[11px] text-[#9ca3af]">({number(account.unpriced)} unpriced)</span>}
        </div>
        <span className={"shrink-0 font-semibold tabular-nums "+(account.gems===null?"text-[#9ca3af]":"text-emerald-400")}>{usd(account.gems)}</span>
      </div>)}
    </div>
    {(unpriced>0||unscanned>0) && <p className="mt-1 shrink-0 text-[11px] text-[#9ca3af]">Unpriced items and unscanned accounts excluded.</p>}
    <div className="mt-auto flex shrink-0 justify-between gap-2 pt-2 text-[14px] font-semibold"><span>Total known value</span><span className="tabular-nums text-emerald-400">{usd(total)}</span></div>
  </section>;
}

function GemPrice({quote}) {
  if (quote.gems === null) return "—";
  const old = gemAmount(quote.previousGems);
  const change = old === null ? 0 : Math.round((quote.gems - old) * 1000000) / 1000000;
  return <span className="inline-flex items-baseline justify-end gap-1 whitespace-nowrap">
    <span>{number(quote.gems)}</span>
    {change !== 0 && <span className={"text-xs font-semibold "+(change > 0 ? "text-emerald-400" : "text-red-400")} title={"Previous price: "+number(old)+" Gems"+(quote.priceChangedAt?" · Changed "+time(quote.priceChangedAt):"")}>{change > 0 ? "+" : "−"}{number(Math.abs(change))}</span>}
  </span>;
}

function RareItemValues({quotes, scan}) {
  const scanStatus = ({ok:"Public feed synced",paused:"Public feed paused",stale:"Public feed stale",unavailable:"Public feed unavailable",blocked:"Public feed disabled"})[scan?.status];
  const fresh = quotes.filter(q=>q.source==="Game market average" && Date.now()-Date.parse(q.at)<86400000).length;
  return <section className={panel+" min-w-0 p-4 xl:col-start-2 xl:row-start-3"} aria-label="Rare item values">
    <div className="flex items-baseline justify-between gap-2"><div className="flex flex-wrap items-center justify-between gap-1">
      <h2 className="text-lg font-semibold text-white">Rare item values</h2>
      {scanStatus && <span className={"text-[11px] "+(scan.status==="ok"?"text-emerald-400":"text-[#9ca3af]")} title={[scan.message,scan.checkedAt?"Checked "+time(scan.checkedAt):"",scan.lastSuccessAt?"Last accepted public prices "+time(scan.lastSuccessAt):""].filter(Boolean).join(" · ")}>{scanStatus}</span>}
    </div><span className="shrink-0 text-xs text-[#9ca3af]" title="Number of items read from the game within the last 24 hours. Hover each row for its last recorded time.">{fresh}/{quotes.length} current</span></div>
    <table className="mt-1 w-full table-fixed text-[14px] leading-5">
      <thead className="text-[#9ca3af]"><tr className="border-b border-[#292c32]"><th scope="col" className="pb-1 text-left font-medium">Item</th><th scope="col" className="w-[104px] pb-1 text-right font-medium">Gems</th><th scope="col" className="w-[76px] pb-1 text-right font-medium" title="Converted at $0.009 per gem">USD</th></tr></thead>
      <tbody className="divide-y divide-[#292c32]">{sortPokeIdleValues(quotes).map(quote=><tr key={quote.id} title={quote.gems===null?"No recorded market price":[quote.source||"Last known market average",quote.at?"Recorded "+time(quote.at):""].filter(Boolean).join(" · ")}>
        <th scope="row" className="break-words py-1 pr-1 text-left font-normal xl:whitespace-nowrap"><ItemLabel name={quote.name}/></th>
        <td className="py-1 text-right tabular-nums"><GemPrice quote={quote}/></td>
        <td className="py-1 text-right tabular-nums">{usd(quote.gems)}</td>
      </tr>)}</tbody>
    </table>
  </section>;
}

export function groupPokeIdleAccounts(accounts) {
  const grouped = new Map();
  for (const account of accounts) {
    const name = String(account.pcName || "").trim();
    const key = name ? "pc:" + name.toLowerCase() : "unassigned";
    if (!grouped.has(key)) grouped.set(key, {key, name:name || "Unassigned PC",accounts:[]});
    grouped.get(key).accounts.push(account);
  }
  const rank = group => ({"pc:main pc":0,"pc:cali pc":0,"pc:garage":1,"pc:oregon pc":1,"pc:ny pc":2,unassigned:4}[group.key] ?? 3);
  return [...grouped.values()].sort((a,b) => rank(a)-rank(b) || a.name.localeCompare(b.name));
}

// Start each highlight when the drop is first presented on the foreground page.
const HIGHLIGHT_MS = 60 * 60 * 1000;
function readFirstViewed(key) {
  try {
    const entries = JSON.parse(localStorage.getItem(key) || "[]");
    return new Map(entries.filter(entry => Array.isArray(entry) && typeof entry[0] === "string" && Number.isFinite(entry[1])));
  } catch { return new Map(); }
}
export function startPokeIdleHighlights(feed, firstViewed, acknowledged, visible, now = Date.now()) {
  if (!visible) return firstViewed;
  let next = firstViewed;
  for (const event of feed) {
    if (event.historical || acknowledged.has(event.key) || next.has(event.key)) continue;
    if (next === firstViewed) next = new Map(firstViewed);
    next.set(event.key, now);
  }
  return next;
}
export function activePokeIdleDrops(feed, firstViewed, now = Date.now()) {
  return feed.filter(event => {
    if (event.historical) return false;
    const viewed = firstViewed.get(event.key);
    return Number.isFinite(viewed) && viewed <= now && now - viewed < HIGHLIGHT_MS;
  });
}
function usePokeIdleHighlights(feed, acknowledged, user) {
  const key = user ? "nam:pokeidle:first-viewed:" + (user.id ?? user.username ?? "signed-in") : null;
  const [state, setState] = useState(() => ({key, viewed:key ? readFirstViewed(key) : new Map()}));
  const memory = useRef(state);
  const [now, setNow] = useState(Date.now);
  const viewed = state.key === key ? state.viewed : new Map();
  useEffect(() => {
    if (!key) return;
    const update = () => {
      const saved = readFirstViewed(key);
      const prior = memory.current.key === key ? memory.current.viewed : new Map();
      // Preserve the earliest view across open tabs and failed storage writes.
      const merged = new Map(prior);
      for (const [id, stamp] of saved) {
        if (!merged.has(id) || stamp < merged.get(id)) merged.set(id, stamp);
      }
      const stamp = Date.now();
      const visible = document.visibilityState === "visible" && document.hasFocus();
      const next = startPokeIdleHighlights(feed, merged, acknowledged, visible, stamp);
      if (next !== merged) {
        try { localStorage.setItem(key, JSON.stringify([...next])); } catch {}
      }
      memory.current = {key, viewed:next};
      setState(memory.current);
      setNow(stamp);
    };
    update();
    const storage = event => { if (event.key === key || event.key === null) update(); };
    document.addEventListener("visibilitychange", update);
    window.addEventListener("focus", update);
    window.addEventListener("storage", storage);
    return () => {
      document.removeEventListener("visibilitychange", update);
      window.removeEventListener("focus", update);
      window.removeEventListener("storage", storage);
    };
  }, [key, feed, acknowledged]);
  const highlights = useMemo(() => activePokeIdleDrops(feed, viewed, now), [feed, viewed, now]);
  useEffect(() => {
    if (!highlights.length) return;
    const nextExpiry = Math.min(...highlights.map(drop => viewed.get(drop.key) + HIGHLIGHT_MS));
    const timer = setTimeout(() => setNow(Date.now()), Math.max(0, nextExpiry - Date.now()) + 25);
    return () => clearTimeout(timer);
  }, [highlights, viewed]);
  return highlights;
}

function AccountCard({account, highlights, value}) {
  const items = account.rareItems || [];
  return <article className={panel + " min-w-0 p-3.5"}>
    <div className="flex items-baseline justify-between gap-2">
      <h3 className="min-w-0 break-words text-[15px] font-semibold text-white">{account.username}</h3>
      <span className={"shrink-0 whitespace-nowrap text-[15px] font-semibold tabular-nums "+(value?.gems == null ? "text-[#9ca3af]" : "text-emerald-400")} title={value?.unscanned ? "Backpack not scanned" : value?.unpriced ? `Known rare item value; ${number(value.unpriced)} unpriced items excluded` : "Estimated rare item value at $0.009 per Gem"} aria-label={"Estimated rare item value: "+usd(value?.gems)+(value?.unpriced?" (unpriced items excluded)":"")}>{usd(value?.gems)}{value?.gems != null && value.unpriced > 0 ? "*" : ""}</span>
    </div>
    <div className="mt-3 space-y-1.5">
      {!account.rareItemsSeenAt ? <p className="text-[13px] text-amber-400">Backpack not scanned</p> : !items.length ? <p className="text-[13px] text-[#9ca3af]">No rare items</p> : items.map(item=>{
        const gold = highlights.some(drop => drop.username.toLowerCase() === account.username.toLowerCase() && drop.itemId === item.itemId);
        return <div key={item.itemId} className={"flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1 rounded-md border px-2.5 py-2 text-[13px] " + (gold ? "border-[#d9af43] bg-[#d9af43]/[0.15] text-[#fbd978]" : "border-transparent bg-white/[0.035] text-[#e8ebef]")}>
          <span className="min-w-0 break-words"><ItemLabel name={item.name}/> <span className={gold?"text-[#fbd978]":"text-[#9ca3af]"}>×{number(item.quantity)}</span></span>
          {gold && <span className="shrink-0 text-[11px] font-semibold uppercase tracking-wide text-[#fbd978]" title="Rare drop highlighted for one hour after first viewing">New</span>}
        </div>;
      })}
    </div>
  </article>;
}

function DecreaseReview({event, account, onDone, onLater}) {
  const [selling,setSelling]=useState(false);
  const [gross,setGross]=useState("");
  const [fee,setFee]=useState("0");
  const [walletId,setWalletId]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const valid=gross.trim()!=="" && fee.trim()!=="" && Number.isFinite(Number(gross)) && Number.isFinite(Number(fee)) && Number(gross)>0 && Number(fee)>=0 && Number(fee)<=Number(gross);
  const credits=Object.entries(account.walletRows||{}).filter(([id,row])=>row.kind==="sale" && !Object.hasOwn(account.rareSaleAllocations||{},id) && row.date===event.date);
  const matching=valid ? credits.filter(([,row])=>Math.abs(row.gems-(Number(gross)-Number(fee)))<0.000001) : [];
  async function confirm(action) {
    if (busy || (action==="sold" && (!valid || (matching.length>0 && !walletId) || (walletId && walletId!=="manual" && !matching.some(([id])=>id===walletId))))) return;
    setBusy(true);setError("");
    try {
      await api.post("/api/project-tracking/reward-tracker/pokeidle/confirm-decrease", {
        username:account.username,eventId:event.id,action,
        ...(action==="sold"?{grossGems:Number(gross),feeGems:Number(fee),walletId:walletId==="manual"?null:walletId||null}:{})
      });
      toast.success(action==="used"?"Item use confirmed":"Sale confirmed");
      onDone();
    } catch(e){setError(e.message||"Could not save confirmation");}
    finally{setBusy(false);}
  }
  const btn="rounded-md border border-[#414650] px-3 py-1.5 text-sm font-medium hover:bg-white/10 disabled:opacity-50";
  return <article className="rounded-lg border border-amber-500/25 bg-amber-500/[.04] p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div><div className="font-semibold"><ItemLabel name={event.name}/> <span className="text-amber-300">−{number(event.quantity)}</span></div>
      <div className="text-xs text-[#9ca3af]">{account.username} · {time(event.at)}</div></div>
      <span className="tabular-nums text-sm">{number(event.before)} → {number(event.after)}</span>
      {!selling&&<div className="flex gap-2"><button className={btn+" text-emerald-300"} onClick={()=>setSelling(true)}>Sold</button><button className={btn} disabled={busy} onClick={()=>confirm("used")}>Used</button><button className={btn} disabled={busy} onClick={onLater}>Later</button></div>}
    </div>
    {selling&&<form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={e=>{e.preventDefault();confirm("sold");}}>
      <label className="text-xs text-[#c2c7d0]">Total gross Gems<input required type="number" min="0.000001" step="any" value={gross} onChange={e=>{setGross(e.target.value);setWalletId("");}} className="mt-1 block w-36 rounded border border-[#414650] bg-[#0b0d10] p-2 text-sm text-white" placeholder="Actual sale price"/></label>
      <label className="text-xs text-[#c2c7d0]">Fee (Gems)<input required type="number" min="0" step="any" value={fee} onChange={e=>{setFee(e.target.value);setWalletId("");}} className="mt-1 block w-28 rounded border border-[#414650] bg-[#0b0d10] p-2 text-sm text-white"/></label>
      {valid&&<span className="py-2 text-xs text-emerald-300">Net: {number(Number(gross)-Number(fee))} Gems</span>}
      {matching.length>0&&<label className="text-xs text-[#c2c7d0]">Match wallet sale<select required value={walletId} onChange={e=>setWalletId(e.target.value)} className="mt-1 block rounded border border-[#414650] bg-[#0b0d10] p-2 text-sm text-white"><option value="">Choose matching credit</option>{matching.map(([id,row])=><option key={id} value={id}>{row.date} · {number(row.gems)} Gems · {id.slice(0,8)}</option>)}<option value="manual">Separate sale (not this credit)</option></select></label>}
      <button className={btn+" text-emerald-300"} type="submit" disabled={busy||!valid||(matching.length>0&&!walletId)}>Confirm sale</button><button className={btn} type="button" disabled={busy} onClick={()=>setSelling(false)}>Cancel</button>
    </form>}
    {error&&<p role="alert" className="mt-2 text-sm text-red-400">{error}</p>}
  </article>;
}

function PendingDecreases({accounts}) {
  const [resolved,setResolved]=useState(()=>new Set());
  const [later,setLater]=useState(()=>new Set());
  const all=accounts.flatMap(account=>Object.values(account.rareItemConfirmations||{}).filter(e=>e.status==="pending").map(event=>({event,account,key:account.username.toLowerCase()+":"+event.id}))).filter(row=>!resolved.has(row.key)).sort((a,b)=>String(a.event.at).localeCompare(String(b.event.at)));
  if(!all.length)return null;
  const visible=all.filter(row=>!later.has(row.key));
  return <section className={panel+" border-amber-500/30 p-3.5"} aria-label="Pending inventory confirmations">
    <div className="flex items-center justify-between gap-2"><h2 className="flex items-center gap-2 text-lg font-semibold text-amber-200"><Bell size={18}/>Inventory confirmations <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-xs">{all.length}</span></h2>{visible.length<all.length&&<button className="text-sm text-amber-300 hover:underline" onClick={()=>setLater(new Set())}>Review later items</button>}</div>
    {visible.length>0&&<div className="mt-2 max-h-[270px] space-y-2 overflow-y-auto">{visible.map(({event,account,key})=><DecreaseReview key={key} event={event} account={account} onDone={()=>setResolved(p=>new Set([...p,key]))} onLater={()=>setLater(p=>new Set([...p,key]))}/>)}</div>}
  </section>;
}

export default function PokeIdlePage() {
  const {snapshot, error, loading, accounts, feed, unread, unreadQuantity, acknowledged, acknowledge} = usePokeIdleSnapshot();
  const {user} = useAuth();
  const known = useRef(null);
  useEffect(()=>{
    if (!snapshot) return;
    const activeFeed=feed.filter(e=>!e.historical);
    const ids=new Set(activeFeed.map(e=>e.key));
    if(known.current!==null){
      const newDrops=activeFeed.filter(e=>!known.current.has(e.key));
      for(const drop of newDrops.slice(0,5)) toast.success(<>New rare item: <ItemLabel name={drop.name}/> ×{drop.quantity}</>,{description:drop.at?time(drop.at):drop.date||""});
      if(newDrops.length>5) toast.success((newDrops.length-5)+" more rare item alerts");
    }
    known.current=ids;
  },[snapshot,feed]);
  const groups=useMemo(()=>groupPokeIdleAccounts(accounts),[accounts]);
  const quotes=useMemo(()=>rareItemValues(snapshot,accounts),[snapshot,accounts]);
  const accountValues=useMemo(()=>accountRareValues(groups.flatMap(group=>group.accounts),quotes),[groups,quotes]);
  const valueByAccount=useMemo(()=>new Map(accountValues.map(value=>[value.username.toLowerCase(),value])),[accountValues]);
  const highlights=usePokeIdleHighlights(feed,acknowledged,user);
  const highlightedKeys=useMemo(()=>new Set(highlights.map(drop=>drop.key)),[highlights]);
  const markRead=()=>acknowledge(unread);
  return <div className="mx-auto max-w-[1720px] space-y-3.5 text-[#e8ebef]">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div><h1 className="text-[28px] font-semibold tracking-tight text-white">PokeIdle</h1></div>
    </header>
    {error && <div role="alert" className="rounded-lg border border-amber-600/40 bg-amber-500/10 p-3 text-sm text-amber-300">{error} — showing last available data.</div>}
    <PendingDecreases key={user?.id} accounts={accounts}/>
    <div className="grid items-stretch gap-3.5 xl:grid-cols-[minmax(0,1fr)_500px]">
      <section className="space-y-3.5 xl:contents xl:space-y-0">
        {loading ? <p className="text-sm text-[#9ca3af] xl:col-start-1 xl:row-start-1">Loading accounts…</p> : !groups.length ? <div className={panel+" p-5 text-sm text-[#9ca3af] xl:col-start-1 xl:row-start-1"}>Pair the PokeIdle extension and sync an account to get started.</div> : groups.map((group,index)=><section key={group.key} style={{"--pc-row":String(index+1)}} className={panel+" min-w-0 p-3.5 sm:p-[18px] xl:col-start-1 xl:[grid-row:var(--pc-row)]"}>
          <header className="mb-3 flex flex-wrap items-center justify-between gap-2"><div className="flex items-center gap-2"><Monitor size={21} className="text-[#80a8f9]"/><h2 className="text-lg font-semibold text-white">{group.name}</h2><span className="rounded-full bg-white/[.06] px-2 py-1 text-[13px] text-[#9ca3af]">{group.accounts.length} accounts</span></div></header>
          {group.key==="unassigned" && <p className="mb-3 text-xs text-amber-300">Set a PC group name in the extension and sync to assign these accounts.</p>}
          <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">{group.accounts.map(account=><AccountCard key={account.username.toLowerCase()} account={account} highlights={highlights} value={valueByAccount.get(account.username.toLowerCase())}/>)}</div>
        </section>)}
      </section>
      <aside className="min-w-0 flex flex-col gap-3.5 xl:contents">
        <section className={panel+" flex min-h-[92px] min-w-0 flex-col overflow-hidden p-4 xl:col-start-2 xl:row-start-1"} aria-label="Drop notifications">
        <div className="flex items-center justify-between gap-2"><h2 className="flex items-center gap-2 text-lg font-semibold text-white"><Bell size={19}/>Drop notifications{unread.length>0&&<span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-xs text-emerald-300">{unreadQuantity}</span>}</h2>{unread.length>0&&<button onClick={markRead} className="text-xs text-[#a5bdff] hover:underline">Dismiss all</button>}</div>
        <div className="mt-2 min-h-0 max-h-[168px] space-y-1 overflow-y-auto" role="log" aria-label="Drop notifications">
          {!feed.length?<p className="py-4 text-sm text-[#9ca3af]">No new drops recorded.</p>:feed.map(event=><div key={event.key} className={"rounded-md border px-2.5 py-2 "+(highlightedKeys.has(event.key)?"border-[#d9af43] bg-[#d9af43]/[0.15] text-[#fbd978]":"border-[#292c32] bg-white/[0.025]")}>
            <div className="flex items-start justify-between gap-2"><div className="text-[14px] font-medium"><ItemLabel name={event.name}/> ×{event.quantity}</div>{!event.historical&&!acknowledged.has(event.key)&&<button type="button" onClick={()=>acknowledge([event])} className="shrink-0 text-xs text-[#a5bdff] hover:underline" aria-label={"Dismiss "+event.name+" notification for "+event.username}>Dismiss</button>}</div>
            <div className="mt-0.5 flex flex-wrap gap-x-1.5 text-xs leading-[18px] text-[#a5abb6]"><span>{event.at?time(event.at):event.date}</span></div>
          </div>)}
        </div>
        </section>
        <AccountValues values={accountValues} loading={loading}/>
        <RareItemValues quotes={quotes} scan={snapshot?.publicMarketScan}/>
      </aside>
    </div>
  </div>;
}




