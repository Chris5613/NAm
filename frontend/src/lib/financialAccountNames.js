import { journalLines } from "./compoundJournal";

// Display-only aliases for Financials. Never change accounting IDs, tracker
// provider names, journal descriptions, or the source assets themselves.
const norm = value => String(value || "").toLowerCase().replace(/[^a-z0-9]/g, "");
export function balanceAccountId(row) {
  const id = String(row?.id || "");
  const key = norm(row?.name);
  if (id === "ledger:investments") return "investments";
  if (id === "ledger:cash" || ["cash","cashbank","checking","businesscash","bank"].includes(key)) return "cash";
  if (id === "ledger:payable" || ["accountspayable","payable"].includes(key)) return "payable";
  if (key === "btc" || key === "bitcoin" || key === "cryptocurrency") return "crypto";
  if (key === "lulo" || key === "luloyieldsavings") return "luloCash";
  if (key === "loopscale" || key === "defiinvestments") return "defi";
  if (key === "brokerage" || key === "stocks") return "brokerage";
  if (["kryptex","rollercoin","salad","unetwork"].includes(key)) return "platform:" + key;
  if (id.startsWith("project:")) {
    const provider=norm(id.slice(8));
    if (["kryptex","rollercoin","salad","unetwork"].includes(provider)) return "platform:"+provider;
  }
  // Equipment is grouped into a single GL account, so renaming an individual
  // GPU must NOT rename every equipment transaction.
  return null;
}
// Lulo's provider identity is stable even when the visible account label
// is renamed. Historical Balance Sheets retain their original rows.
export function showBalanceSheetRow(row, reportMonth, currentMonth, labels = {}) {
  if(reportMonth !== currentMonth) return true;
  const id=norm(row?.id);
  const name=norm(row?.name);
  const display=norm(balanceDisplayName(row,labels));
  const luloById=id === "projectlulo" || id.startsWith("projectlulo") ||
    id === "lulocash" || id === "ledgerlulocash";
  const luloByName=name.includes("lulo") || display.includes("lulo") ||
    balanceAccountId(row)==="luloCash";
  return !(luloById || luloByName);
}

export function balanceAliasKey(row) {
  if (!row?.id) return null;
  const id = String(row.id);
  if (!id.startsWith("device:")) {
    const name = norm(row.name);
    if (["rtx2080pc","rtx2080superpc"].includes(name)) return "asset:confirmed-rtx2080";
    if (name === "rtx5070gpu") return "asset:confirmed-rtx5070";
  }
  const accountId=balanceAccountId(row);
  return accountId ? "account:"+accountId : "row:"+id;
}
export function cleanAccountLabels(labels) {
  if (!labels || typeof labels!=="object" || Array.isArray(labels)) return {};
  return Object.fromEntries(Object.entries(labels)
    .filter(([key,value]) => typeof key==="string" && typeof value==="string" &&
      key.length<=250 && value.trim() && value.trim().length<=80)
    .map(([key,value])=>[key,value.trim()]));
}
export function balanceDisplayName(row,labels={}) {
  const key=balanceAliasKey(row);
  return (key && labels[key]) || row?.name || "";
}
export function chartDisplayName(account,labels={}) {
  return labels["account:"+account.id] || account.name;
}
// Use the chart IDs for established accounts and stable row IDs for the
// other Balance Sheet lines. A display rename must never change a posting ID.
export function ledgerAccountsForBalanceRows(chart, rows, labels = {}, journal = []) {
  const result = new Map(chart.map(account => [
    account.id, { ...account, name: chartDisplayName(account, labels) },
  ]));
  for (const row of rows) {
    if (!row?.id || !row.name) continue;
    const type = row.category === "liabilities" ? "liability" : "asset";
    const existing = balanceAccountId(row) ||
      (row.id === "project:bixberry" ? "platform:bixberry" : null);
    const id = row.category === "equipment" ? "equipment:" + row.id :
      existing || `balance:${type}:${row.id}`;
    const prior = result.get(id);
    const platform = id.startsWith("platform:") || (id.startsWith("balance:asset:project:") && prior);
    const name = labels[balanceAliasKey(row)] || (platform ? prior?.name : null) || balanceDisplayName(row, labels);
    result.set(id, { id, name, type: prior?.type || type });
  }
  // A posted account still needs to appear in the Trial Balance and remain
  // editable after its source row disappears from the selected month.
  for (const entry of journal) {
    for (const { account } of journalLines(entry)) {
      if (result.has(account)) continue;
      const historical = /^balance:(asset|liability):(.+)$/.exec(account);
      if (historical) {
        const [, type, rowId] = historical;
        const name = labels["row:" + rowId] || rowId.replace(/^project:/, "");
        result.set(account, { id: account, name, type });
      }
    }
  }
  return [...result.values()];
}
// Locate a specific equipment item mentioned in an existing ledger entry.
// This is for presentation only: chart accounts remain grouped, and a match
// is made only when exactly one distinct asset is referenced.
export function equipmentEntryDisplayName(entry,rows,labels={}) {
  const description=norm(entry?.description);
  if (!description) return null;
  const items=(rows || []).filter(row=>row.category==="equipment");
  const matches=items.filter(row=>{
    const key=norm(row.name);
    if (key.length<5) return false;
    const variants=["rtx2080superpc","rtx2080pc"].includes(key)
      ? ["rtx2080superpc","rtx2080pc"] : [key];
    return variants.some(value=>description.includes(value));
  });
  const unique=new Map(matches.map(row=>[balanceAliasKey(row),row]));
  if (unique.size!==1) return null;
  const row=[...unique.values()][0];
  return labels[balanceAliasKey(row)] ? balanceDisplayName(row,labels) : null;
}
export function journalDisplayDescription(entry,rows,labels={}) {
  const original=String(entry?.description || "");
  if (!original || !Object.keys(labels).length) return original;
  // Render aliases in existing descriptions, without editing the underlying
  // journal or provider names. Skip a name shared by distinct physical devices
  // because the description alone can't identify which one it refers to.
  const aliases=[],owners=new Map();
  for(const row of rows || []) {
    const variant=String(row.name || "");
    const terms=["rtx2080superpc","rtx2080pc"].includes(norm(variant))
      ? ["RTX 2080 Super PC","RTX 2080 PC"] : [variant];
    for(const term of terms) {
      const key=term.toLowerCase();
      if(!owners.has(key)) owners.set(key,new Set());
      owners.get(key).add(balanceAliasKey(row));
    }
    const name=balanceDisplayName(row,labels);
    if(!name || name===row.name) continue;
    for(const term of terms) aliases.push({term,label:name});
  }
  const distinctAliases=aliases.filter(item=>owners.get(item.term.toLowerCase())?.size===1);
  distinctAliases.sort((a,b)=>b.term.length-a.term.length);
  const originalLower=original.toLowerCase();
  const replacements=[];
  for(const item of distinctAliases) {
    let index=0;
    const lower=item.term.toLowerCase();
    while((index=originalLower.indexOf(lower,index))>=0) {
      const end=index+item.term.length;
      const before=index ? originalLower[index-1] : "";
      const after=end<originalLower.length ? originalLower[end] : "";
      const boundary=(!before || !/[a-z0-9]/.test(before)) &&
        (!after || !/[a-z0-9]/.test(after));
      if(boundary && !replacements.some(span=>index<span.end && end>span.start)) {
        replacements.push({start:index,end,label:item.label});
      }
      index=end;
    }
  }
  if(!replacements.length)return original;
  replacements.sort((a,b)=>a.start-b.start);
  let result="",next=0;
  for(const span of replacements) {
    result+=original.slice(next,span.start)+span.label;
    next=span.end;
  }
  return result+original.slice(next);
}
