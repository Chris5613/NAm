import { useState } from "react";
import { nebTrackedQuantity } from "@/hooks/useRabidMining";
import { ChevronRight, Pickaxe } from "lucide-react";
import { ProjectDeactivateButton, ProjectLogoButton } from "@/components/YieldFarmingComponents";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const quantity = value => value == null ? "—" : value.toLocaleString("en-US", { maximumFractionDigits: 8 });
const unitPrice = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", maximumFractionDigits: 8,
});

export default function RabidMiningCard({ reading, dailyUsd, balanceUsd, logo, onLogoChange, onDeactivate }) {
  const [expanded, setExpanded] = useState(false);
  const [confirmWithdrawal, setConfirmWithdrawal] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const [withdrawError, setWithdrawError] = useState("");
  const balance = nebTrackedQuantity(reading);

  async function withdraw() {
    if (withdrawing || !(balance > 0)) return;
    setWithdrawing(true);
    setWithdrawError("");
    try {
      await reading.withdraw();
      setConfirmWithdrawal(false);
    } catch (error) {
      setWithdrawError(error.message);
    } finally {
      setWithdrawing(false);
    }
  }
  const amount = dailyUsd == null ? "—" : "$" + dailyUsd.toFixed(2);
  const tracked = Boolean(reading.neb);
  const status = tracked ? "Tracked" : "Pending";

  return (
    <div className="overflow-hidden rounded-2xl border border-border/60 bg-[#13181e] shadow-sm transition-all duration-200 hover:border-border hover:bg-[#171d24]">
      <div className="flex w-full min-w-0 items-start gap-2 px-3.5 py-2.5">
        <ProjectLogoButton platform="Neb" logo={logo} onLogoChange={onLogoChange}
          fallbackIcon={<Pickaxe aria-hidden="true" className="h-5 w-5 text-amber-300" />} />
        <button type="button" onClick={() => setExpanded(true)} aria-label="Neb project details"
          className="flex min-w-0 flex-1 items-start gap-2 text-left">
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-1">
              <span className="min-w-0 truncate text-[12px] font-semibold">Neb</span>
              <span className={`shrink-0 text-[9px] ${tracked ? "text-emerald-400" : "text-amber-300"}`}>● {status}</span>
            </div>
            <div className="mt-0.5 truncate text-[14px] font-semibold tabular-nums" title="Tracked NEB balance at the live price">{balanceUsd == null ? "—" : "$" + balanceUsd.toFixed(2)}</div>
          </div>
          <ChevronRight className="mt-2 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        </button>
      </div>
      <Dialog open={expanded} onOpenChange={open => {
        setExpanded(open);
        if (!open) {
          setConfirmWithdrawal(false);
          setWithdrawError("");
        }
      }}>
        <DialogContent className="max-w-lg">
          <DialogHeader className="flex-row items-center justify-between space-y-0 pr-7">
            <DialogTitle>Neb</DialogTitle>
            <ProjectDeactivateButton onDeactivate={onDeactivate} onClose={() => setExpanded(false)} />
          </DialogHeader>
          <div className="rounded-xl border border-border/50 px-4 py-3">
            <div className="text-xs text-muted-foreground">Rabid Pool · Estimated earnings today</div>
            <div className="mt-1 text-lg font-semibold tabular-nums">{amount}</div>
          </div>
          <table className="w-full text-right text-sm tabular-nums">
            <thead className="text-xs text-muted-foreground"><tr><th className="text-left">Coin</th><th>Today</th><th>Owed</th><th>Paid</th></tr></thead>
            <tbody>
              <tr><th className="py-2 text-left">NEB</th>
                {["earned", "owed", "paid"].map(key => <td key={key}>{quantity(reading.neb?.[key])}</td>)}
              </tr>
            </tbody>
          </table>
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/50 pt-3">
            <span className="text-sm">Tracked balance <strong className="tabular-nums">{quantity(balance)} NEB</strong></span>
            <button type="button" disabled={withdrawing || !(balance > 0)}
              onClick={() => confirmWithdrawal ? withdraw() : setConfirmWithdrawal(true)}
              className="rounded-md border border-border px-3 py-1.5 text-sm disabled:opacity-50">
              {withdrawing ? "Saving…" : confirmWithdrawal ? "Confirm withdrawal" : "Withdraw"}
            </button>
          </div>
          {confirmWithdrawal && <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>Records a withdrawal in NAm for this project balance only.</span>
            <button type="button" disabled={withdrawing} onClick={() => { setConfirmWithdrawal(false); setWithdrawError(""); }}>Cancel</button>
          </div>}
          {withdrawError && <p role="alert" className="text-xs text-rose-400">{withdrawError}</p>}
          <p className="text-xs text-muted-foreground">{Number.isFinite(reading.nebPriceUsd) && reading.nebPriceUsd > 0
            ? `${unitPrice.format(reading.nebPriceUsd)} / NEB` : "NEB price unavailable"}</p>
        </DialogContent>
      </Dialog>
    </div>
  );
}
