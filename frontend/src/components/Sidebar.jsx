import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, authApi } from "@/lib/apiClient";
import { NavLink } from "react-router-dom";
import { useAuth } from "@/lib/AuthContext";
import { pokeIdleEndpoint, visiblePokeIdleAccounts, pokeIdleDropFeed, unreadPokeIdleQuantity, usePokeIdleAcknowledged } from "@/lib/pokeIdleNotifications";
import { Home, CreditCard, LogOut, KeyRound, Zap, Menu, X, LayoutDashboard, FileText, Gamepad2 } from "lucide-react";

const mainLinks = [{ to: "/", label: "Home", Icon: Home }, { to: "/spending", label: "Spending", Icon: CreditCard }];
const financeLinks = [{ to: "/crypto-dashboard", label: "Crypto Dashboard", Icon: LayoutDashboard }, { to: "/financials", label: "Financials", Icon: FileText }, { to: "/mining-power", label: "Mining Power", Icon: Zap }, { to: "/pokeidle", label: "PokeIdle", Icon: Gamepad2 }];

export default function Sidebar() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [changingPassword, setChangingPassword] = useState(false);
  const changePassword = async (event) => {
    event.preventDefault();
    if (newPassword.length < 12 || newPassword !== confirmPassword) {
      toast.error("Use at least 12 characters and match the confirmation.");
      return;
    }
    setChangingPassword(true);
    try {
      await authApi.changePassword(currentPassword, newPassword);
      setPasswordOpen(false);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      toast.success("Password changed. Other sessions must sign in again.");
    } catch (error) {
      toast.error(error.message || "Unable to change password.");
    } finally {
      setChangingPassword(false);
    }
  };
  const { user, logout } = useAuth();
  const userId = user?.id;
  const [acknowledged] = usePokeIdleAcknowledged(userId);
  const [dropState, setDropState] = useState({userId:null, feed:[]});
  useEffect(() => {
    if (!userId) return;
    let cancelled = false, busy = false;
    const refresh = async () => {
      if (busy) return;
      busy = true;
      try {
        const data = await api.get(pokeIdleEndpoint + "?_=" + Date.now());
        if (!cancelled) setDropState({userId, feed:pokeIdleDropFeed(visiblePokeIdleAccounts(data))});
      } catch {} finally { busy = false; }
    };
    refresh();
    const timer = setInterval(refresh, 5000);
    const visibility = () => { if (document.visibilityState === "visible") refresh(); };
    window.addEventListener("focus", refresh);
    window.addEventListener("online", refresh);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      cancelled = true;
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [userId]);
  const unreadQuantity = dropState.userId === userId ? unreadPokeIdleQuantity(dropState.feed, acknowledged) : 0;
  const linkStyle = ({ isActive }) => "flex h-9 items-center gap-3 rounded-md px-3 text-[13px] transition-colors " + (isActive ? "bg-[#1c1d20] font-medium text-white" : "text-[#999da6] hover:bg-white/[0.05] hover:text-white");
  const renderNavLink = ({to,label,Icon}) => <NavLink key={to} end={to === "/"} to={to} onClick={() => setMobileOpen(false)} className={linkStyle} data-testid={"nav-" + (label === "Home" ? "net-worth" : label.toLowerCase().replace(/\s+/g,"-"))}><Icon className="h-4 w-4 shrink-0" strokeWidth={1.65}/>{label}{to === "/pokeidle" && unreadQuantity > 0 && <span data-testid="pokeidle-unread-badge" aria-label={unreadQuantity + " unread rare items"} className="ml-auto rounded-full bg-[#d9af43]/20 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-[#fbd978]">+{unreadQuantity}</span>}</NavLink>;
  return <>
    <button
      type="button"
      aria-label={mobileOpen ? "Close navigation" : "Open navigation"}
      aria-expanded={mobileOpen}
      onClick={() => setMobileOpen(open => !open)}
      className="fixed left-3 top-3 z-[60] flex h-10 w-10 items-center justify-center rounded-lg border border-[#2a2d33] bg-[#101114]/95 text-white shadow-lg backdrop-blur lg:hidden"
    >
      {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
    </button>
    {mobileOpen && <button type="button" aria-label="Close navigation overlay" onClick={() => setMobileOpen(false)} className="fixed inset-0 z-40 bg-black/55 backdrop-blur-[1px] lg:hidden" />}
    <aside data-testid="sidebar" className={`fixed inset-y-0 left-0 z-50 flex w-[240px] flex-col border-r border-[#23252a] bg-[#090a0b] transition-transform duration-200 ease-out lg:translate-x-0 ${mobileOpen ? "translate-x-0" : "-translate-x-full"}`}>
      <div className="flex h-[88px] shrink-0 items-center gap-3 px-5">
        <div className="flex h-7 w-7 items-center justify-center rounded-full border-[6px] border-white"><span className="h-1.5 w-1.5 rounded-full bg-[#090a0b]"/></div>
        <span className="font-serif text-[25px] tracking-tight text-white">Wealth</span>
        <span className="ml-auto text-[9px] uppercase tracking-widest text-[#626670]">NAm</span>
      </div>
      <nav data-testid="sidebar-nav" className="min-h-0 flex-1 overflow-y-auto px-3 pb-4 [scrollbar-width:thin]">
        <div className="space-y-0.5">{mainLinks.map(renderNavLink)}</div>
        <div className="my-4 border-t border-white/[0.08]"/>
        <div className="space-y-0.5">{financeLinks.map(renderNavLink)}</div>
      </nav>
      <div className="shrink-0 border-t border-[#25272c] px-3 py-3">
        {user && <div className="mb-2 flex items-center gap-2.5 px-3 py-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-full border border-[#666374] text-[11px] text-white">{String(user.username || "U").slice(0,2).toUpperCase()}</div>
          <div className="min-w-0"><p className="text-[10px] text-[#848892]">Signed in</p><p className="truncate text-xs font-medium text-white">{user.username}</p></div>
        </div>}
        <button type="button" onClick={() => { setMobileOpen(false); setPasswordOpen(true); }} className="flex h-9 w-full items-center gap-3 rounded-md px-3 text-xs text-[#a2a6af] hover:bg-white/[0.055] hover:text-white"><KeyRound className="h-4 w-4"/>Change password</button>
        <button type="button" onClick={() => { setMobileOpen(false); logout(); }} className="flex h-9 w-full items-center gap-3 rounded-md px-3 text-xs text-[#a2a6af] hover:bg-white/[0.055] hover:text-white"><LogOut className="h-4 w-4"/>Sign out</button>
      </div>
    </aside>
    {passwordOpen && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setPasswordOpen(false); }}>
      <form onSubmit={changePassword} aria-label="Change password" className="w-full max-w-sm space-y-4 rounded-xl border border-[#333] bg-[#151618] p-6 text-white">
        <h2 className="text-lg font-semibold">Change password</h2>
        <p className="text-xs text-[#aaa]">Your current password is required. Password recovery is disabled until a secure recovery method is available.</p>
        <label className="block text-sm">Current password<input autoComplete="current-password" type="password" required value={currentPassword} onChange={e => setCurrentPassword(e.target.value)} className="mt-1 w-full rounded border border-[#444] bg-[#222] p-2"/></label>
        <label className="block text-sm">New password<input autoComplete="new-password" type="password" required minLength={12} value={newPassword} onChange={e => setNewPassword(e.target.value)} className="mt-1 w-full rounded border border-[#444] bg-[#222] p-2"/></label>
        <label className="block text-sm">Confirm new password<input autoComplete="new-password" type="password" required minLength={12} value={confirmPassword} onChange={e => setConfirmPassword(e.target.value)} className="mt-1 w-full rounded border border-[#444] bg-[#222] p-2"/></label>
        <div className="flex gap-2"><button type="button" className="rounded border border-[#555] px-4 py-2 text-sm" onClick={() => setPasswordOpen(false)}>Cancel</button><button className="rounded bg-emerald-600 px-4 py-2 text-sm disabled:opacity-50" disabled={changingPassword}>{changingPassword ? "Saving..." : "Save password"}</button></div>
      </form>
    </div>}
  </>;
}
