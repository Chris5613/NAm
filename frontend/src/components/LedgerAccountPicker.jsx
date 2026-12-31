import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronsUpDown, Search, X } from "lucide-react";
import { filteredAccounts, pickerGroups } from "@/lib/ledgerAccountPicker";

export default function LedgerAccountPicker({label, value, accounts, onChange}) {
  const [open,setOpen] = useState(false);
  const [search,setSearch] = useState("");
  const [group,setGroup] = useState("all");
  const [active,setActive] = useState(0);
  const trigger = useRef(null), searchInput = useRef(null), dialog = useRef(null), list = useRef(null);
  const groups = useMemo(() => filteredAccounts(accounts,search,group,value),[accounts,search,group,value]);
  const options = useMemo(() => groups.flatMap(g=>g.accounts),[groups]);
  const selected = accounts.find(a=>a.id===value);
  const close = () => {setOpen(false); trigger.current?.focus();};
  const choose = id => {onChange(id); close();};
  const show = () => {setSearch("");setGroup("all");setActive(0);setOpen(true);};
  useEffect(()=>{if(open)searchInput.current?.focus();},[open]);
  useEffect(()=>{if(open)list.current?.querySelector('[data-active="true"]')?.scrollIntoView({block:"nearest"});},[active,open]);
  const handleKey = e => {
    if (e.key === "Escape") {e.preventDefault();e.stopPropagation();close();return;}
    if (e.key === "Tab") {
      const items = dialog.current?.querySelectorAll('button:not([disabled]), input:not([disabled])');
      if (!items?.length) return;
      const first=items[0],last=items[items.length-1];
      if(e.shiftKey && document.activeElement===first){e.preventDefault();last.focus();}
      else if(!e.shiftKey && document.activeElement===last){e.preventDefault();first.focus();}
      return;
    }
    if(e.target!==searchInput.current)return;
    if(e.key==="ArrowDown" || e.key==="ArrowUp") {
      e.preventDefault();setActive(i=>Math.max(0,Math.min(options.length-1,i+(e.key==="ArrowDown"?1:-1))));
    }
    if(e.key==="Enter"){e.preventDefault();if(options[active])choose(options[active].id);}
  };
  return <>
    <button ref={trigger} type="button" aria-label={label+(selected ? ": "+selected.name : "")} aria-haspopup="dialog" aria-expanded={open}
      className="flex w-full min-w-0 items-center justify-between gap-2 rounded-lg border border-[#3c5267] bg-[#101923] px-2.5 py-2 text-left text-sm text-white hover:border-sky-400/60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-sky-400"
      onClick={show}>
      <span className={selected?"truncate":"truncate text-[#94a7b8]"}>{selected?.name || "Select account"}</span><ChevronsUpDown size={15} className="shrink-0 text-[#8ba4b5]"/>
    </button>
    {open && createPortal(
      <div className="fixed inset-0 z-[110] flex items-center justify-center bg-black/70 p-3 sm:p-5"
        onMouseDown={e=>{if(e.target===e.currentTarget)close();}} onKeyDown={handleKey}>
        <section ref={dialog} role="dialog" aria-modal="true" aria-label="Choose journal account"
          className="flex max-h-[88dvh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-[#344859] bg-[#0b1119] shadow-2xl">
          <div className="flex items-center justify-between px-4 pb-3 pt-4">
            <h2 className="text-base font-semibold text-white">Choose account</h2>
            <button type="button" className="rounded p-1 text-[#93a9ba] hover:text-white" aria-label="Close account picker" onClick={close}><X size={20}/></button>
          </div>
          <div className="px-4 pb-3">
            <div className="flex items-center gap-2 rounded-xl border border-[#43596c] bg-[#111c28] px-3 focus-within:border-sky-400">
              <Search size={17} className="shrink-0 text-[#7896ae]"/>
              <input ref={searchInput} value={search} onChange={e=>{setSearch(e.target.value);setActive(0);}}
                placeholder="Search accounts..." aria-label="Search accounts" className="w-full bg-transparent py-3 text-sm text-white outline-none placeholder:text-[#8096a9]"/>
              {search && <button type="button" aria-label="Clear search" onClick={()=>{setSearch("");setActive(0);searchInput.current?.focus();}}><X size={15} className="text-[#94a7b8]"/></button>}
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Account categories">
              {[["all","All"],...pickerGroups].map(([id,name])=><button type="button" key={id} aria-pressed={group===id}
                onClick={()=>{setGroup(id);setActive(0);}}
                className={"rounded-full border px-2.5 py-1.5 text-xs "+(group===id?"border-sky-400/60 bg-sky-400/15 text-sky-200":"border-[#2e4050] text-[#a5b8c8] hover:text-white")}>{name}</button>)}
            </div>
          </div>
          <div ref={list} className="min-h-0 overflow-y-auto border-t border-[#233443] px-2 pb-3" aria-label="Matching accounts">
            {!options.length && <p className="px-3 py-8 text-center text-sm text-[#98adbe]">No matching accounts.</p>}
            {groups.map(g=><div key={g.id}>
              <h3 className="sticky top-0 bg-[#0b1119] px-3 pb-1 pt-3 text-[11px] font-medium uppercase tracking-wide text-[#7994aa]">{g.label}</h3>
              {g.accounts.map(a=>{
                const isActive=options[active]?.id===a.id;
                return <button type="button" key={a.id} data-active={isActive} onClick={()=>choose(a.id)}
                  className={"flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2.5 text-left text-sm "+(a.id===value?"bg-sky-400/10 text-sky-200":isActive?"bg-[#1c2d3b] text-white":"text-[#dce8f2] hover:bg-[#1b2c3a]")}>
                  <span>{a.name}</span>{a.id===value && <Check size={16} className="shrink-0 text-sky-300"/>}
                </button>;
              })}
            </div>)}
          </div>
        </section>
      </div>,document.body)}
  </>;
}
