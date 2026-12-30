// Kryptex Desktop Chrome-extension → Net Worth bridge.
//
// Why this exists: the deployed site (HTTPS, hosted remotely) can never
// reach the user's own PC's 127.0.0.1:8107 Kryptex service directly — a
// remote backend can't route to someone's home machine, and even a direct
// browser fetch would be blocked by CORS + mixed-content rules. The
// companion extension's background script has host_permissions for
// 127.0.0.1:8107 (which bypasses page-level CORS/mixed-content entirely),
// polls it locally, and pushes the summary into the page via
// window.postMessage — same approach already used for RollerCoin/Unity Nodes.
//
// Protocol:
//   ext → app: { source: "kryptex-tracker-ext", type: "KRYPTEX_PUSH", payload: <status> }
//   ext → app: { source: "kryptex-tracker-ext", type: "READY" }
//   app → ext: { source: "kryptex-tracker-app", type: "REQUEST_LATEST" }
import { api } from "./apiClient";
import { localStorage as storage } from "./localStorage";

const EXT_SOURCE = "kryptex-tracker-ext";
const APP_SOURCE = "kryptex-tracker-app";
const MSG_PUSH = "KRYPTEX_PUSH";
const MSG_READY = "READY";
const MSG_REQUEST = "REQUEST_LATEST";

function defaultState() {
  return {
    extension_detected: false,
    last_seen_at: null,
    last_payload: null,
    last_applied_synced_at: null,
    last_applied_received_at: null,
    auto_sync_enabled: true,
    last_upload_status: null,
    last_upload_error: null,
  };
}

export function getKryptexExtensionState() {
  return { ...defaultState(), ...(storage.getKryptexExtension() || {}) };
}

export function setKryptexExtensionState(patch) {
  const next = { ...getKryptexExtensionState(), ...(patch || {}) };
  storage.setKryptexExtension(next);
  window.dispatchEvent(new CustomEvent("kryptex-extension-update"));
  return next;
}

export function requestLatestKryptexFromExtension() {
  try {
    window.postMessage({ source: APP_SOURCE, type: MSG_REQUEST }, window.location.origin);
    return true;
  } catch {
    return false;
  }
}

let applyChain = Promise.resolve();
// Each machine and account chart have independent update clocks. Keep the
// last successfully transmitted payload per machine in this page session.
const appliedPayloads = new Map();

function enqueueApply(payload) {
  applyChain = applyChain.catch(() => null).then(() => applyKryptexExtensionPayload(payload));
  return applyChain;
}

export async function applyKryptexExtensionPayload(payload) {
  if (!payload || typeof payload !== "object") {
    return { applied: false, reason: "empty_payload" };
  }

  const syncedAt = payload.synced_at || new Date().toISOString();
  const state = getKryptexExtensionState();

  setKryptexExtensionState({
    extension_detected: true,
    last_seen_at: new Date().toISOString(),
    last_payload: payload,
  });

  if (state.auto_sync_enabled === false) {
    setKryptexExtensionState({last_upload_status: "paused", last_upload_error: null});
    return { applied: false, reason: "auto_sync_off" };
  }

  const machineKey = String(payload.machine?.id || "legacy");
  const earnings = payload.earnings || {};
  // The account chart can sync from a browser without Kryptex Desktop.
  const hasEarnings = Object.keys(earnings.daily_sats || {}).length > 0 ||
    Object.keys(earnings.daily_usd || {}).length > 0 ||
    Object.keys(earnings.worker_chart?.workers || {}).length > 0;
  const config = storage.getKryptexConfig();
  const status = [payload.local_status, payload.status]
    .find(value => value && typeof value === "object");
  const machineStatus = config?.enabled && payload.reachable !== false && status
    ? status
    : null;
  if (!machineStatus && !hasEarnings) {
    setKryptexExtensionState({last_upload_status: "no_observation", last_upload_error: null});
    return { applied: false, reason: config?.enabled ? "no_observation" : "tracking_disabled" };
  }
  const signature = JSON.stringify([
    machineStatus ? syncedAt : null, earnings.captured_at || null,
    earnings.daily_sats || {}, earnings.daily_usd || {},
    earnings.worker_chart || null,
  ]);
  if (appliedPayloads.get(machineKey) === signature) {
    return { applied: false, reason: "already_applied" };
  }

  setKryptexExtensionState({last_upload_status: "sending", last_upload_error: null});
  try {
    const result = await api.post("/api/project-tracking/kryptex/machine", {
      machine: payload.machine || null,
      status: machineStatus,
      earnings: payload.earnings || null,
      synced_at: syncedAt,
    });
    if (result?.status) {
      window.dispatchEvent(new CustomEvent("kryptex-aggregate-update", {
        detail: {
          status: result.status,
          machine_count: result.machine_count || 0,
          machines: result.machines || [],
          tracker: result.tracker || null,
          synced_at: result.received_at || new Date().toISOString(),
        },
      }));
    }
    appliedPayloads.set(machineKey, signature);
    setKryptexExtensionState({
      last_applied_synced_at: syncedAt,
      last_applied_received_at: new Date().toISOString(),
      last_upload_status: "accepted",
      last_upload_error: null,
    });
    return { applied: true, ...result };
  } catch (error) {
    const message = error?.message || "NAM did not accept the Kryptex upload.";
    setKryptexExtensionState({last_upload_status: "failed", last_upload_error: message});
    return { applied: false, reason: "exception", error: message };
  }
}

let listenerInstalled = false;

export function installKryptexExtensionListener() {
  if (listenerInstalled) return;
  listenerInstalled = true;

  window.addEventListener("message", async (event) => {
    if (event.origin !== window.location.origin || event.source !== window) return;
    const data = event?.data;
    if (!data || data.source !== EXT_SOURCE) return;

    if (data.type === MSG_READY) {
      setKryptexExtensionState({ extension_detected: true, last_seen_at: new Date().toISOString() });
      requestLatestKryptexFromExtension();
      return;
    }

    if (data.type === MSG_PUSH) {
      const result = await enqueueApply(data.payload);
      // The extension must distinguish a captured chart from a server-accepted upload.
      window.postMessage({source: APP_SOURCE, type: "KRYPTEX_UPLOAD_RESULT",
        accepted: result.applied === true || result.reason === "already_applied",
        captured_at: data.payload?.earnings?.captured_at || null,
        reason: result.reason || null, error: result.error || null,
      }, window.location.origin);
    }
  });

  // READY can be emitted before the authenticated React app mounts. Pull the
  // saved capture immediately and retry while NAM is visible, including after
  // a temporary backend failure. Successful identical payloads are deduped.
  const request = () => {
    if (document.visibilityState === "visible") requestLatestKryptexFromExtension();
  };
  requestLatestKryptexFromExtension();
  window.addEventListener("focus", request);
  window.addEventListener("online", request);
  document.addEventListener("visibilitychange", request);
  window.setInterval(request, 30000);
}

export function syncKryptexFromExtensionNow({ timeoutMs = 4000 } = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      window.removeEventListener("message", handler);
      clearTimeout(timer);
      resolve(result);
    };

    const handler = async (event) => {
      if (event.origin !== window.location.origin) return;
      const data = event?.data;
      if (!data || data.source !== EXT_SOURCE || data.type !== MSG_PUSH) return;
      const result = await enqueueApply(data.payload);
      finish({ ok: result.applied !== false, ...result });
    };

    window.addEventListener("message", handler);
    const timer = setTimeout(() => finish({ ok: false, reason: "timeout" }), timeoutMs);
    requestLatestKryptexFromExtension();
  });
}
