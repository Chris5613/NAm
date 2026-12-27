import { useEffect, useState } from "react";
import { settingsApi } from "@/lib/apiClient";
import { trackedObservationTime } from "@/lib/sharedTrackerStatus";

const keys = {
  rollercoin: "project_income_rollercoin_tracker_v2",
  unetwork: "project_income_unetwork_tracker_v1",
  salad: "project_income_salad_tracker_v1",
  kryptex: "project_income_kryptex_tracker_v1",
};

// Read only: another device can update tracking without this browser
// rewriting any wallet, daily earnings, or tracker settings.
export function useSharedTrackerStatus(trackers, selectedCoins) {
  const [saved, setSaved] = useState({});
  useEffect(() => {
    let active = true;
    let running = false;
    async function refresh() {
      if (!active || running) return;
      running = true;
      try {
        const results = await Promise.allSettled(Object.entries(keys).map(async ([source, key]) =>
          [source, await settingsApi.get(key)]
        ));
        if (active) setSaved(previous => ({
          ...previous,
          ...Object.fromEntries(results.filter(result => result.status === "fulfilled").map(result => result.value))
        }));
      } finally {
        running = false;
      }
    }
    refresh();
    const timer = window.setInterval(refresh, 60000);
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", refresh);
    };
  }, []);
  return Object.fromEntries(Object.keys(keys).map(source => [
    source,
    trackedObservationTime(source, Object.prototype.hasOwnProperty.call(saved, source)
      ? saved[source] : trackers[source], selectedCoins)
  ]));
}
