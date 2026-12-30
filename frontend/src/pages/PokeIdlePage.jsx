import { useEffect, useMemo, useRef, useState } from "react";
import { Bell, Monitor } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/lib/AuthContext";
import { pokeIdleDropFeed, usePokeIdleSnapshot } from "@/lib/pokeIdleNotifications";
export { pokeIdleDropFeed };

const number = value => Number(value || 0).toLocaleString("en-US");
const time = stamp => stamp && Number.isFinite(Date.parse(stamp)) ? new Date(stamp).toLocaleString() : "Not synced";
const panel = "rounded-xl border border-[#292c32] bg-[#111419]";

export function groupPokeIdleAccounts(accounts) {
  const grouped = new Map();
  for (const account of accounts) {
    const name = String(account.pcName || "").trim();
    const key = name ? "pc:" + name.toLowerCase() : "unassigned";
    if (!grouped.has(key)) grouped.set(key, {key, name:name || "Unassigned PC",accounts:[]});
    grouped.get(key).accounts.push(account);
  }
  return [...grouped.values()].sort((a,b) => a.key === "unassigned" ? 1 : b.key === "unassigned" ? -1 : a.name.localeCompare(b.name));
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

function AccountCard({account, highlights}) {
  const items = account.rareItems || [];
  return <article className={panel + " min-w-0 p-3"}>
    <h3 className="break-words text-sm font-semibold text-white">{account.username}</h3>
    <div className="mt-3 space-y-1.5">
      {!account.rareItemsSeenAt ? <p className="text-xs text-amber-400">Backpack not scanned</p> : !items.length ? <p className="text-xs text-[#9ca3af]">No rare items</p> : items.map(item=>{
        const gold = highlights.some(drop => drop.username.toLowerCase() === account.username.toLowerCase() && drop.itemId === item.itemId);
        return <div key={item.itemId} className={"flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1 rounded-md border px-2 py-1.5 text-xs " + (gold ? "border-[#d9af43] bg-[#d9af43]/[0.15] text-[#fbd978]" : "border-transparent bg-white/[0.035] text-[#e8ebef]")}>
          <span className="min-w-0 break-words">{item.name} <span className={gold?"text-[#fbd978]":"text-[#9ca3af]"}>×{number(item.quantity)}</span></span>
          {gold && <span className="shrink-0 text-[10px] font-semibold uppercase tracking-wide text-[#fbd978]" title="Rare drop highlighted for one hour after first viewing">New</span>}
        </div>;
      })}
    </div>
  </article>;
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
      for(const drop of newDrops.slice(0,5)) toast.success("New rare item: "+drop.name+" ×"+drop.quantity,{description:drop.username+" · "+(drop.at?time(drop.at):drop.date||"")});
      if(newDrops.length>5) toast.success((newDrops.length-5)+" more rare item alerts");
    }
    known.current=ids;
  },[snapshot,feed]);
  const groups=useMemo(()=>groupPokeIdleAccounts(accounts),[accounts]);
  const highlights=usePokeIdleHighlights(feed,acknowledged,user);
  const highlightedKeys=useMemo(()=>new Set(highlights.map(drop=>drop.key)),[highlights]);
  const markRead=()=>acknowledge(unread);
  return <div className="mx-auto max-w-[1600px] space-y-5 text-[#e8ebef]">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div><h1 className="text-2xl font-semibold tracking-tight text-white">PokeIdle</h1><p className="mt-1 text-xs text-[#9ca3af]">Accounts and rare drops · Auto-refreshes every 5 seconds</p></div>
    </header>
    {error && <div role="alert" className="rounded-lg border border-amber-600/40 bg-amber-500/10 p-3 text-sm text-amber-300">{error} — showing last available data.</div>}
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
      <section className="space-y-4">
        {loading ? <p className="text-sm text-[#9ca3af]">Loading accounts…</p> : !groups.length ? <div className={panel+" p-5 text-sm text-[#9ca3af]"}>Pair the PokeIdle extension and sync an account to get started.</div> : groups.map(group=><section key={group.key} className={panel+" p-3 sm:p-4"}>
          <header className="mb-3 flex flex-wrap items-center justify-between gap-2"><div className="flex items-center gap-2"><Monitor size={19} className="text-[#80a8f9]"/><h2 className="text-base font-semibold text-white">{group.name}</h2><span className="rounded-full bg-white/[.06] px-2 py-1 text-xs text-[#9ca3af]">{group.accounts.length} accounts</span></div></header>
          {group.key==="unassigned" && <p className="mb-3 text-xs text-amber-300">Set a PC group name in the extension and sync to assign these accounts.</p>}
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">{group.accounts.map(account=><AccountCard key={account.username.toLowerCase()} account={account} highlights={highlights}/>)}</div>
        </section>)}
      </section>
      <aside className={panel+" self-start p-4"}>
        <div className="flex items-center justify-between gap-2"><h2 className="flex items-center gap-2 font-semibold text-white"><Bell size={17}/>Drop notifications{unread.length>0&&<span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-xs text-emerald-300">{unreadQuantity}</span>}</h2>{unread.length>0&&<button onClick={markRead} className="text-xs text-[#a5bdff] hover:underline">Dismiss all</button>}</div>
        <div className="mt-3 max-h-[680px] space-y-2 overflow-y-auto" role="log" aria-label="Drop notifications">
          {!feed.length?<p className="py-4 text-sm text-[#9ca3af]">No new drops recorded.</p>:feed.map(event=><div key={event.key} className={"rounded-lg border p-3 "+(highlightedKeys.has(event.key)?"border-[#d9af43] bg-[#d9af43]/[0.15] text-[#fbd978]":"border-[#292c32] bg-white/[0.025]")}>
            <div className="flex items-start justify-between gap-2"><div className="text-sm font-medium">{event.name} ×{event.quantity}</div>{!event.historical&&!acknowledged.has(event.key)&&<button type="button" onClick={()=>acknowledge([event])} className="shrink-0 text-xs text-[#a5bdff] hover:underline" aria-label={"Dismiss "+event.name+" notification for "+event.username}>Dismiss</button>}</div>
            <div className="mt-1 text-xs text-[#a5abb6]">{event.username}</div>
            <div className="mt-1 text-xs text-[#a5abb6]">{event.at?time(event.at):event.date}</div>
          </div>)}
        </div>
      </aside>
    </div>
  </div>;
}
