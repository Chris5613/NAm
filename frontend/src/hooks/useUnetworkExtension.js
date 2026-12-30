import { useCallback, useEffect, useState } from "react";
import { settingsApi } from "@/lib/apiClient";
import { refreshSetting } from "@/lib/serverStore";
import {
  getCurrentMonthKey,
  getTodayKey,
  loadUnetworkTracker,
} from "@/lib/yieldFarmingAccounting";

function payloadSyncedAt(payload, fallback = new Date().toISOString()) {
  return payload?.synced_at || payload?.syncedAt || fallback;
}

export function getUnetworkBalance(payload) {
  const rawMicros = Number(
    payload?.balance_micros ?? payload?.balanceMicros
  );
  const explicitUsd = Number(
    payload?.balance_usd ?? payload?.balanceUsd
  );
  const availableBalance = Number.isFinite(explicitUsd)
    ? explicitUsd
    : Number.isFinite(rawMicros)
      ? rawMicros / 1_000_000
      : NaN;

  const pendingRawMicros = Number(
    payload?.pending_balance_micros ??
      payload?.pendingBalanceMicros ??
      payload?.pending_micros ??
      payload?.pendingMicros
  );
  const pendingExplicitUsd = Number(
    payload?.pending_balance_usd ??
      payload?.pendingBalanceUsd ??
      payload?.pending_usd ??
      payload?.pendingUsd
  );
  const pendingBalance = Number.isFinite(pendingExplicitUsd)
    ? Math.max(0, pendingExplicitUsd)
    : Number.isFinite(pendingRawMicros)
      ? Math.max(0, pendingRawMicros / 1_000_000)
      : 0;

  return {
    availableBalance,
    pendingBalance,
    currentBalance: Number.isFinite(availableBalance)
      ? availableBalance + pendingBalance
      : NaN,
  };
}

export function updateUnetworkTracker(
  current,
  payload,
  fallbackIso = new Date().toISOString()
) {
  const {
    availableBalance,
    pendingBalance,
    currentBalance,
  } = getUnetworkBalance(payload);

  if (!Number.isFinite(currentBalance) || currentBalance < 0) {
    return current;
  }

  // Repeated pushes/retries must not overwrite a newer balance or record false withdrawals.
  const incomingTime = Date.parse(payload?.synced_at || payload?.syncedAt || "");
  const previousTime = Date.parse(current?.lastSyncedAt || "");
  if (Number.isFinite(incomingTime) && Number.isFinite(previousTime) && incomingTime <= previousTime) return current;
  if (payload?.pending_known !== true && payload?.pending_balance_usd == null && payload?.pending_balance_micros == null && Number(current?.pendingBalance) > 0) throw new Error("Open UNetwork rewards/history so pending balance can be verified.");
  const rows = Array.isArray(payload?.rows) ? payload.rows : [];
  const nextDaily = { ...(current?.daily || {}) };
  const incomingRowsLifetimeUsd = rows.reduce(
    (sum, row) => sum + (Number(row?.usd) || 0),
    0
  );
  const currentMonth = getCurrentMonthKey();
  const incomingOpeningMonthRowsUsd = rows.reduce(
    (sum, row) =>
      String(row?.date || "").slice(0, 7) === currentMonth
        ? sum + (Number(row?.usd) || 0)
        : sum,
    0
  );

  const needsBaseline = !Boolean(current?.baselineInitialized);
  const openingEarnedUsd = needsBaseline
    ? currentBalance
    : Number(current?.openingEarnedUsd) || 0;
  const allocationsBaselineUsd = needsBaseline
    ? incomingRowsLifetimeUsd
    : Number(current?.allocationsBaselineUsd) || 0;
  const openingMonth = needsBaseline
    ? currentMonth
    : current?.openingMonth || currentMonth;
  const openingMonthRowsBaselineUsd = needsBaseline
    ? incomingOpeningMonthRowsUsd
    : Number(current?.openingMonthRowsBaselineUsd) || 0;

  if (rows.length) {
    rows.forEach(row => {
      const date = String(row?.date || "").slice(0, 10);
      const usd = Number(row?.usd);

      if (!date || !Number.isFinite(usd) || usd < 0) return;

      const previousEntry = nextDaily[date];
      const previousUsd =
        typeof previousEntry === "number"
          ? Number(previousEntry) || 0
          : Number(previousEntry?.usd) || 0;

      // Allocation history may be incomplete on later syncs.
      if (usd < previousUsd) return;

      nextDaily[date] = {
        usd,
        micros: Math.max(
          Number(previousEntry?.micros) || 0,
          Number(row?.micros) || 0
        ),
        count: Math.max(
          Number(previousEntry?.count) || 0,
          Number(row?.count) || 0
        ),
        syncedAt: payloadSyncedAt(payload, fallbackIso),
      };
    });
  } else if (!payload?.history_only) {
    const previousBalance = Number(current?.lastBalance) || 0;
    const initialized = Boolean(current?.initialized);
    const balanceHighWater = initialized
      ? Math.max(
          Number(current?.balanceHighWater) || 0,
          previousBalance
        )
      : currentBalance;
    const positiveDelta = initialized
      ? Math.max(0, currentBalance - balanceHighWater)
      : 0;

    if (positiveDelta > 0) {
      const observedAt = new Date(
        payload?.synced_at || payload?.syncedAt || Date.now()
      );
      const today = Number.isNaN(observedAt.getTime())
        ? getTodayKey()
        : new Intl.DateTimeFormat("en-CA", {
            timeZone: "America/Los_Angeles",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
          }).format(observedAt);

      const previousEntry = nextDaily[today];
      const previousUsd =
        typeof previousEntry === "number"
          ? Number(previousEntry) || 0
          : Number(previousEntry?.usd) || 0;

      nextDaily[today] = {
        usd: Number((previousUsd + positiveDelta).toFixed(8)),
        micros: 0,
        count: 0,
        syncedAt: payloadSyncedAt(payload, fallbackIso),
      };
    }
  }

  const previousBalance = Number(current?.lastBalance) || 0;
  const withdrawal =
    current?.initialized && currentBalance < previousBalance - (payload?.balance_precision === "display" ? 0.02 : 0)
      ? previousBalance - currentBalance
      : 0;

  return {
    ...current,
    initialized: true,
    baselineInitialized: true,
    openingEarnedUsd,
    allocationsBaselineUsd,
    openingMonth,
    openingMonthRowsBaselineUsd,
    currentBalance,
    availableBalance: Number.isFinite(availableBalance)
      ? availableBalance
      : 0,
    pendingBalance,
    lastBalance: currentBalance,
    balanceHighWater: Math.max(
      Number(current?.balanceHighWater) || 0,
      Number(current?.lastBalance) || 0,
      currentBalance
    ),
    withdrawals: (Number(current?.withdrawals) || 0) + withdrawal,
    daily: nextDaily,
    lastSyncedAt: payloadSyncedAt(payload, fallbackIso),
  };
}

const UNETWORK_KEY = "project_income_unetwork_tracker_v1";
let installed = false;
let delivery = Promise.resolve();
let acceptedCapture = null;
export function installUnetworkExtensionListener() {
  if (installed) return;
  installed = true;
  const request = () => window.postMessage({source:"unetwork-app",type:"REQUEST_LATEST"},window.location.origin);
  window.addEventListener("message", event => {
    if (event.source !== window || event.origin !== window.location.origin) return;
    const data = event.data;
    if (data?.source !== "unetwork-ext") return;
    if (data.type === "READY") { request(); return; }
    const payload = data.type === "UNETWORK_STATUS" ? data.payload?.lastPayload :
      ["UNETWORK_PUSH","UNETWORK_SYNC_RESULT"].includes(data.type) ? data.payload : null;
    if (!payload?.synced_at || !Number.isFinite(Date.parse(payload.synced_at))) return;
    delivery = delivery.catch(()=>{}).then(async () => {
      const ack = (accepted, error = null) => window.postMessage({source:"unetwork-app",type:"UNETWORK_UPLOAD_RESULT",accepted,captured_at:payload.synced_at,error},window.location.origin);
      if (acceptedCapture === payload.synced_at) { ack(true); return; }
      try {
        let saved;
        for (let attempt=0; attempt<3; attempt++) {
          const prior = await settingsApi.get(UNETWORK_KEY);
          const current = prior || {};
          const balance = getUnetworkBalance(payload).currentBalance;
          if (!Number.isFinite(balance) || balance < 0) throw new Error("Invalid UNetwork balance");
          const next = updateUnetworkTracker(current,{...payload, history_only:true});
          try {
            saved = next === current ? current : await settingsApi.patch(UNETWORK_KEY,prior,next);
            break;
          } catch (error) { if (error.status !== 409 || attempt === 2) throw error; }
        }
        if (!saved?.lastSyncedAt || Date.parse(saved.lastSyncedAt) < Date.parse(payload.synced_at)) throw new Error("NAm did not save this reading.");
        acceptedCapture = payload.synced_at;
        ack(true);
        window.dispatchEvent(new CustomEvent("unetwork-tracker-saved",{detail:saved}));
        await refreshSetting(UNETWORK_KEY).catch(()=>{});
      } catch(error) {
        const detail = error?.message || "UNetwork save failed";
        ack(false, detail);
        window.dispatchEvent(new CustomEvent("unetwork-tracker-error",{detail}));
      }
    });
  });
  window.addEventListener("focus", request);
  window.addEventListener("online", request);
  window.setInterval(request,30000);
  request();
}

export function useUnetworkExtension() {
  const [unetworkTracker, setUnetworkTracker] = useState(loadUnetworkTracker);
  const [unetworkConnected, setUnetworkConnected] = useState(false);
  const [unetworkSyncing, setUnetworkSyncing] = useState(false);
  const [unetworkMessage, setUnetworkMessage] = useState("");

  const importUnetworkPayload = useCallback(payload => {
    if (!payload) return;

    const { currentBalance } = getUnetworkBalance(payload);
    if (!Number.isFinite(currentBalance) || currentBalance < 0) {
      setUnetworkSyncing(false);
      setUnetworkMessage("Unetwork returned an invalid balance.");
      return;
    }

    const rows = Array.isArray(payload?.rows) ? payload.rows : [];
    // The global bridge writes a fresh, guarded server snapshot. Wait for its acknowledgement.
    setUnetworkConnected(true);
    setUnetworkSyncing(false);
    setUnetworkMessage(
      rows.length
        ? `Captured ${rows.length} Unetwork earning day${rows.length === 1 ? "" : "s"}; checking NAm delivery.`
        : "UNetwork balance captured; checking NAm delivery."
    );
  }, []);

  const requestUnetworkLatest = useCallback(() => {
    window.postMessage(
      { source: "unetwork-app", type: "REQUEST_LATEST" },
      window.location.origin
    );
    window.postMessage(
      { source: "unetwork-app", type: "REQUEST_STATUS" },
      window.location.origin
    );
  }, []);

  const syncUnetworkBalance = useCallback(() => {
    setUnetworkSyncing(true);
    setUnetworkMessage("Syncing Unetwork earnings…");
    window.postMessage(
      { source: "unetwork-app", type: "SYNC_NOW" },
      window.location.origin
    );
  }, []);

  useEffect(() => {
    const onSaved = event => { setUnetworkTracker(event.detail); setUnetworkMessage("UNetwork saved in NAm."); setUnetworkSyncing(false); };
    const onError = event => { setUnetworkMessage(event.detail); setUnetworkSyncing(false); };
    window.addEventListener("unetwork-tracker-saved",onSaved);
    window.addEventListener("unetwork-tracker-error",onError);
    refreshSetting(UNETWORK_KEY).then(()=>setUnetworkTracker(loadUnetworkTracker())).catch(()=>{});
    return () => { window.removeEventListener("unetwork-tracker-saved",onSaved); window.removeEventListener("unetwork-tracker-error",onError); };
  }, []);
  useEffect(() => {
    const handleMessage = event => {
      if (
        event.origin !== window.location.origin ||
        event.source !== window
      ) {
        return;
      }

      const data = event.data;
      if (data?.source !== "unetwork-ext") return;

      if (data.type === "READY") {
        setUnetworkConnected(true);
        requestUnetworkLatest();
        return;
      }

      if (data.type === "UNETWORK_STATUS") {
        setUnetworkConnected(Boolean(
          data.payload?.unetworkOpen || data.payload?.lastPayload
        ));
        if (data.payload?.lastPayload) {
          importUnetworkPayload(data.payload.lastPayload);
        }
        return;
      }

      if (
        data.type === "UNETWORK_PUSH" ||
        data.type === "UNETWORK_SYNC_RESULT"
      ) {
        setUnetworkConnected(true);
        if (data.payload) importUnetworkPayload(data.payload);
        else setUnetworkSyncing(false);
        return;
      }

      if (
        data.type === "UNETWORK_SYNC_ERROR" ||
        data.type === "UNETWORK_ERROR"
      ) {
        setUnetworkConnected(true);
        setUnetworkSyncing(false);
        setUnetworkMessage(
          data.error ||
          "Unetwork sync failed. Open Unetwork and make sure you are signed in."
        );
      }
    };

    window.addEventListener("message", handleMessage);
    const firstRequest = window.setTimeout(requestUnetworkLatest, 500);
    const secondRequest = window.setTimeout(requestUnetworkLatest, 1500);
    const handleFocus = () => requestUnetworkLatest();
    window.addEventListener("focus", handleFocus);
    const retry = window.setInterval(requestUnetworkLatest, 30000);

    return () => {
      window.removeEventListener("message", handleMessage);
      window.removeEventListener("focus", handleFocus);
      window.clearTimeout(firstRequest);
      window.clearTimeout(secondRequest);
      window.clearInterval(retry);
    };
  }, [importUnetworkPayload, requestUnetworkLatest]);

  return {
    unetworkTracker,
    unetworkConnected,
    unetworkSyncing,
    unetworkMessage,
    syncUnetworkBalance,
    requestUnetworkLatest,
  };
}
