import { useEffect, useState } from "react";
import { toast } from "sonner";
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
} from "react-router-dom";
import Sidebar from "@/components/Sidebar";
import { RollerCoinExtensionProvider } from "@/hooks/useRollerCoinExtension";
import { PokeIdleSnapshotProvider } from "@/lib/pokeIdleNotifications";
import HomePage from "@/pages/Dashboard";
import InvestmentOverview from "@/pages/InvestmentOverview";
import YieldFarmingPage from "@/pages/YieldFarmingPage";
import ProjectBreakEvenPage from "@/pages/ProjectBreakEvenPage";
import HardwarePaybackPage from "@/pages/HardwarePaybackPage";
import MiningPowerPage from "@/pages/MiningPowerPage";
import PokeIdlePage from "@/pages/PokeIdlePage";
import SideHustleDashboard from "@/pages/SideHustleDashboard";
import FinancialsPage from "@/pages/FinancialsPage";
import { Toaster } from "@/components/ui/sonner";
import { installUnetworkExtensionListener } from "@/hooks/useUnetworkExtension";
import { installKryptexExtensionListener } from "@/lib/kryptexExtensionSync";
import { installHoneygainExtensionListener } from "@/lib/honeygainExtensionSync";
import { installAcurastExtensionListener } from "@/lib/acurastExtensionSync";
import SpendingPage from "@/pages/SpendingPage";
import DoorDashPage from "@/pages/DoorDashPage";
import {
  AuthProvider,
  useAuth,
} from "@/lib/AuthContext";
import LoginScreen from "@/components/LoginScreen";
import {
  hydrate,
  resetStore,
  refreshLiveSettings,
  setStoreErrorHandler,
} from "@/lib/serverStore";
import {
  seedProjectCryptoCache,
  startProjectCryptoAutoSync,
} from "@/lib/projectCryptoPortfolio";
import { Loader2 } from "lucide-react";
import { prefetchCryptoDashboardSnapshot } from "@/hooks/useCryptoDashboardSnapshot";
import { prefetchBackendEarningsDashboard } from "@/hooks/useBackendEarningsDashboard";
import { prefetchBackendBitcoinValuation } from "@/hooks/useBackendBitcoinValuation";
import { getCurrentMonthKey } from "@/lib/yieldFarmingAccounting";

let kryptexExtensionListenerStarted = false;

function App() {
  const {user} = useAuth();
  useEffect(() => {
    if (kryptexExtensionListenerStarted) {
      return;
    }

    kryptexExtensionListenerStarted = true;
    installKryptexExtensionListener();
    installUnetworkExtensionListener();
    installHoneygainExtensionListener();
    installAcurastExtensionListener();
  }, []);

  /*
   * Keep Project Income + Bitcoin current regardless
   * of which page in NAm is open.
   *
   * Lulo, Loopscale and BTC refresh here.
   * The resulting total is also written to the existing
   * crypto cache used by the Net Worth dashboard.
   */
  useEffect(() => {
    const stop =
      startProjectCryptoAutoSync();

    return stop;
  }, []);

  return (
    <RollerCoinExtensionProvider>
    <PokeIdleSnapshotProvider user={user}>
    <div className="min-h-screen">
      <BrowserRouter>
        <Sidebar />

        <main className="min-h-screen min-w-0 pl-0 lg:pl-[240px]">
          <div className="min-h-screen w-full min-w-0 max-w-none px-3 pb-4 pt-16 sm:px-4 sm:pb-5 sm:pt-16 lg:py-5 xl:px-5 xl:py-5">
            <Routes>
              <Route
                path="/"
                element={<HomePage />}
              />

              <Route
                path="/investments"
                element={
                  <InvestmentOverview />
                }
              />

              {/*
               * CryptoPage is retired.
               *
               * Old bookmarks still work, but now land
               * on Net Worth where the Crypto tab lives.
               */}
              <Route
                path="/crypto"
                element={
                  <Navigate
                    to="/"
                    replace
                  />
                }
              />

              <Route
                path="/yield-farming"
                element={
                  <YieldFarmingPage />
                }
              />

              <Route path="/crypto-dashboard" element={<SideHustleDashboard />} />
              <Route path="/side-hustle-dashboard" element={<Navigate to="/crypto-dashboard" replace />} />
              <Route path="/financials" element={<FinancialsPage />} />
              <Route path="/income-history" element={<Navigate to="/crypto-dashboard" replace />} />
              <Route path="/project-break-even" element={<ProjectBreakEvenPage />} />
              <Route path="/hardware-payback" element={<HardwarePaybackPage />} />
              <Route path="/mining-power" element={<MiningPowerPage />} />
              <Route path="/pokeidle" element={<PokeIdlePage />} />

              <Route
  path="/doordash"
  element={<DoorDashPage />}
/>

              <Route
                path="/spending"
                element={<SpendingPage />}
              />

              {/* Retired Cloud betting page; preserve old bookmarks without a dead route. */}
              <Route path="/cloud" element={<Navigate to="/" replace />} />
            </Routes>
          </div>
        </main>
      </BrowserRouter>
    </div>
    </PokeIdleSnapshotProvider>
    </RollerCoinExtensionProvider>
  );
}

function AuthGate() {
  const {
    user,
    loading,
  } = useAuth();

  const [
    storeReady,
    setStoreReady,
  ] = useState(false);

  const [
    storeError,
    setStoreError,
  ] = useState("");

  /*
   * Pages read the server-backed store synchronously,
   * so hydrate first.
   *
   * Immediately after hydration we rebuild the crypto
   * cache from:
   *
   * Project Income + Bitcoin
   *
   * That means Home sees the new Crypto total on
   * its very first render instead of waiting for the
   * retired Crypto page to populate it.
   */
  useEffect(() => {
    if (!user) {
      resetStore();
      setStoreReady(false);
      return;
    }

    let cancelled = false;

    setStoreErrorHandler((message) => {
      toast.error(message);
    });

    // A tiny read-only Crypto snapshot is fetched concurrently, so Home's
    // Crypto panel is warm as soon as the full authenticated store is ready.
    prefetchCryptoDashboardSnapshot(user.id, () => !cancelled)
      .catch(() => {});
    // Warm the actual Crypto Dashboard income cards in parallel with login.
    prefetchBackendEarningsDashboard(user.id, getCurrentMonthKey(), () => !cancelled)
      .catch(() => {});
    prefetchBackendBitcoinValuation(user.id, () => !cancelled)
      .catch(() => {});

    hydrate(user.id)
      .then(() => {
        try {
          seedProjectCryptoCache();
        } catch (error) {
          console.warn(
            "Could not seed Project Income crypto cache:",
            error
          );
        }

        if (!cancelled) {
          setStoreReady(true);
        }
      })
      .catch((error) => {
        if (!cancelled) {
          setStoreError(
            error.message ||
              "Could not load your data."
          );
        }
      });

    return () => {
      cancelled = true;
    };
  }, [user]);

  // Shared provider updates may arrive directly from browser extensions or
  // other devices. Keep the signed-in cache fresh without keeping background
  // polling alive after sign-out.
  useEffect(() => {
    if (!user || !storeReady) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        refreshLiveSettings().catch(() => {});
      }
    }, 60000);
    return () => window.clearInterval(timer);
  }, [user, storeReady]);

  if (
    loading ||
    (
      user &&
      !storeReady &&
      !storeError
    )
  ) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (storeError) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6 text-center">
        <div>
          <p className="font-semibold">
            Could not load your data
          </p>

          <p className="mt-2 text-sm text-muted-foreground">
            {storeError}
          </p>
        </div>
      </div>
    );
  }

  return user
    ? <App />
    : <LoginScreen />;
}

export default function Root() {
  return (
    <AuthProvider>
      <AuthGate />
      <Toaster />
    </AuthProvider>
  );
}
