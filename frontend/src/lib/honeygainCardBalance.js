// Display-only JumpTask counter since the Dec 27 mode switch.
// The prior counter and the Dec 28 Honeygain wallet transfer are not new balance.
const PRE_SWITCH_COUNTER_USD = 25.44874;
const EXCLUDED_TRANSFER_USD = 20.07;

export function honeygainCardBalance(snapshot) {
  const jump = snapshot?.wallets?.jumptask ??
    (snapshot?.latest?.wallet === "jumptask" ? snapshot.latest : null);
  if (jump?.evidenceLabel === "transferred-to-jumptask" &&
      typeof jump.balanceUsd === "number" && Number.isFinite(jump.balanceUsd)) {
    return Math.max(0, jump.balanceUsd - PRE_SWITCH_COUNTER_USD - EXCLUDED_TRANSFER_USD);
  }
  return snapshot?.balanceUsd ?? null;
}
