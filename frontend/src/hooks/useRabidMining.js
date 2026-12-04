import { useEffect, useState } from "react";
import { api } from "@/lib/apiClient";
import { fetchWithCors } from "@/lib/cors-proxy";

const day = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles", year: "numeric", month: "2-digit", day: "2-digit" });

function miningReading(miner, today) {
  if (!miner?.known) return null;
  let earned = null;
  if (Array.isArray(miner.payouts)) {
    earned = 0;
    for (const payout of miner.payouts) {
      if (!["sent", "confirmed"].includes(payout.status)) continue;
      const timestamp = Number(payout.created_unix);
      if (!Number.isFinite(timestamp) || timestamp <= 0) return null;
      if (day.format(timestamp * 1000) !== today) continue;
      const amount = payout.amount_planck;
      if (!Number.isFinite(amount) || amount < 0) return null;
      earned += amount / 1e8;
    }
  }
  const owed = miner.balance_planck;
  const paid = miner.paid_planck;
  return {
    earned,
    owed: Number.isFinite(owed) ? owed / 1e8 : null,
    paid: Number.isFinite(paid) ? paid / 1e8 : null,
  };
}

export function nebPaidUsd(reading) {
  const paid = reading.neb?.paid;
  if (paid === 0) return 0;
  const price = reading.nebPriceUsd;
  return Number.isFinite(paid) && paid > 0 && Number.isFinite(price) && price > 0
    ? paid * price : null;
}

export function useRabidMining(nebAddress, today) {
  const [reading, setReading] = useState(null);
  useEffect(() => {
    if (!nebAddress) return;
    let stopped = false;
    let refreshing = false;
    let timer;
    const controller = new AbortController();
    async function refresh() {
      if (stopped || refreshing) return;
      refreshing = true;
      clearTimeout(timer);
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]);
      const [miner, quote] = await Promise.all([
        api.get("/api/project-tracking/rabid-neb").then(value => value?.miner).catch(() => null),
        fetchWithCors("/neb-price", { signal }).then(value => value?.quote).catch(() => null),
      ]);
      refreshing = false;
      if (stopped) return;
      setReading({ today, nebAddress, neb: miningReading(miner, today), nebPriceUsd: quote?.price });
      timer = setTimeout(refresh, 60000);
    }
    const refreshWhenVisible = () => { if (!document.hidden) refresh(); };
    refresh();
    document.addEventListener("visibilitychange", refreshWhenVisible);
    return () => {
      stopped = true;
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
    };
  }, [nebAddress, today]);
  if (reading?.today === today && reading.nebAddress === nebAddress) return reading;
  return {};
}
