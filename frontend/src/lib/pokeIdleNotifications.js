import { useEffect, useState } from "react";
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
