import { useEffect, useMemo, useRef, useState } from "react";
import { Bell, Monitor, RefreshCw, Users } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/apiClient";
import { useAuth } from "@/lib/AuthContext";

const endpoint = "/api/project-tracking/reward-tracker/pokeidle";
const money = value => new Intl.NumberFormat("en-US", {style:"currency",currency:"USD"}).format(value || 0);
const number = value => Number(value || 0).toLocaleString("en-US");
const time = stamp => stamp && Number.isFinite(Date.parse(stamp)) ? new Date(stamp).toLocaleString() : "Not synced";
const panel = "rounded-xl border border-[#292c32] bg-[#111419]";
const visibleAccounts = snapshot => Object.values(snapshot?.accounts || {}).filter(a => a && a.username);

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

export function pokeIdleDropFeed(accounts) {
  return accounts.flatMap(account => {
    const prefix = account.username.toLowerCase() + ":";
    const latest = (account.dropNotifications || []).map(event => ({
      ...event, key:prefix + event.id, username:account.username,
      pcName:event.pcName || account.pcName, historical:false
    }));
    const history = (account.rareDropLots || []).flatMap((lot,index) => lot.detectedAt ? [] : [{
      ...lot, key:prefix + "legacy:" + index, username:account.username,
      pcName:account.pcName, historical:true
    }]);
    return [...latest, ...history];
  }).sort((a,b) => String(b.at || b.date || "").localeCompare(String(a.at || a.date || "")));
}
function readAcknowledged(key) {
  try { return new Set(JSON.parse(localStorage.getItem(key) || "[]")); }
  catch { return new Set(); }
}

// The latest observed inventory increase gets the single gold highlight.
const HIGHLIGHT_MS = 60 * 60 * 1000;
export function newestPokeIdleDrop(feed, now = Date.now()) {
  let latest = null, latestTime = -Infinity;
  for (const event of feed) {
    if (event.historical) continue;
    const at = Date.parse(event.at || "");
    if (Number.isFinite(at) && at <= now && at > latestTime) {
      latest = event;
      latestTime = at;
    }
  }
  return latest && now - latestTime < HIGHLIGHT_MS ? latest : null;
}

function AccountCard({account, highlight}) {
  const items = account.rareItems || [];
  return <article className={panel + " min-w-0 p-3"}>
    <h3 className="break-words text-sm font-semibold text-white">{account.username}</h3>
    <div className="mt-3 space-y-1.5">
      {!account.rareItemsSeenAt ? <p className="text-xs text-amber-400">Backpack not scanned</p> : !items.length ? <p className="text-xs text-[#9ca3af]">No rare items</p> : items.map(item=>{
        const gold = highlight && highlight.username.toLowerCase() === account.username.toLowerCase() && highlight.itemId === item.itemId;
        return <div key={item.itemId} className={"flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1 rounded-md border px-2 py-1.5 text-xs " + (gold ? "border-[#d9af43] bg-[#d9af43]/[0.15] text-[#fbd978]" : "border-transparent bg-white/[0.035] text-[#e8ebef]")}>
          <span className="min-w-0 break-words">{item.name} <span className={gold?"text-[#fbd978]":"text-[#9ca3af]"}>×{number(item.quantity)}</span></span>
          {gold && <span className="shrink-0 text-[10px] font-semibold uppercase tracking-wide text-[#fbd978]" title="Latest rare drop, highlighted for one hour">New</span>}
        </div>;
      })}
    </div>
  </article>;
}

export default function PokeIdlePage() {
  const {user} = useAuth();
  const storageKey = "nam:pokeidle:read-drops:" + user?.id;
  const [snapshot,setSnapshot] = useState(null);
  const [error,setError] = useState("");
  const [loading,setLoading] = useState(true);
  const [now,setNow] = useState(Date.now);
  const [acknowledged,setAcknowledged] = useState(()=>readAcknowledged(storageKey));
  const known = useRef(null);
  const refreshRef = useRef(null);
  useEffect(()=>{
    let cancelled=false, busy=false;
    known.current=null;
    setAcknowledged(readAcknowledged(storageKey));
    const refresh=async()=>{
      if(busy)return;
      busy=true;
      try {
        const data=await api.get(endpoint);
        if(cancelled)return;
        const feed=pokeIdleDropFeed(visibleAccounts(data)).filter(e=>!e.historical);
        const ids=new Set(feed.map(e=>e.key));
        if(known.current!==null){
          const newDrops=feed.filter(e=>!known.current.has(e.key));
          for(const drop of newDrops.slice(0,5)) toast.success("New rare item: "+drop.name+" ×"+drop.quantity,{description:drop.username+(drop.pcName?" · "+drop.pcName:"")});
          if(newDrops.length>5) toast.success((newDrops.length-5)+" more rare item alerts");
        }
        known.current=ids;
        setSnapshot(data || {});setNow(Date.now());setError("");
      }catch(e){if(!cancelled)setError(e.message || "Could not refresh PokeIdle");}
      finally{busy=false;if(!cancelled)setLoading(false);}
    };
    refreshRef.current=refresh;
    refresh();
    const timer=setInterval(refresh,30000);
    const focus=()=>refresh();
    window.addEventListener("focus",focus);
    return ()=>{cancelled=true;clearInterval(timer);window.removeEventListener("focus",focus);refreshRef.current=null;};
  },[storageKey]);
  const accounts=useMemo(()=>visibleAccounts(snapshot),[snapshot]);
  const groups=useMemo(()=>groupPokeIdleAccounts(accounts),[accounts]);
  const feed=useMemo(()=>pokeIdleDropFeed(accounts),[accounts]);
  const highlight=useMemo(()=>newestPokeIdleDrop(feed,now),[feed,now]);
  useEffect(()=>{
    if(!highlight)return;
    const remaining=Date.parse(highlight.at)+HIGHLIGHT_MS-Date.now();
    const timer=setTimeout(()=>setNow(Date.now()),Math.max(0,remaining)+25);
    return ()=>clearTimeout(timer);
  },[highlight]);
  const unread=feed.filter(e=>!e.historical&&!acknowledged.has(e.key));
  const markRead=()=>{
    const next=new Set([...acknowledged,...feed.filter(e=>!e.historical).map(e=>e.key)]);
    setAcknowledged(next);
    try{localStorage.setItem(storageKey,JSON.stringify([...next].slice(-16000)));}catch{}
  };
  const totals=[
    {label:"Accounts",value:accounts.length+" / 8",Icon:Users,sub:groups.filter(g=>g.key!=="unassigned").length+" named PC groups"},
    {label:"New drops",value:number(unread.length),Icon:Bell,sub:"Unread notifications"}
  ];
  return <div className="mx-auto max-w-[1600px] space-y-5 text-[#e8ebef]">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div><h1 className="text-2xl font-semibold tracking-tight text-white">PokeIdle</h1><p className="mt-1 text-xs text-[#9ca3af]">Accounts and rare drops · Auto-refreshes every 30 seconds</p></div>
      <button onClick={()=>refreshRef.current?.()} className="flex items-center gap-2 rounded-lg border border-[#31363d] bg-[#171b21] px-3 py-2 text-sm hover:bg-[#242a31]"><RefreshCw size={15}/>Refresh</button>
    </header>
    {error && <div role="alert" className="rounded-lg border border-amber-600/40 bg-amber-500/10 p-3 text-sm text-amber-300">{error} — showing last available data.</div>}
    <div className="grid grid-cols-2 gap-3">
      {totals.map(({label,value,Icon,sub})=><div key={label} className={panel+" p-4"}><div className="flex items-center justify-between gap-2 text-xs text-[#9ca3af]">{label}<Icon size={17}/></div><div className="mt-2 text-2xl font-semibold tabular-nums text-white">{loading?"—":value}</div><div className="mt-1 text-xs text-[#9ca3af]">{sub}</div></div>)}
    </div>
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
      <section className="space-y-4">
        {loading ? <p className="text-sm text-[#9ca3af]">Loading accounts…</p> : !groups.length ? <div className={panel+" p-5 text-sm text-[#9ca3af]"}>Pair the PokeIdle extension and sync an account to get started.</div> : groups.map(group=><section key={group.key} className={panel+" p-3 sm:p-4"}>
          <header className="mb-3 flex flex-wrap items-center justify-between gap-2"><div className="flex items-center gap-2"><Monitor size={19} className="text-[#80a8f9]"/><h2 className="text-base font-semibold text-white">{group.name}</h2><span className="rounded-full bg-white/[.06] px-2 py-1 text-xs text-[#9ca3af]">{group.accounts.length} accounts</span></div></header>
          {group.key==="unassigned" && <p className="mb-3 text-xs text-amber-300">Set a PC group name in the extension and sync to assign these accounts.</p>}
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">{group.accounts.map(account=><AccountCard key={account.username.toLowerCase()} account={account} highlight={highlight}/>)}</div>
        </section>)}
      </section>
      <aside className={panel+" self-start p-4"}>
        <div className="flex items-center justify-between gap-2"><h2 className="flex items-center gap-2 font-semibold text-white"><Bell size={17}/>Drop notifications{unread.length>0&&<span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-xs text-emerald-300">{unread.length}</span>}</h2>{unread.length>0&&<button onClick={markRead} className="text-xs text-[#a5bdff] hover:underline">Mark read</button>}</div>
        <p className="my-3 text-xs text-[#9ca3af]">Detected rare backpack increases; confirmed drops are labeled separately.</p>
        <div className="max-h-[680px] space-y-2 overflow-y-auto" role="log" aria-label="Drop notifications">
          {!feed.length?<p className="py-4 text-sm text-[#9ca3af]">No new drops recorded.</p>:feed.map(event=><div key={event.key} className={"rounded-lg border p-3 "+(highlight?.key===event.key?"border-[#d9af43] bg-[#d9af43]/[0.15] text-[#fbd978]":"border-[#292c32] bg-white/[0.025]")}>
            <div className="flex items-start justify-between gap-2 text-sm font-medium"><span>{event.name} ×{event.quantity}</span>{!event.historical&&!acknowledged.has(event.key)&&<span className={highlight?.key===event.key?"text-[10px] text-[#fbd978]":"text-[10px] text-[#9ca3af]"}>New</span>}</div>
            <div className="mt-1 text-xs text-[#a5abb6]">{event.username} · {event.pcName||"Unassigned PC"}</div>
            <div className="mt-1 text-xs text-[#a5abb6]">{event.at?time(event.at):event.date} · {event.source==="user-confirmed-drop"?"Confirmed drop":"Estimated drop"}</div>
            {event.unitGems!=null&&<div className="mt-1 text-xs text-emerald-400">Est. {money(event.unitGems*event.quantity*.009)}</div>}
          </div>)}
        </div>
      </aside>
    </div>
  </div>;
}
