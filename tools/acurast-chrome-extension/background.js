const HUB = "https://hub.acurast.com";
const NAM = "https://nam-qyn8.onrender.com";
const ALARM = "acurast-balance-sync";
const PAUSE_MS = 1000;
const HUB_SETTLE_MS = 10_000;
let running = false;

function readHubBalance() {
  if (location.origin !== "https://hub.acurast.com" ||
      !["/dashboard", "/dashboard/"].includes(location.pathname)) return null;
  const text = element => (element?.innerText || "").replace(/\s+/g, " ").trim();
  const visible = element => element.getClientRects().length > 0;
  if ([...document.querySelectorAll("button")]
      .some(button => visible(button) && /^Acurast Canary$/i.test(text(button)))) return null;

  const separators = new Intl.NumberFormat(document.documentElement.lang || "en").formatToParts(12345.67);
  const group = separators.find(part => part.type === "group")?.value;
  const decimal = separators.find(part => part.type === "decimal")?.value || ".";
  function parse(value) {
    let normalized = value.trim();
    if (group) normalized = normalized.replaceAll(group.trim() ? group : " ", "");
    if (decimal !== ".") normalized = normalized.replace(decimal, ".");
    if (!/^\d+(?:\.\d+)?$/.test(normalized)) return null;
    const amount = Number(normalized);
    return Number.isFinite(amount) && amount >= 0 ? amount : null;
  }

  const labels = document.querySelectorAll("h1,h2,h3,h4,[role=heading],span,p,div,dt,label");
  for (const label of labels) {
    if (!/^Acurast\s+Balance$/i.test(label.textContent.trim()) || !visible(label)) continue;
    for (let scope = label.parentElement, depth = 0; scope && depth < 5; scope = scope.parentElement, depth++) {
      const match = text(scope).match(/^Acurast Balance\s+([\d., ]+?)\s*ACU\b/i);
      if (match) return parse(match[1]);
    }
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
    let balanceAcu = null;
    let waitedForHub = false;
    for (let attempt = 0; attempt < 24; attempt++) {
      const tab = await chrome.tabs.get(hubTab);
      balanceAcu = null;
      if (tab.status === "complete") {
        if (!waitedForHub) {
          await new Promise(resolve => setTimeout(resolve, HUB_SETTLE_MS));
          waitedForHub = true;
        }
        balanceAcu = await runInTab(hubTab, readHubBalance);
        // The dashboard can display zero while the wallet balance is loading.
        // Keep polling for the rest of the window before accepting a zero.
        if (Number.isFinite(balanceAcu) && balanceAcu > 0) break;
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
