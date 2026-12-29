import { createContext, createElement, useContext, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/apiClient";
export const pokeIdleEndpoint = "/api/project-tracking/reward-tracker/pokeidle";
export const visiblePokeIdleAccounts = snapshot => Object.values(snapshot?.accounts || {}).filter(a => a && a.username);
const ACK_EVENT = "nam:pokeidle:acknowledged";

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


export function unreadPokeIdleDrops(feed, acknowledged) {
  const seen = new Set();
  return feed.filter(event => {
    if (event.historical || acknowledged.has(event.key) || seen.has(event.key)) return false;
    seen.add(event.key);
    return true;
  });
}
export function unreadPokeIdleQuantity(feed, acknowledged) {
  return unreadPokeIdleDrops(feed, acknowledged).reduce((total, event) => {
    const quantity = Number(event.quantity);
    return total + (Number.isSafeInteger(quantity) && quantity > 0 ? quantity : 0);
  }, 0);
}
export function usePokeIdleAcknowledged(userId) {
  const key = "nam:pokeidle:read-drops:" + userId;
  const [state, setState] = useState(() => ({key, ids:readAcknowledged(key)}));
  const ids = state.key === key ? state.ids : readAcknowledged(key);
  useEffect(() => {
    setState({key, ids:readAcknowledged(key)});
    const onAck = event => {
      if (event.detail?.key === key) setState({key, ids:new Set(event.detail.ids)});
    };
    const onStorage = event => {
      if (event.key === key || event.key === null) setState({key, ids:readAcknowledged(key)});
    };
    window.addEventListener(ACK_EVENT, onAck);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(ACK_EVENT, onAck);
      window.removeEventListener("storage", onStorage);
    };
  }, [key]);
  const acknowledge = events => {
    const next = new Set([...readAcknowledged(key), ...ids, ...events.filter(e => !e.historical).map(e => e.key)]);
    const saved = [...next].slice(-16000);
    try { localStorage.setItem(key, JSON.stringify(saved)); } catch {}
    setState({key, ids:new Set(saved)});
    window.dispatchEvent(new CustomEvent(ACK_EVENT, {detail:{key, ids:saved}}));
  };
  return [ids, acknowledge];
}

const SnapshotContext = createContext(null);
const emptySnapshot = {snapshot:null, error:"", loading:true};
export function PokeIdleSnapshotProvider({user, children}) {
  const identity = user ? String(user.id ?? user.username ?? "signed-in") : null;
  const [state, setState] = useState(() => ({identity, ...emptySnapshot}));
  useEffect(() => {
    setState({identity, ...emptySnapshot});
    if (identity === null) return;
    let cancelled = false, busy = false;
    const refresh = async () => {
      if (busy || cancelled) return;
      busy = true;
      try {
        const snapshot = await api.get(pokeIdleEndpoint + "?_=" + Date.now());
        if (!cancelled) setState({identity, snapshot:snapshot || {}, error:"", loading:false});
      } catch (error) {
        if (!cancelled) setState(prior => ({...prior, identity, error:error.message || "Could not refresh PokeIdle", loading:false}));
      } finally { busy = false; }
    };
    refresh();
    const timer = setInterval(refresh, 5000);
    const visibility = () => { if (document.visibilityState === "visible") refresh(); };
    window.addEventListener("focus", refresh);
    window.addEventListener("online", refresh);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      cancelled = true;
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [identity]);
  const current = state.identity === identity ? state : emptySnapshot;
  const [acknowledged, acknowledge] = usePokeIdleAcknowledged(user?.id);
  const accounts = useMemo(() => visiblePokeIdleAccounts(current.snapshot), [current.snapshot]);
  const feed = useMemo(() => pokeIdleDropFeed(accounts), [accounts]);
  const unread = useMemo(() => unreadPokeIdleDrops(feed, acknowledged), [feed, acknowledged]);
  const unreadQuantity = useMemo(() => unreadPokeIdleQuantity(feed, acknowledged), [feed, acknowledged]);
  return createElement(SnapshotContext.Provider, {value:{...current, accounts, feed, unread, unreadQuantity, acknowledged, acknowledge}}, children);
}
export function usePokeIdleSnapshot() {
  const value = useContext(SnapshotContext);
  if (!value) throw new Error("PokeIdleSnapshotProvider is missing");
  return value;
}
