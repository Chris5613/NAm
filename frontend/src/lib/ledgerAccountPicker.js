// Search and group without changing any posting IDs.
const providerIds = new Set(["honeygain", "acurast", "minocraft", "pokeidle"]);
export const pickerGroups = [
  ["asset", "Assets"], ["platform", "Platform balances"], ["equipment", "Equipment"],
  ["contra", "Contra assets"], ["liability", "Liabilities"], ["equity", "Equity"],
  ["revenue", "Revenue & gains"], ["expense", "Expenses"],
];
export function pickerGroup(account) {
  if (account.id === "equipment" || account.id.startsWith("equipment:")) return "equipment";
  if (account.id === "platform" || account.id.startsWith("platform:") ||
      providerIds.has(account.id.replace(/^balance:asset:project:/, ""))) return "platform";
  return account.type;
}
const aliases = {
  cash: "bank checking savings dollars usd",
  crypto: "bitcoin btc wallet cryptocurrency",
  investments: "investment deposit capital miner minocraft",
  expense: "supplies operating costs parts",
  fees: "transaction marketplace withdrawal commission",
  internetExpense: "wifi hotspot data subscription internet",
  drawings: "withdraw owner personal distribution",
  equity: "owner contribution capital",
  interestRevenue: "interest yield savings lending",
  lossDisposal: "loss equipment sell disposal",
};
export function filteredAccounts(accounts, search = "", group = "all", selected = "") {
  const terms = search.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return pickerGroups.map(([id,label]) => ({
    id, label, accounts: accounts.filter(account => {
      if (account.id === "suppliesExpense" && account.id !== selected) return false;
      if (pickerGroup(account) !== id || (group !== "all" && group !== id)) return false;
      const text = [account.name, label, aliases[account.id] || ""].join(" ").toLowerCase();
      return terms.every(term => text.includes(term));
    }).sort((a,b) => a.name.localeCompare(b.name, undefined, {sensitivity:"base",numeric:true})),
  })).filter(g => g.accounts.length);
}
