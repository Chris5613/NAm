import { useState } from "react";
import { ChevronRight } from "lucide-react";
import { ProjectDeactivateButton, ProjectLogoButton } from "@/components/YieldFarmingComponents";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { formatCurrency } from "@/lib/yieldFarmingAccounting";

export default function AcurastCard({ balance, balanceUsd, observedAt, logo, onLogoChange, onDeactivate }) {
  const [expanded, setExpanded] = useState(false);
  // Acurast's extension reports every five minutes. Allow three intervals.
  const observedMs = Date.parse(observedAt || "");
  const age = Date.now() - observedMs;
  const fresh = Number.isFinite(age) && age >= -30_000 && age < 15 * 60 * 1000;
  const syncLabel = fresh ? "Synced" : Number.isFinite(observedMs) ? "Stale" : "Awaiting sync";
  const syncTime = Number.isFinite(observedMs) ? new Date(observedMs).toLocaleString() : null;
  const amount = Number.isFinite(balance)
    ? `${balance.toLocaleString("en-US", { maximumFractionDigits: 12 })} ACU`
    : "—";
  return (
    <div className="overflow-hidden rounded-2xl border border-border/60 bg-[#13181e] shadow-sm transition-all duration-200 hover:border-border hover:bg-[#171d24]">
      <div className="flex w-full min-w-0 items-start gap-2 px-3.5 py-2.5">
        <ProjectLogoButton platform="Acurast" logo={logo} onLogoChange={onLogoChange} />
        <button type="button" onClick={() => setExpanded(true)} aria-label="Acurast project details"
          className="flex min-w-0 flex-1 items-start gap-2 text-left">
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-1">
              <span className="min-w-0 truncate text-[12px] font-semibold">Acurast</span>
              <span className={`shrink-0 text-[9px] ${fresh ? "text-emerald-400" : "text-amber-300"}`} title={syncTime ? `Last sync: ${syncTime}` : "Waiting for first extension reading"}>
                ● {syncLabel}
              </span>
            </div>
            <div className="mt-0.5 truncate text-[14px] font-semibold tabular-nums">
              {Number.isFinite(balanceUsd) ? formatCurrency(balanceUsd) : amount}
            </div>
          </div>
          <ChevronRight className="mt-2 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        </button>
      </div>
      <Dialog open={expanded} onOpenChange={setExpanded}>
        <DialogContent className="max-w-lg" aria-describedby={undefined}>
          <DialogHeader className="flex-row items-center justify-between space-y-0 pr-7">
            <DialogTitle>Acurast</DialogTitle>
            <ProjectDeactivateButton onDeactivate={onDeactivate} onClose={() => setExpanded(false)} />
          </DialogHeader>
          <div className="text-lg font-semibold tabular-nums">{amount}</div>
          <div className="text-xs text-muted-foreground">{syncTime ? `Last sync: ${syncTime}` : "Waiting for first extension reading"}</div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
