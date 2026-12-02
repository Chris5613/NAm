import { useEffect, useState } from "react";

const pool = "https://pool.rabidmining.com/api/pool";
const day = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles", year: "numeric", month: "2-digit", day: "2-digit" });

async function read(url, signal) {
  const result = await fetch(url, { signal });
  if (!result.ok) throw new Error("Pool request failed");
  return result.json();
}

// Independent market quote for the exact Neural Engine Byte asset, not a
// ticker-only lookup. Reject stale quotes and never hard-code a USD price.
export function nebMarketQuote(payload, now = Date.now()) {
  const quote = payload?.coins?.["coingecko:neural-engine-byte"];
  const price = quote?.price;
  const age = now - Number(quote?.timestamp) * 1000;
  return typeof price === "number" && Number.isFinite(price) && price > 0 &&
    Number.isFinite(age) && age >= -60000 && age <= 15 * 60000
    ? { price, timestamp: quote.timestamp } : null;
}

export function miningReading(coin, miner, config, today) {
  if (!miner?.known) return null;
  const neb = coin === "neb";
  const rewards = neb ? miner.credits : miner.block_history;
  let earned = null;
  if (Array.isArray(rewards)) {
    earned = 0;
    for (const reward of rewards) {
      if (["orphan", "orphaned", "rejected", "invalid"].includes(reward.status)) continue;
      const timestamp = Number(reward.found_unix);
      if (!Number.isFinite(timestamp) || timestamp <= 0) return null;
      if (day.format(timestamp * 1000) !== today) continue;
      const amount = neb ? reward.amount_planck : reward.amount_sats;
      if (!Number.isFinite(amount) || amount < 0) return null;
      earned += amount / 1e8;
    }
  }
  const price = config?.[coin + "_usd"];
  const dailyUsd = earned === 0 ? 0 : earned != null && price > 0 ? earned * price : null;
  const owed = neb ? miner.balance_planck : miner.owed_sats;
  const paid = neb ? miner.paid_planck : miner.total_paid_sats;
  const hash = value => typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
  const workers = Array.isArray(miner.workers) ? miner.workers.map(worker => ({
    name: String(worker.name ?? worker.worker ?? worker.worker_name ?? "Unknown"),
    hashrate: hash(worker.hashrate_15m ?? worker.hashrate),
  })) : null;
  return { earned, dailyUsd, hashrate: hash(miner.hashrate_15m),
    hashrate1h: hash(miner.hashrate_1h), hashrate24h: hash(miner.hashrate_24h), workers, priceUsd: price > 0 ? Number(price) : null, priceSource: config?.priceSource ?? "Rabid Pool", priceTimestamp: config?.priceTimestamp ?? null, owed: Number.isFinite(owed) ? owed / 1e8 : null,
    paid: Number.isFinite(paid) ? paid / 1e8 : null, priceNote: config?.price_note };
}

export function useRabidMining(nebAddress, prlAddress, today) {
  const [reading, setReading] = useState(null);
  useEffect(() => {
    if (!nebAddress && !prlAddress) return;
    let stopped = false;
    let timer;
    const controller = new AbortController();
    async function refresh() {
      const results = await Promise.all([["neb", nebAddress], ["prl", prlAddress]].map(async ([coin, address]) => {
        if (!address) return null;
        try {
          const base = pool + "/" + coin;
          const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]);
          const [miner, pricing] = await Promise.all([
            read(base + "/miner/" + encodeURIComponent(address), signal),
            coin === "neb"
              ? read("https://coins.llama.fi/prices/current/coingecko:neural-engine-byte?searchWidth=15m", signal)
                .then(value => nebMarketQuote(value)).catch(() => null)
              : read(base + "/summary", signal).catch(() => null),
          ]);
          const config = coin === "neb" ? {
            neb_usd: pricing?.price,
            priceSource: "CoinGecko via DefiLlama",
            priceTimestamp: pricing?.timestamp,
            price_note: pricing ? "NEB valued at recent market quote" : "Live NEB price unavailable",
          } : pricing?.config;
          return miningReading(coin, miner, config, today);
        } catch {
          return null;
        }
      }));
      if (stopped) return;
      setReading({ today, nebAddress, prlAddress, neb: results[0], prl: results[1] });
      timer = setTimeout(refresh, 60000);
    }
    refresh();
    return () => { stopped = true; controller.abort(); clearTimeout(timer); };
  }, [nebAddress, prlAddress, today]);
  if (reading?.today === today && reading.nebAddress === nebAddress && reading.prlAddress === prlAddress) return reading;
  return {};
}
