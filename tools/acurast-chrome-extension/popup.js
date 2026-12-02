const status = document.getElementById("status");
chrome.storage.local.get("acurastSyncStatus").then(data => {
  status.textContent = data.acurastSyncStatus || "";
});
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.acurastSyncStatus) {
    status.textContent = changes.acurastSyncStatus.newValue;
  }
});
document.getElementById("sync").addEventListener("click", async () => {
  status.textContent = "Syncing…";
  try {
    await chrome.runtime.sendMessage({ type: "ACURAST_SYNC" });
  } catch {
    status.textContent = "Sync failed.";
  }
});
