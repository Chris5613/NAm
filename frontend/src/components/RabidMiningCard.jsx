import React from "react";

const quantity = value => value == null ? "—" : value.toLocaleString("en-US", { maximumFractionDigits: 8 });

export default function RabidMiningCard({ reading, dailyUsd }) {
  return (
    <div className="rounded-2xl border border-border/60 bg-[#13181e] px-3.5 py-2.5">
      <h3 className="text-[12px] font-semibold">Mining</h3>
      <p className="text-sm font-semibold tabular-nums">
        {dailyUsd == null ? "—" : "$" + dailyUsd.toFixed(2)} <span className="text-xs font-normal text-muted-foreground">earned today · est.</span>
      </p>
      <details className="mt-1 text-xs">
        <summary className="cursor-pointer text-muted-foreground">NEB + PRL · Rabid Pool</summary>
        <table className="mt-2 w-full text-right tabular-nums">
          <thead><tr><th className="text-left">Coin</th><th>Today</th><th>Owed</th><th>Paid</th></tr></thead>
          <tbody>{["neb", "prl"].map(coin => (
            <tr key={coin}><th className="text-left">{coin.toUpperCase()}</th>
              {["earned", "owed", "paid"].map(key => <td key={key}>{quantity(reading[coin]?.[key])}</td>)}
            </tr>
          ))}</tbody>
        </table>
        {reading.neb?.priceNote && <p className="mt-2 text-muted-foreground">{reading.neb.priceNote}</p>}
      </details>
    </div>
  );
}
