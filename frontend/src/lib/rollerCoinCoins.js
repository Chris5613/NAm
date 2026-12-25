export const ROLLERCOIN_COINS = ["TRX","BNB","BTC","ETH","LTC","DOGE","XRP","SOL","ALGO","USDT","POL","MATIC","TON","TRUMP","RLT","RST","HMT"];
export const ROLLERCOIN_SELECTION_KEY = "rollercoin_tracked_coins_v1";
export function readRollerCoinSelection(raw) {
  try {
    const value = typeof raw === "string" ? JSON.parse(raw) : raw;
    return Array.isArray(value) ? ROLLERCOIN_COINS.filter(coin => value.includes(coin)) : null;
  } catch {
    return null;
  }
}
export const selectedRollerCoin = tracker => ROLLERCOIN_COINS.includes(tracker?.selectedCoin) ? tracker.selectedCoin : "TRX";
export function trackedRollerCoins(tracker) {
  return Array.isArray(tracker?.trackedCoins)
    ? ROLLERCOIN_COINS.filter(coin => tracker.trackedCoins.includes(coin))
    : [selectedRollerCoin(tracker)];
}
export function rollerCoinWallet(tracker, coin = selectedRollerCoin(tracker)) {
  if (coin === "TRX") return { balance: tracker?.currentTrxBalance, price: tracker?.lastTrxPrice, syncedAt: tracker?.balanceSyncedAt || tracker?.lastSyncedAt };
  return tracker?.coinWallets?.[coin] || {};
}
export function rollerCoinWalletValue(tracker, coin) {
  const { balance, price } = rollerCoinWallet(tracker, coin);
  return balance != null && Number.isFinite(Number(balance)) && Number(price)>0 ? Number(balance)*Number(price) : null;
}
export function rollerCoinExtraDaily(tracker) {
  const daily = {};
  for (const [coin, wallet] of Object.entries(tracker?.coinWallets || {})) {
    if (coin === "TRX") continue;
    for (const [day,row] of Object.entries(wallet?.daily || {})) {
      daily[day] = (daily[day] || 0) + (Number(row?.usd) || 0);
    }
  }
  return daily;
}
export function rollerCoinCombinedTracker(tracker) {
  const walletDaily = {...tracker?.walletDaily};
  for (const [day, usd] of Object.entries(rollerCoinExtraDaily(tracker))) {
    const legacy = walletDaily[day] || tracker?.daily?.[day] || {};
    walletDaily[day] = {...legacy, usd: (Number(legacy.usd) || 0) + usd};
  }
  return {...tracker, walletDaily};
}
export function rollerCoinTotalWalletValue(tracker) {
  return ["TRX", ...Object.keys(tracker?.coinWallets || {}).filter(c => c !== "TRX")]
    .reduce((sum, coin) => sum + (rollerCoinWalletValue(tracker,coin) || 0), 0);
}
export function updateRollerCoinCoinWallet(tracker, payload) {
  const coin = String(payload?.currency || "").toUpperCase();
  if (!ROLLERCOIN_COINS.includes(coin) || coin === "TRX") return tracker;
  const balance = payload.current_balance;
  const price = Number(payload.coin_usd_price);
  const at = payload.balance_synced_at;
  if (balance == null || !Number.isFinite(Number(balance)) || Number(balance)<0 || !Number.isFinite(Date.parse(at))) return tracker;
  const previous = tracker?.coinWallets?.[coin] || {};
  if (Date.parse(at) <= Date.parse(previous.syncedAt || "")) return tracker;
  const quote = price > 0 ? price : Number(previous.price) || 0;
  // Establish an independent starting balance; never classify the existing wallet as earnings.
  const daily = {...previous.daily};
  const day = new Intl.DateTimeFormat("en-CA",{timeZone:"America/Los_Angeles",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(at));
  if (previous.balance != null && quote > 0) {
    const delta = Math.max(0, Number(balance) - Number(previous.balance));
    const row = daily[day] || {};
    daily[day] = {quantity: (Number(row.quantity)||0)+delta, usd: (Number(row.usd)||0)+delta*quote};
  }
  return {...tracker, coinWallets: {...tracker?.coinWallets, [coin]:{balance:Number(balance),price:quote,syncedAt:at,daily}}};
}
