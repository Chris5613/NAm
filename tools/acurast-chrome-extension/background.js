const HUB = "https://hub.acurast.com";
const NAM = "https://nam-qyn8.onrender.com";
const ALARM = "acurast-balance-sync";
const PAUSE_MS = 1000;
let running = false;

function readHubBalance() {
  if (location.origin !== "https://hub.acurast.com" ||
      !["/dashboard", "/balances"].includes(location.pathname)) return null;
  const text = element => (element?.innerText || "").trim();
  const visible = element => element.getClientRects().length > 0;
  if ([...document.querySelectorAll("button")]
      .some(button => visible(button) && /^Acurast Canary$/i.test(text(button)))) return null;

  const separators = new Intl.NumberFormat(document.documentElement.lang || "en").formatToParts(12345.67);
  const group = separators.find(part => part.type === "group")?.value;
  const decimal = separators.find(part => part.type === "decimal")?.value || ".";
  function parse(value, allowBare) {
    const hasUnit = /\s+ACU$/i.test(value);
    if (!hasUnit && !allowBare) return null;
    let normalized = value.replace(/\s+ACU$/i, "").trim();
    if (group) normalized = normalized.replaceAll(group, "");
    if (decimal !== ".") normalized = normalized.replace(decimal, ".");
    if (!/^\d+(?:\.\d+)?$/.test(normalized)) return null;
    const amount = Number(normalized);
    return Number.isFinite(amount) && amount >= 0 ? amount : null;
  }

  function amounts(scope, allowBare = false) {
    const values = text(scope).split(/\r?\n/)
      .map(line => parse(line, allowBare)).filter(value => value !== null);
    return [...new Set(values)];
  }

  const headings = [...document.querySelectorAll("h1,h2,h3,h4,[role=heading]")];
  const native = headings.find(element => visible(element) && /^Acurast Balance$/i.test(text(element)));
  if (!native) return null;

  for (let scope = native.parentElement, depth = 0; scope && depth < 5; scope = scope.parentElement, depth++) {
    if (/EVM Chain Balances|Rebellion MIST|Connect your wallet to view/i.test(text(scope))) break;
    const labels = scope.querySelectorAll("span, p, dt, label, div");
    for (const label of labels) {
      if (!visible(label) || !/^(available|free|transferable)( balance)?$/i.test(text(label))) continue;
      const values = amounts(label.parentElement, true);
      if (values.length === 1) return values[0];
    }
    const values = amounts(scope);
    if (values.length === 1) return values[0];
    if (values.length > 1) return null;
  }
  return null;
}

function sendBalance(reading) {
  if (location.origin !== "https://nam-qyn8.onrender.com") return false;
  return new Promise(resolve => {
    const requestId = reading.requestId;
    const send = () => window.postMessage({
      source: "nam-acurast-extension", ...reading,
    }, location.origin);
    const receive = event => {
      if (event.source === window && event.origin === location.origin &&
          event.data?.source === "nam-acurast-app" && event.data.requestId === requestId) {
        finish(event.data.saved === true);
      }
    };
    function finish(saved) {
      clearInterval(ticker);
      clearTimeout(timeout);
      window.removeEventListener("message", receive);
      resolve(saved);
    }
    const ticker = setInterval(send, 1000);
    const timeout = setTimeout(() => finish(false), 6000);
    window.addEventListener("message", receive);
    send();
  });
}

async function runInTab(tabId, func, args = []) {
  try {
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId }, func, args });
    return result;
  } catch {
    return null;
  }
}

async function closeTabs(tabs) {
  await Promise.all(tabs.map(id => chrome.tabs.remove(id).catch(() => {})));
}

async function syncBalance() {
  if (running) return;
  running = true;
  const owned = [];
  async function open(url) {
    const tab = await chrome.tabs.create({ url, active: false });
    owned.push(tab.id);
    await chrome.storage.session.set({ ownedAcurastSyncTabs: owned });
    return tab.id;
  }
  try {
    const { ownedAcurastSyncTabs } = await chrome.storage.session.get("ownedAcurastSyncTabs");
    await closeTabs(ownedAcurastSyncTabs || []);
    const hubTab = await open(HUB + "/dashboard");
    let balanceAcu;
    for (let attempt = 0; attempt < 24; attempt++) {
      const tab = await chrome.tabs.get(hubTab);
      if (tab.status === "complete") {
        balanceAcu = await runInTab(hubTab, readHubBalance);
        if (Number.isFinite(balanceAcu)) break;
        if (attempt >= 5 && tab.url?.startsWith(HUB + "/dashboard")) {
          await chrome.tabs.update(hubTab, { url: HUB + "/balances" });
        }
      }
      await new Promise(resolve => setTimeout(resolve, PAUSE_MS));
    }
    if (!Number.isFinite(balanceAcu)) throw Error("No ACU balance found. Check your wallet connection on Acurast Hub.");
    const reading = { requestId: crypto.randomUUID(), balanceAcu, observedAt: new Date().toISOString() };
    const [existing] = await chrome.tabs.query({ url: NAM + "/*" });
    const namTab = existing?.id ?? await open(NAM + "/");
    for (let attempt = 0; attempt < 5; attempt++) {
      const tab = await chrome.tabs.get(namTab);
      if (tab.status === "complete" && await runInTab(namTab, sendBalance, [reading])) {
        await chrome.storage.local.set({ acurastSyncStatus: "Synced to NAm." });
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 1500));
    }
    throw Error("Sign in to NAm, then sync again.");
  } catch (error) {
    await chrome.storage.local.set({ acurastSyncStatus: error.message || "Sync failed." });
  } finally {
    try {
      await closeTabs(owned);
      await chrome.storage.session.remove("ownedAcurastSyncTabs");
    } finally {
      running = false;
    }
  }
}

async function start() {
  await chrome.alarms.create(ALARM, { periodInMinutes: 5 });
  await syncBalance();
}
chrome.runtime.onInstalled.addListener(() => { void start(); });
chrome.runtime.onStartup.addListener(() => { void start(); });
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === ALARM) void syncBalance();
});
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message?.type !== "ACURAST_SYNC" || sender.url !== chrome.runtime.getURL("popup.html")) return;
  void syncBalance();
  respond({ ok: true });
});
