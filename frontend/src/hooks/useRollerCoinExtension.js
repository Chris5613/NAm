import { ROLLERCOIN_COINS, trackedRollerCoins, readRollerCoinSelection, ROLLERCOIN_SELECTION_KEY, updateRollerCoinCoinWallet } from "@/lib/rollerCoinCoins";
import { remoteStorage, subscribe, refreshSetting } from "@/lib/serverStore";
import { api } from "@/lib/apiClient";
import { createContext, createElement, useContext, useCallback, useEffect, useRef, useState } from "react";
import {
  getCurrentMonthKey,
  getTodayKey,
  loadRollerCoinTracker,
  saveRollerCoinTracker,
  ROLLERCOIN_TRACKER_KEY,
} from "@/lib/yieldFarmingAccounting";
import {
  latestRollerCoinTimestamp,
  shouldAcceptRollerCoinBalance,
} from "@/lib/rollerCoinFreshness";

export function updateRollerCoinTracker(
  current,
  payload,
  nowIso = new Date().toISOString()
) {
  if (payload?.currency && String(payload.currency).toUpperCase() !== "TRX") {
    return updateRollerCoinCoinWallet(current, payload);
  }
  const rows = Array.isArray(payload?.rows) ? payload.rows : [];
  const incomingBalanceTrx =
    payload?.current_balance_trx === null ||
    payload?.current_balance_trx === undefined
      ? NaN
      : Number(payload.current_balance_trx);
  const hasLiveBalance =
    Number.isFinite(incomingBalanceTrx) && incomingBalanceTrx >= 0;
  const trxPrice = Number(payload?.trx_usd_price) || 0;
  const acceptBalance = shouldAcceptRollerCoinBalance(current, payload);
  const nextDaily = { ...(current?.daily || {}) };

  const priceToUse =
    trxPrice > 0 && (acceptBalance || !Number(current?.lastTrxPrice))
      ? trxPrice
      : Number(current?.lastTrxPrice) || 0;

  rows.forEach(row => {
    const date = String(row?.date || "").slice(0, 10);
    const trx = Number(row?.trx ?? row?.sol ?? 0) || 0;

    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return;

    const previous = nextDaily[date];
    const priorTrx = Number(previous?.trx ?? previous?.sol);

    // Partial range syncs must never erase a larger confirmed total.
    if (
      !Number.isFinite(trx) ||
      trx < 0 ||
      (Number.isFinite(priorTrx) &&
        priorTrx > 0 &&
        trx < priorTrx - 1e-9)
    ) {
      return;
    }
    if (trx === 0 && Number.isFinite(priorTrx) && priorTrx > 0) {
      return;
    }

    const sameTrx =
      previous &&
      Math.abs((Number(previous.trx ?? previous.sol) || 0) - trx) < 1e-12;
    const rowPrice = sameTrx
      ? Number(previous.trxPrice ?? previous.solPrice) || priceToUse
      : priceToUse;

    nextDaily[date] = {
      trx,
      usd:
        sameTrx && Number(previous?.usd) > 0
          ? Number(previous.usd)
          : Number((trx * rowPrice).toFixed(8)),
      trxPrice: rowPrice,
      syncedAt: payload?.synced_at || payload?.syncedAt || nowIso,
    };
  });

  const previousBalance = Number(current?.currentTrxBalance);
  const currentTrxBalance = acceptBalance
    ? incomingBalanceTrx
    : Number.isFinite(previousBalance)
      ? previousBalance
      : 0;

  const snapshotAt = acceptBalance
    ? payload?.balance_synced_at || null
    : null;
  const snapshotTime = Date.parse(snapshotAt || "");
  const priorTime = Date.parse(current?.walletLastObservedAt || "");
  const isFresh =
    hasLiveBalance &&
    Number.isFinite(snapshotTime) &&
    (!Number.isFinite(priorTime) || snapshotTime > priorTime);

  const day = isFresh
    ? new Intl.DateTimeFormat("en-CA", {
        timeZone: "America/Los_Angeles",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).format(new Date(snapshotTime))
    : null;

  const previousObserved = current?.walletLastObservedTrx;
  const hasPrevious =
    previousObserved !== null &&
    previousObserved !== undefined &&
    Number.isFinite(Number(previousObserved));

  const legacyBalance = current?.currentTrxBalance;
  const legacyTime = Date.parse(current?.balanceSyncedAt || "");
  const hasLegacyReference =
    !hasPrevious &&
    legacyBalance !== null &&
    legacyBalance !== undefined &&
    Number.isFinite(Number(legacyBalance)) &&
    Number(legacyBalance) >= 0 &&
    Number.isFinite(legacyTime) &&
    Number.isFinite(snapshotTime) &&
    legacyTime < snapshotTime;

  const referenceBalance = hasPrevious
    ? Number(previousObserved)
    : hasLegacyReference
      ? Number(legacyBalance)
      : null;
  const difference =
    isFresh && referenceBalance !== null
      ? incomingBalanceTrx - referenceBalance
      : 0;

  const walletDaily = { ...(current?.walletDaily || {}) };
  if (isFresh && day) {
    const priorDay = walletDaily[day] || {};
    walletDaily[day] = {
      trx: Number(((Number(priorDay.trx) || 0) + difference).toFixed(8)),
      usd: Number((
        (Number(priorDay.usd) || 0) +
        difference * priceToUse
      ).toFixed(8)),
      lastSyncedAt: snapshotAt,
    };
  }

  return {
    ...current,
    walletDaily,
    walletLastObservedTrx: isFresh
      ? incomingBalanceTrx
      : (current?.walletLastObservedTrx ?? null),
    walletLastObservedAt: isFresh
      ? snapshotAt
      : (current?.walletLastObservedAt || null),
    daily: nextDaily,
    currentTrxBalance,
    balanceSyncedAt: acceptBalance
      ? (
          payload?.balance_synced_at ||
          payload?.synced_at ||
          payload?.syncedAt ||
          nowIso
        )
      : latestRollerCoinTimestamp(
          current?.balanceSyncedAt,
          current?.walletLastObservedAt
        ),
    balanceSource: acceptBalance
      ? (payload?.balance_source || "extension")
      : (current?.balanceSource || null),
    lastSyncedAt:
      (
        payload?.from && payload?.to
          ? latestRollerCoinTimestamp(
              current?.lastSyncedAt,
              payload?.synced_at || payload?.syncedAt || nowIso
            )
          : current?.lastSyncedAt
      ) || null,
    lastRange:
      payload?.from && payload?.to
        ? { from: payload.from, to: payload.to }
        : (current?.lastRange || null),
    lastTrxPrice: priceToUse,
  };
}

function useRollerCoinExtensionController() {
  const [rollerCoinTracker, setRollerCoinTracker] =
    useState(loadRollerCoinTracker);
  // All signed-in pages use this single controller. Read the current
  // server-backed store before applying each message, not page-local state.
  useEffect(() => subscribe(key => {
    if (key === null || key === ROLLERCOIN_TRACKER_KEY) {
      setRollerCoinTracker(loadRollerCoinTracker());
    }
  }), []);
  const persistRollerCoinPayload = useCallback(payload => {
    const current = loadRollerCoinTracker();
    const next = updateRollerCoinTracker(current, payload);
    if (next !== current) {
      saveRollerCoinTracker(next);
      setRollerCoinTracker(next);
    }
  }, []);
  const [rollerCoinConnected, setRollerCoinConnected] = useState(false);
  const [rollerCoinAuthenticated, setRollerCoinAuthenticated] = useState(false);
  const [rollerCoinOpen, setRollerCoinOpen] = useState(false);
  const [rollerCoinSyncing, setRollerCoinSyncing] = useState(false);
  const [rollerCoinMessage, setRollerCoinMessage] = useState("");
  const [rollerCoinFrom, setRollerCoinFrom] = useState(
    () => `${getCurrentMonthKey()}-01`
  );
  const [rollerCoinTo, setRollerCoinTo] = useState(getTodayKey);

  const [rollerCoinTrackedCoins, setRollerCoinTrackedCoins] = useState(() =>
    readRollerCoinSelection(remoteStorage.getItem(ROLLERCOIN_SELECTION_KEY)) ?? trackedRollerCoins(rollerCoinTracker)
  );
  const trackedCoinsRef = useRef(rollerCoinTrackedCoins);
  // The checklist is a separate, account-scoped backend setting. Wallet
  // snapshots and other devices never overwrite it as part of earnings saves.
  useEffect(() => {
    const readSavedSelection = key => {
      if (key !== null && key !== ROLLERCOIN_SELECTION_KEY) return;
      const coins = readRollerCoinSelection(remoteStorage.getItem(ROLLERCOIN_SELECTION_KEY));
      if (coins === null || trackedCoinsRef.current.join(",") === coins.join(",")) return;
      trackedCoinsRef.current = coins;
      setRollerCoinTrackedCoins(coins);
    };
    const unsubscribe = subscribe(readSavedSelection);
    readSavedSelection(ROLLERCOIN_SELECTION_KEY);
    return unsubscribe;
  }, []);
  const extensionSelectionRef = useRef(false);
  const walletReceipts = useRef(new Map());
  const importRollerCoinPayload = useCallback(payload => {
    if (payload?.currency && String(payload.currency).toUpperCase() !== "TRX") {
      const coin = String(payload.currency).toUpperCase();
      const stamp = Date.parse(payload.balance_synced_at || "");
      if (!Number.isFinite(stamp) || stamp <= (walletReceipts.current.get(coin) || 0)) return;
      walletReceipts.current.set(coin, stamp);
      // Save the raw snapshot, not a browser-computed replacement tracker.
      // The backend owns the anchor and rejects duplicate/out-of-order reads.
      api.post("/api/project-tracking/rollercoin/wallet", payload)
        .then(() => refreshSetting(ROLLERCOIN_TRACKER_KEY))
        .then(() => {
          if (trackedCoinsRef.current.includes(coin)) {
            setRollerCoinSyncing(false);
            setRollerCoinMessage(coin + " wallet synced.");
          }
        })
        .catch(error => {
          if (walletReceipts.current.get(coin) === stamp) walletReceipts.current.delete(coin);
          if (trackedCoinsRef.current.includes(coin)) {
            setRollerCoinSyncing(false);
            setRollerCoinMessage(coin + " wallet save failed: " + error.message);
          }
        });
      return;
    }
    const rows = Array.isArray(payload?.rows) ? payload.rows : [];
    const incomingBalanceTrx =
      payload?.current_balance_trx === null ||
      payload?.current_balance_trx === undefined
        ? NaN
        : Number(payload.current_balance_trx);
    const hasLiveBalance =
      Number.isFinite(incomingBalanceTrx) && incomingBalanceTrx >= 0;

    if (!rows.length && !hasLiveBalance) {
      if(!trackedCoinsRef.current.includes("TRX")) return;
      setRollerCoinSyncing(false);
      setRollerCoinMessage(
        "RollerCoin returned no earnings or live TRX balance."
      );
      return;
    }

    const trxPrice = Number(payload?.trx_usd_price) || 0;
    persistRollerCoinPayload(payload);

    if(!trackedCoinsRef.current.includes("TRX")) return;
    setRollerCoinSyncing(false);
    setRollerCoinMessage(
      trxPrice > 0
        ? `Imported ${rows.length} RollerCoin day${rows.length === 1 ? "" : "s"} into Project Income.`
        : `Imported ${rows.length} RollerCoin day${rows.length === 1 ? "" : "s"}, but TRX price could not be loaded.`
    );
  }, [persistRollerCoinPayload]);

  const lastRollerCoinWalletRequestRef = useRef(0);
  const requestRollerCoinLatest = useCallback(() => {
    window.postMessage(
      { source: "rollercoin-app", type: "REQUEST_LATEST" },
      window.location.origin
    );
    window.postMessage(
      { source: "rollercoin-app", type: "REQUEST_STATUS" },
      window.location.origin
    );

    const now = Date.now();
    if (now - lastRollerCoinWalletRequestRef.current >= 60000) {
      lastRollerCoinWalletRequestRef.current = now;
      window.postMessage(
        { source: "rollercoin-app", type: "SYNC_WALLET" },
        window.location.origin
      );
    }
  }, []);

  const refreshRollerCoinWallet = useCallback(() => {
    requestRollerCoinLatest();
    setRollerCoinMessage("Refreshing tracked wallets…");
    window.postMessage({source:"rollercoin-app",type:"SYNC_SELECTED_COIN"},window.location.origin);
  },[requestRollerCoinLatest]);

  const syncRollerCoinRange = useCallback(() => {
    if (!rollerCoinFrom || !rollerCoinTo) {
      setRollerCoinMessage("Choose both dates first.");
      return;
    }
    if (rollerCoinFrom > rollerCoinTo) {
      setRollerCoinMessage("From date must be before To date.");
      return;
    }
    if (!rollerCoinConnected) {
      setRollerCoinMessage(
        "RollerCoin extension is not connected to this page."
      );
      requestRollerCoinLatest();
      return;
    }

    setRollerCoinSyncing(true);
    setRollerCoinMessage("Syncing RollerCoin earnings…");
    window.postMessage(
      {
        source: "rollercoin-app",
        type: "SYNC_RANGE",
        from: rollerCoinFrom,
        to: rollerCoinTo,
      },
      window.location.origin
    );
  }, [
    rollerCoinConnected,
    rollerCoinFrom,
    rollerCoinTo,
    requestRollerCoinLatest,
  ]);

  useEffect(() => {
    const handleMessage = event => {
      if (
        event.origin !== window.location.origin ||
        event.source !== window
      ) {
        return;
      }

      const data = event.data;
      if (data?.source !== "rollercoin-ext") return;

      if (data.type === "READY") {
        setRollerCoinConnected(true);
        requestRollerCoinLatest();
        return;
      }

      if (data.type === "ROLLERCOIN_SELECTION") {
        const list = Array.isArray(data.payload?.coins)
          ? data.payload.coins
          : [String(data.payload?.coin || "").toUpperCase()];
        const coins = ROLLERCOIN_COINS.filter(coin => list.includes(coin));
        if (!Array.isArray(data.payload?.coins) && !coins.length) return;
        extensionSelectionRef.current = true;
        setRollerCoinConnected(true);
        if (trackedCoinsRef.current.join(",") !== coins.join(",")) {
          trackedCoinsRef.current = coins;
          setRollerCoinMessage(coins.length ? "Tracking " + coins.join(", ") + " from extension." : "No coins selected in extension.");
        }
        setRollerCoinTrackedCoins(current => current.join(",") === coins.join(",") ? current : coins);
        // Persist only a confirmed extension selection (including no coins).
        // No extension on mobile means no preference write from mobile.
        remoteStorage.setItem(ROLLERCOIN_SELECTION_KEY, JSON.stringify(coins));
        return;
      }

      if (data.type === "ROLLERCOIN_BATCH_RESULT") {
        const result = data.payload || {};
        setRollerCoinSyncing(false);
        setRollerCoinMessage(result.coins?.length
          ? (result.successful?.length || 0) + " wallet(s) synced." +
            Object.entries(result.errors || {}).map(([coin,error]) => " " + coin + ": " + error).join("")
          : "No coins checked in the extension.");
        return;
      }

      if (data.type === "ROLLERCOIN_STATUS") {
        setRollerCoinConnected(true);
        setRollerCoinAuthenticated(Boolean(data.payload?.authenticated));
        setRollerCoinOpen(Boolean(data.payload?.rollercoinOpen));
        if (data.payload?.lastPayload) {
          importRollerCoinPayload(data.payload.lastPayload);
        }
        return;
      }

      if (
        data.type === "ROLLERCOIN_PUSH" ||
        data.type === "ROLLERCOIN_SYNC_RESULT"
      ) {
        setRollerCoinConnected(true);
        if (data.payload) importRollerCoinPayload(data.payload);
        else setRollerCoinSyncing(false);
        return;
      }

      if (
        data.type === "ROLLERCOIN_SYNC_ERROR" ||
        data.type === "ROLLERCOIN_ERROR"
      ) {
        setRollerCoinConnected(true);
        setRollerCoinSyncing(false);
        if(!data.coin || trackedCoinsRef.current.includes(data.coin)) setRollerCoinMessage(data.error || "RollerCoin sync failed.");
      }
    };

    window.addEventListener("message", handleMessage);
    const firstRequest = window.setTimeout(requestRollerCoinLatest, 400);
    const secondRequest = window.setTimeout(requestRollerCoinLatest, 1400);
    const poll = window.setInterval(requestRollerCoinLatest, 60000);
    const handleFocus = () => requestRollerCoinLatest();
    window.addEventListener("focus", handleFocus);
    const onVisible = () => { if (!document.hidden) requestRollerCoinLatest(); };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      window.removeEventListener("message", handleMessage);
      window.removeEventListener("focus", handleFocus);
      document.removeEventListener("visibilitychange", onVisible);
      window.clearTimeout(firstRequest);
      window.clearTimeout(secondRequest);
      window.clearInterval(poll);
    };
  }, [importRollerCoinPayload, requestRollerCoinLatest]);

  useEffect(() => {
    if (!rollerCoinConnected || !extensionSelectionRef.current || !trackedCoinsRef.current.includes("TRX")) return;

    const key = "rollercoin-nov-1-6-2026-backfill-requested-v1";
    if (window.sessionStorage.getItem(key)) return;

    window.postMessage(
      {
        source: "rollercoin-app",
        type: "SYNC_RANGE",
        from: "2026-11-01",
        to: "2026-11-06",
      },
      window.location.origin
    );
    window.sessionStorage.setItem(key, "1");
  }, [rollerCoinConnected]);

  return {
    rollerCoinTracker,
    rollerCoinTrackedCoins,
    refreshRollerCoinWallet,
    rollerCoinConnected,
    rollerCoinAuthenticated,
    rollerCoinOpen,
    rollerCoinSyncing,
    rollerCoinMessage,
    rollerCoinFrom,
    setRollerCoinFrom,
    rollerCoinTo,
    setRollerCoinTo,
    syncRollerCoinRange,
    requestRollerCoinLatest,
  };
}

const RollerCoinExtensionContext = createContext(null);

export function RollerCoinExtensionProvider({children}) {
  const controller = useRollerCoinExtensionController();
  return createElement(RollerCoinExtensionContext.Provider, {value:controller}, children);
}

export function useRollerCoinExtension() {
  const controller = useContext(RollerCoinExtensionContext);
  if (!controller) throw new Error("RollerCoinExtensionProvider is missing");
  return controller;
}
