import { useState } from "react";
import { ChevronRight, Pickaxe } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/lib/apiClient";
import { ProjectLogoButton } from "@/components/YieldFarmingComponents";
const usd = v => v == null ? "—" : Number(v).toLocaleString("en-US", {style:"currency",currency:"USD",minimumFractionDigits:2,maximumFractionDigits:2});
export default function MinocraftCard({tracker,readError,logo,onLogoChange,onDeactivate}) {
  const [open,setOpen]=useState(false), [token,setToken]=useState(""), [error,setError]=useState(""), [busy,setBusy]=useState(false);
  const synced=tracker?.balanceSyncedAt;
  const sol=tracker?.balances?.SOL;
  const recent=synced && Date.now()-Date.parse(synced)<600000;
  async function pair(){
    setBusy(true);setError("");
    try { const res=await api.post("/api/project-tracking/reward-tracker/minocraft/pair",{}); const t=res?.data?.bridgeToken ?? res?.bridgeToken; if(!t)throw Error("No pairing token returned");setToken(t); }
    catch(e){setError(e.message || "Pairing failed");} finally {setBusy(false);}
  }
  return <>
    <Card className="flex w-full min-w-0 items-start gap-2 rounded-2xl border border-border/60 bg-[#13181e] px-3.5 py-2.5 shadow-sm cursor-pointer transition-all duration-200 hover:border-border hover:bg-[#171d24]" onClick={()=>setOpen(true)}>
      <div onClick={e=>e.stopPropagation()}><ProjectLogoButton platform="Minocraft" logo={logo} onLogoChange={onLogoChange}/></div>
      <div className="flex-1 min-w-0"><div className="flex items-center justify-between gap-1"><span className="min-w-0 truncate text-[12px] font-semibold">Minocraft</span><span className={recent?"text-[10px] text-emerald-400":"text-[10px] text-muted-foreground"}>{recent?"• Tracked":synced?"Stale":readError?"Read pending":"Awaiting sync"}</span></div><div className="mt-0.5 truncate text-[14px] font-semibold tabular-nums">{tracker?.currentBalance!=null?usd(tracker.currentBalance):sol!=null?sol.toLocaleString("en-US",{maximumFractionDigits:9})+" SOL":"—"}</div></div>
      <ChevronRight className="mt-2 h-3.5 w-3.5 shrink-0 text-muted-foreground"/>
    </Card>
    <Dialog open={open} onOpenChange={setOpen}><DialogContent className="max-w-lg max-h-[85vh] overflow-auto"><DialogHeader><DialogTitle className="flex gap-2 items-center"><Pickaxe className="w-5 h-5"/> Minocraft</DialogTitle></DialogHeader>
      <div className="grid grid-cols-2 gap-3 text-sm">
        {[["SOL balance",sol!=null?sol.toLocaleString("en-US",{maximumFractionDigits:9})+" SOL":"—"],["USD value",usd(tracker?.currentBalance)]].map(([label,value])=><div key={label} className="rounded-lg border p-3"><div className="text-xs text-muted-foreground">{label}</div><div className="font-semibold mt-1">{value}</div></div>)}
      </div>
      {sol==null&&<p className="text-xs text-muted-foreground">{readError || "Open the Minocraft Wallet/Withdraw page and click Sync now."}</p>}
      {sol>0&&tracker?.currentBalance==null&&<p className="text-xs text-muted-foreground">SOL balance captured. Waiting for a USD price.</p>}
      <div className="text-xs text-muted-foreground">Last sync: {synced?new Date(synced).toLocaleString():"Never"}</div>
      <div className="flex gap-2"><Button onClick={pair} disabled={busy} variant="outline">{busy?"Pairing…":"Generate pairing token"}</Button><Button variant="outline" onClick={()=>window.open("https://minocraft.app/dashboard","_blank","noopener,noreferrer")}>Open Minocraft</Button></div>
      {token&&<div className="space-y-2"><p className="text-xs text-muted-foreground">Copy into the Minocraft extension. Generating a new token replaces the old one.</p><input readOnly value={token} className="w-full border bg-background rounded p-2 text-xs"/><Button size="sm" onClick={()=>navigator.clipboard.writeText(token)}>Copy token</Button></div>}{error&&<p className="text-sm text-red-400">{error}</p>}
      <Button variant="ghost" onClick={()=>{setOpen(false);onDeactivate?.();}}>Deactivate project</Button>
    </DialogContent></Dialog>
  </>;
}
