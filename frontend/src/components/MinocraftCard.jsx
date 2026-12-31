import { useState } from "react";
import { ChevronRight, Pickaxe } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/lib/apiClient";
import { ProjectLogoButton } from "@/components/YieldFarmingComponents";
const usd = v => v == null ? "—" : Number(v).toLocaleString("en-US", {style:"currency",currency:"USD",maximumFractionDigits:4});
export default function MinocraftCard({tracker,logo,onLogoChange,todayUsd,onDeactivate}) {
  const [open,setOpen]=useState(false), [token,setToken]=useState(""), [error,setError]=useState(""), [busy,setBusy]=useState(false);
  const synced=tracker?.lastSyncedAt;
  const recent=synced && Date.now()-Date.parse(synced)<600000;
  const best=tracker?.poolRanking?.[0];
  async function pair(){
    setBusy(true);setError("");
    try { const res=await api.post("/api/project-tracking/reward-tracker/minocraft/pair",{}); const t=res?.data?.bridgeToken ?? res?.bridgeToken; if(!t)throw Error("No pairing token returned");setToken(t); }
    catch(e){setError(e.message || "Pairing failed");} finally {setBusy(false);}
  }
  return <>
    <Card className="flex items-center gap-3 p-3 cursor-pointer hover:bg-muted/20" onClick={()=>setOpen(true)}>
      <div onClick={e=>e.stopPropagation()}><ProjectLogoButton platform="Minocraft" logo={logo} onLogoChange={onLogoChange}/></div>
      <div className="flex-1 min-w-0"><div className="flex justify-between gap-2 items-center"><span className="text-sm font-semibold">Minocraft</span><span className={recent?"text-[10px] text-emerald-400":"text-[10px] text-muted-foreground"}>{recent?"• Tracked":synced?"Stale":"Awaiting sync"}</span></div><div className="text-lg font-semibold">{usd(tracker?.currentBalance)}{tracker?.currentBalance!=null && !tracker?.balanceComplete && <span className="ml-2 text-xs text-muted-foreground">partial</span>}</div></div>
      <ChevronRight className="w-4 h-4 text-muted-foreground"/>
    </Card>
    <Dialog open={open} onOpenChange={setOpen}><DialogContent className="max-w-lg max-h-[85vh] overflow-auto"><DialogHeader><DialogTitle className="flex gap-2 items-center"><Pickaxe className="w-5 h-5"/> Minocraft</DialogTitle></DialogHeader>
      <div className="grid grid-cols-2 gap-3 text-sm">
        {[[ "Crypto balance",usd(tracker?.currentBalance)+(tracker?.currentBalance!=null&&!tracker?.balanceComplete?" (partial)":"")],["Mining power",tracker?.powerPh!=null?tracker.powerPh.toFixed(3)+" PH/s":"—"],["Confirmed earnings today",usd(todayUsd??tracker?.earnedDailyUsd?.[new Date().toLocaleDateString("en-CA",{timeZone:"America/Los_Angeles"})])],["Projected daily earnings",usd(tracker?.estimatedDailyUsd)],["MINO (in-game)",tracker?.balances?.MINO?.toLocaleString()??"—"],["Best observed pool",best?best.coin+" · "+usd(best.dailyUsd)+"/day":"—"]].map(([label,value])=><div key={label} className="rounded-lg border p-3"><div className="text-xs text-muted-foreground">{label}</div><div className="font-semibold mt-1">{value}</div></div>)}
      </div>
      <div className="text-sm"><div className="font-medium mb-2">Crypto wallet</div>{Object.entries(tracker?.balances||{}).filter(([c])=>c!=="MINO").map(([coin,amount])=><div className="flex justify-between py-1" key={coin}><span>{coin}</span><span>{amount.toLocaleString("en-US",{maximumFractionDigits:10})}</span></div>)}{!tracker?.balanceComplete&&<p className="text-xs text-muted-foreground">Open the wallet to read all balances. Incomplete wallets are excluded from the portfolio total.</p>}</div>
      {tracker?.poolRanking?.length>0&&<div className="text-sm"><div className="font-medium mb-2">Pool projections (full power)</div>{tracker.poolRanking.map(r=><div key={r.coin} className="flex justify-between py-1"><span>{r.coin}</span><span>{usd(r.dailyUsd)}/day</span></div>)}<p className="text-xs text-muted-foreground">Based on the last observed pool network power, not actual earnings.</p></div>}
      <div className="text-xs text-muted-foreground">Last sync: {synced?new Date(synced).toLocaleString():"Never"}</div>
      <div className="flex gap-2"><Button onClick={pair} disabled={busy} variant="outline">{busy?"Pairing…":"Generate pairing token"}</Button><Button variant="outline" onClick={()=>window.open("https://minocraft.app/dashboard","_blank","noopener,noreferrer")}>Open Minocraft</Button></div>
      {token&&<div className="space-y-2"><p className="text-xs text-muted-foreground">Copy into the Minocraft extension. Generating a new token replaces the old one.</p><input readOnly value={token} className="w-full border bg-background rounded p-2 text-xs"/><Button size="sm" onClick={()=>navigator.clipboard.writeText(token)}>Copy token</Button></div>}{error&&<p className="text-sm text-red-400">{error}</p>}
      <Button variant="ghost" onClick={()=>{setOpen(false);onDeactivate?.();}}>Deactivate project</Button>
    </DialogContent></Dialog>
  </>;
}
