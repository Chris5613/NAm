chrome.storage.local.get(["lastHoneygainReading","lastHoneygainError","lastHoneygainSavedAt"], data => {
  const r = data.lastHoneygainReading;
  const valid = r && Number.isFinite(r.jumpTaskBalanceCredits) &&
    ["jumptask-balance","transferred-to-jumptask","honeygain-balance","current-balance"].includes(r.evidenceLabel);
  document.getElementById("result").textContent = valid
    ? `${["honeygain-balance","current-balance"].includes(r.evidenceLabel) ? "Honeygain" : "JumpTask"}: ${r.jumpTaskBalanceCredits.toFixed(4)} credits (~$${(r.jumpTaskBalanceCredits / 1000).toFixed(5)}). ${data.lastHoneygainSavedAt ? "Last saved: " + data.lastHoneygainSavedAt : "Awaiting NAm confirmation."}`
    : (data.lastHoneygainError || "No labeled wallet balance recognized yet.");
});