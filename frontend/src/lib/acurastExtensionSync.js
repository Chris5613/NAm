import { api } from "@/lib/apiClient";

export function installAcurastExtensionListener() {
  const pending = new Map();

  window.addEventListener("message", async event => {
    const origin = window.location.origin;
    if (event.source !== window || event.origin !== origin) return;
    const { source, requestId, balanceAcu, observedAt } = event.data || {};
    if (source !== "nam-acurast-extension" || typeof requestId !== "string" ||
        !Number.isFinite(balanceAcu) || balanceAcu < 0 || !Number.isFinite(Date.parse(observedAt))) return;
    if (!pending.has(requestId)) {
      pending.set(requestId, api.post("/api/project-tracking/acurast/observe", {
        balanceAcu, observedAt,
      }).then(result => {
        if (result?.accepted) window.dispatchEvent(new Event("nam-acurast-updated"));
        return result?.accepted === true;
      }).catch(() => false));
    }
    const saved = await pending.get(requestId);
    pending.delete(requestId);
    window.postMessage({ source: "nam-acurast-app", requestId, saved }, origin);
  });
}
