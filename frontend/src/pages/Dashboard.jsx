import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis, BarChart, Bar } from "recharts";
import { spendingApi, api } from "@/lib/apiClient";
import {
  useState,
  useEffect,
  useCallback,
  useRef,
} from "react";

import {
  netWorthApi,
  pricesApi,
} from "@/lib/api";

import { subscribe } from "@/lib/serverStore";
import { netWorthPeriodStart, shiftNetWorthPeriod, netWorthPeriodLabel, filterNetWorthPeriod } from "@/lib/netWorthChartPeriods";
import { shouldRefreshHomeNetWorth } from "@/lib/netWorthRefreshKeys";

import {
  localStorage as storage,
} from "@/lib/localStorage";
import {
  formatCurrency,
  getMonthKey,
} from "@/lib/dashboardMetrics";
import {
  AllocationBar,
  CATEGORY_CONFIG,
  HoldingRow,
  MonthlyNetWorthMiniChart,
} from "@/components/DashboardComponents";
import { getPrivateAccountingProfile } from "@/lib/yieldFarmingAccounting";

import { toast } from "sonner";

import AssetBreakdown from "@/components/AssetBreakdown";
import CryptoBreakdown from "@/components/CryptoBreakdown";
import AddAssetDialog from "@/components/AddAssetDialog";

import { Button } from "@/components/ui/button";

import {
  Plus,
  Camera,
  RefreshCw,
  TrendingUp,
  Bitcoin,
  WalletCards,
  Box,
  CreditCard,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  Search,
  ArrowUpRight,
  X,
  Target,
  CalendarClock,
  Trash2,
} from "lucide-react";

/* =========================================================
   STORAGE KEYS
========================================================= */

const DAILY_BASELINE_KEY =
  "daily_net_worth_baseline_pst";

const DAILY_CATEGORY_BASELINE_KEY =
  "daily_category_baseline_pst";

const MONTHLY_NET_WORTH_HISTORY_KEY =
  "monthly_net_worth_history_v2";

const LIVE_HISTORY_MAX_POINTS = 200;
const PACIFIC_TIME_ZONE = "America/Los_Angeles";
const pacificDayFormatter = new Intl.DateTimeFormat("en-CA", { timeZone: PACIFIC_TIME_ZONE, year: "numeric", month: "2-digit", day: "2-digit" });
function pacificDayKey(date) {
  const parts = Object.fromEntries(pacificDayFormatter.formatToParts(date).map(({ type, value }) => [type, value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
}
function chartDateLabel(dayKey, includeYear = false) {
  return dayKey ? new Date(dayKey + "T12:00:00Z").toLocaleDateString("en-US", { timeZone: "UTC", month: "short", day: "numeric", ...(includeYear ? { year: "numeric" } : {}) }) : "";
}
// Choose labels at evenly spaced observation indices rather than letting
// Recharts drop arbitrary labels near the right edge. Always show both ends.
export function netWorthTickIndices(count, width) {
  if (count <= 1) return count === 1 ? [0] : [];
  const capacity = Math.max(2, Math.floor((width - 44) / 48) + 1);
  const labels = Math.min(count, capacity);
  return Array.from({ length: labels }, (_, index) => Math.round(index * (count - 1) / (labels - 1)));
}

// Personal historical net-worth rows are loaded from the authenticated
// backend private accounting profile, never bundled into public source.

/* =========================================================
   DASHBOARD
========================================================= */

export default function Dashboard() {
  const fetchSequence = useRef(0);
  const [
    assets,
    setAssets,
  ] = useState([]);
  const [chartRange, setChartRange] = useState("YTD");
  const [netChartWidth, setNetChartWidth] = useState(320);
  const [chartSelections, setChartSelections] = useState({});
  const [reportingYear, setReportingYear] = useState(() => pacificDayKey(new Date()).slice(0, 4));
  useEffect(() => {
    const checkYear = () => setReportingYear(pacificDayKey(new Date()).slice(0, 4));
    const timer = window.setInterval(checkYear, 1000);
    window.addEventListener("focus", checkYear);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", checkYear); };
  }, []);
  useEffect(() => { setChartRange("YTD"); setChartSelections({}); }, [reportingYear]);
  const [financialAssets, setFinancialAssets] = useState({ value: null, incomplete: true, count: 0 });
  const [cashMonth, setCashMonth] = useState(() => new Date().toISOString().slice(0,7));
  const [bankAccounts, setBankAccounts] = useState([]);
  const [bankTransactions, setBankTransactions] = useState([]);
  const [financialGoals, setFinancialGoals] = useState(() => {
    const saved = storage.get("nam_financial_goals_v1");
    return Array.isArray(saved) ? saved : [];
  });
  const [recurringBills, setRecurringBills] = useState(() => {
    const saved = storage.get("nam_recurring_bills_v1");
    return Array.isArray(saved) ? saved : [];
  });
  const [editingFinance, setEditingFinance] = useState(null);
  const [financeDraft, setFinanceDraft] = useState({});
  const openFinanceEditor = (type, item = null) => {
    setEditingFinance({ type, id: item?.id || null });
    setFinanceDraft(item ? { ...item } : type === "goal"
      ? { title: "", saved: "", target: "" }
      : { title: "", amount: "", dueDate: "", frequency: "monthly" });
  };
  const saveFinanceItem = (event) => {
    event.preventDefault();
    const draft = { ...financeDraft, title: String(financeDraft.title || "").trim() };
    if (!draft.title) return;
    if (editingFinance.type === "goal") {
      const target = Number(draft.target), saved = Number(draft.saved);
      if (!Number.isFinite(target) || target <= 0 || !Number.isFinite(saved) || saved < 0) return;
      const nextItem = { id: editingFinance.id || `goal-${Date.now()}`, title: draft.title, saved, target };
      const next = editingFinance.id ? financialGoals.map(item => item.id === editingFinance.id ? nextItem : item) : [...financialGoals, nextItem];
      setFinancialGoals(next);
      storage.set("nam_financial_goals_v1", next);
    } else {
      const amount = Number(draft.amount);
      if (!Number.isFinite(amount) || amount < 0 || !/^\d{4}-\d{2}-\d{2}$/.test(String(draft.dueDate))) return;
      const nextItem = { id: editingFinance.id || `bill-${Date.now()}`, title: draft.title, amount, dueDate: draft.dueDate, frequency: draft.frequency === "once" ? "once" : "monthly" };
      const next = editingFinance.id ? recurringBills.map(item => item.id === editingFinance.id ? nextItem : item) : [...recurringBills, nextItem];
      setRecurringBills(next);
      storage.set("nam_recurring_bills_v1", next);
    }
    setEditingFinance(null);
  };
  const deleteFinanceItem = () => {
    if (!editingFinance?.id) return;
    const isGoal = editingFinance.type === "goal";
    const next = (isGoal ? financialGoals : recurringBills).filter(item => item.id !== editingFinance.id);
    if (isGoal) { setFinancialGoals(next); storage.set("nam_financial_goals_v1", next); }
    else { setRecurringBills(next); storage.set("nam_recurring_bills_v1", next); }
    setEditingFinance(null);
  };

  useEffect(() => {
    let mounted = true;
    Promise.all([spendingApi.accounts(), spendingApi.transactions()]).then(([accounts, transactions]) => {
      if (mounted) { setBankAccounts(Array.isArray(accounts) ? accounts : []); setBankTransactions(Array.isArray(transactions) ? transactions : []); }
    }).catch(() => {});
    return () => { mounted = false; };
  }, []);


  const [
    netWorth,
    setNetWorth,
  ] = useState(null);

  const [
    history,
    setHistory,
  ] = useState([]);

  const [dailyNetWorthHistory, setDailyNetWorthHistory] = useState([]);
  const [
    liveHistory,
    setLiveHistory,
  ] = useState(() => {
    const persisted =
      storage.getLiveHistory?.();

    return Array.isArray(
      persisted
    )
      ? persisted
      : [];
  });

  const [
    loading,
    setLoading,
  ] = useState(true);

  const [
    activeTab,
    setActiveTab,
  ] = useState(
    "all"
  );

  const [
    addDialogOpen,
    setAddDialogOpen,
  ] = useState(
    false
  );

  const [
    lastUpdated,
    setLastUpdated,
  ] = useState(
    null
  );

  const [
    dailyNetWorthChange,
    setDailyNetWorthChange,
  ] = useState(
    null
  );

  const [
    dailyCategoryChanges,
    setDailyCategoryChanges,
  ] = useState(
    null
  );

  const [
    refreshingPrices,
    setRefreshingPrices,
  ] = useState(
    false
  );

  const [
    holdingSearch,
    setHoldingSearch,
  ] = useState("");

  const [
    detailsModalOpen,
    setDetailsModalOpen,
  ] = useState(
    false
  );

  const [
    selectedCategory,
    setSelectedCategory,
  ] = useState(
    null
  );

  /* =======================================================
     LIVE HISTORY
  ======================================================= */

  useEffect(() => {
    if (
      !Array.isArray(
        liveHistory
      )
    ) {
      return;
    }

    const trimmed =
      liveHistory.slice(
        -LIVE_HISTORY_MAX_POINTS
      );

    storage.setLiveHistory?.(
      trimmed
    );
  }, [
    liveHistory,
  ]);

  /* =======================================================
     FETCH
  ======================================================= */

  const fetchData =
    useCallback(
      async () => {
        const requestId = ++fetchSequence.current;
        const isCurrent = () => fetchSequence.current === requestId;
        try {
          const storedAssets =
            storage.getAssets?.() ||
            [];

          // Home is a consumer of the authenticated source-owned business
          // Balance Sheet. Never reconstruct bank cash, GPU depreciation,
          // Lulo withdrawals, provider holdings or BTC values in this tab.
          let businessAssets;
          let cryptoTotal;
          try {
            const source = await api.get(
              "/api/project-tracking/financial-core/home-business"
            );
            const business = source?.business;
            if (source?.sourceOfCalculation !== "backend-home-business" ||
                !business || typeof business !== "object" ||
                !(Number.isFinite(source.cryptoTotalUsd) ||
                  (!business.incomplete && !business.liabilitiesIncomplete &&
                   Number.isFinite(business.netValue) && business.count > 0)) ||
                (business.netValue != null &&
                 !Number.isFinite(business.netValue)) ||
                typeof business.incomplete !== "boolean" ||
                typeof business.liabilitiesIncomplete !== "boolean") {
              throw Error("Incomplete server-owned business snapshot");
            }
            businessAssets = business;
            cryptoTotal = source.cryptoTotalUsd;
          } catch {
            if (isCurrent()) toast.error(
              "Business assets unavailable. Previous verified values were preserved."
            );
            return;
          }
          let calculatedNetWorth;
          try {
            const server = await api.post(
              "/api/project-tracking/financial-core/net-worth", {
                assets: storedAssets,
                business: businessAssets,
                cryptoTotal,
              },
            );
            const valid = server?.sourceOfCalculation === "backend-financial-core" &&
              Number.isFinite(server.total_net_worth) &&
              Number.isInteger(server.asset_count) &&
              ["stocks", "crypto", "cash", "other", "debts"].every(
                key => Number.isFinite(server.breakdown?.[key])
              );
            if (!valid) throw Error("Net worth response is incomplete.");
            calculatedNetWorth = {
              total_net_worth: server.total_net_worth,
              breakdown: server.breakdown,
              asset_count: server.asset_count,
            };
          } catch (error) {
            if (isCurrent()) toast.error(
              "Net worth unavailable. Previous verified values were preserved."
            );
            return;
          }
          if (!isCurrent()) return;
          setFinancialAssets(businessAssets);

          let trends = null;
          try {
            const server = await api.post("/api/net-worth/home-trends", {
              assets: storedAssets,
              business: businessAssets,
              cryptoTotal,
              expectedNetWorth: calculatedNetWorth.total_net_worth,
              expectedBreakdown: calculatedNetWorth.breakdown,
            });
            if (
              server?.sourceOfCalculation === "backend-networth-trends-v1" &&
              server.dailyChange?.dateKey === server.dateKey &&
              Array.isArray(server.monthlyHistory) &&
              server.categoryChanges &&
              Math.abs(Number(server.netWorth?.total_net_worth) -
                calculatedNetWorth.total_net_worth) < 0.005
            ) {
              trends = server;
            }
          } catch {
            // Older backend, or unverified net-worth parity: display only.
            // Never generate browser-side financial history writes.
          }
          if (!isCurrent()) return;
          // No browser-generated daily/monthly financial trend fallback.
          // If the backend trend calculation is unavailable, preserve the
          // previously verified trend display rather than asserting a new
          // computed history from browser-local baselines.

          setAssets(
            storedAssets
          );

          setNetWorth(
            calculatedNetWorth
          );

          if (trends) {
            setDailyNetWorthChange(trends.dailyChange);
            setDailyCategoryChanges(trends.categoryChanges);
            setHistory(trends.monthlyHistory);
            if (Array.isArray(trends.dailyHistory)) setDailyNetWorthHistory(trends.dailyHistory);
          }

          setLastUpdated(
            new Date()
          );

          setLiveHistory(
            (previous) => {
              if (
                previous.length ===
                0
              ) {
                return [
                  {
                    timestamp:
                      new Date().toISOString(),

                    value:
                      calculatedNetWorth.total_net_worth,
                  },
                ];
              }

              return previous;
            }
          );
        } catch (
          error
        ) {
          if (isCurrent()) {
            console.error(error);
            toast.error("Failed to load data");
          }
        } finally {
          if (isCurrent()) setLoading(false);
        }
      },

      []
    );

  useEffect(() => {
    // A provider/bank/equipment update changes Home's *entire* net worth,
    // not just the business card. Coalesce related writes from the same
    // transaction and ignore history/baseline keys written by fetchData itself.
    let pending = null;
    const refresh = () => fetchData();
    const unsubscribe = subscribe(key => {
      if (!shouldRefreshHomeNetWorth(key)) return;
      if (pending !== null) window.clearTimeout(pending);
      pending = window.setTimeout(() => {
        pending = null;
        refresh();
      }, 80);
    });
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener("focus", refresh);
    return () => {
      unsubscribe();
      if (pending !== null) window.clearTimeout(pending);
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [fetchData]);

  useEffect(() => {
    fetchData();

    const refreshFromProjectIncome =
      () => {
        fetchData();
      };

    /*
     * Keep the parent Net Worth Crypto total synchronized
     * with the Project Income balance and Bitcoin cache.
     */
    window.addEventListener(
      "project-income-portfolio-balance-updated",
      refreshFromProjectIncome
    );

    window.addEventListener(
      "project-crypto-updated",
      refreshFromProjectIncome
    );

    const interval =
      setInterval(
        () => {
          fetchData();
        },

        10 *
          60 *
          1000
      );

    return () => {
      clearInterval(
        interval
      );

      window.removeEventListener(
        "project-income-portfolio-balance-updated",
        refreshFromProjectIncome
      );

      window.removeEventListener(
        "project-crypto-updated",
        refreshFromProjectIncome
      );
    };
  }, [
    fetchData,
  ]);

  /* =======================================================
     ESC CLOSE MODAL
  ======================================================= */

  useEffect(() => {
    if (
      !detailsModalOpen
    ) {
      return;
    }

    const handleKeyDown =
      (
        event
      ) => {
        if (
          event.key ===
          "Escape"
        ) {
          setDetailsModalOpen(
            false
          );
        }
      };

    window.addEventListener(
      "keydown",

      handleKeyDown
    );

    return () => {
      window.removeEventListener(
        "keydown",

        handleKeyDown
      );
    };
  }, [
    detailsModalOpen,
  ]);

  /* =======================================================
     SNAPSHOT
  ======================================================= */

  const handleSnapshot =
    async () => {
      try {
        await netWorthApi.saveSnapshot();

        const historyRes =
          await netWorthApi.getHistory();

        if (
          Array.isArray(
            historyRes?.data
          )
        ) {
          setHistory(
            historyRes.data
          );
        }

        toast.success(
          "Snapshot saved"
        );
      } catch (
        error
      ) {
        console.error(
          error
        );

        toast.error(
          "Failed to save snapshot"
        );
      }
    };

  /* =======================================================
     CREATED
  ======================================================= */

  const handleAssetCreated =
    () => {
      setAddDialogOpen(
        false
      );

      fetchData();
    };

  /* =======================================================
     REFRESH
  ======================================================= */

  const handleRefreshPrices =
    useCallback(
      async () => {
        setRefreshingPrices(
          true
        );

        try {
          const result =
            await pricesApi.refreshAll();

          await fetchData();

          toast.success(
            result?.updatedCount >
              0
              ? `Updated ${result.updatedCount} asset prices`
              : "Prices are already up to date"
          );
        } catch (
          error
        ) {
          console.error(
            error
          );

          toast.error(
            "Failed to refresh prices"
          );
        } finally {
          setRefreshingPrices(
            false
          );
        }
      },

      [
        fetchData,
      ]
    );

  const handleAssetUpdated =
    () =>
      fetchData();

  const handleAssetDeleted =
    () =>
      fetchData();

  /* =======================================================
     MODAL
  ======================================================= */

  const openCategoryModal =
    (
      category
    ) => {
      setSelectedCategory(
        category
      );

      setDetailsModalOpen(
        true
      );
    };

  const closeCategoryModal =
    () => {
      setDetailsModalOpen(
        false
      );
    };

  /* =======================================================
     LOADING
  ======================================================= */

  if (
    loading
  ) {
    return (
      <div
        className="
          flex
          min-h-[70vh]
          items-center
          justify-center
        "
        data-testid="loading-spinner"
      >
        <div className="animate-pulse font-mono text-sm text-muted-foreground">
          Loading...
        </div>
      </div>
    );
  }

  /* =======================================================
     DATA
  ======================================================= */

  const breakdown =
    netWorth?.breakdown || {
      stocks: 0,

      crypto: 0,

      cash: 0,

      other: 0,

      debts: 0,
    };

  // Never promote an unavailable backend valuation to a real $0.
  const hasVerifiedNetWorth = Number.isFinite(netWorth?.total_net_worth);
  const totalNetWorth = hasVerifiedNetWorth ? netWorth.total_net_worth : null;

  const allocationCategories =
    [
      "stocks",

      "crypto",

      "cash",

      "other",

      "debts",
    ];

  const homeBalance = category => !hasVerifiedNetWorth ? null :
    category === "crypto" ? financialAssets.value : breakdown[category];
  const maxAllocation = Math.max(
    ...allocationCategories.map(category => Math.abs(Number(homeBalance(category)) || 0)),
    1,
  );

  const assetCounts = {
    stocks:
      assets.filter(
        (
          asset
        ) =>
          asset.category ===
          "stocks"
      ).length,

    cash:
      assets.filter(
        (
          asset
        ) =>
          asset.category ===
          "cash"
      ).length,

    other:
      assets.filter(
        (
          asset
        ) =>
          asset.category ===
          "other"
      ).length,

    debts:
      assets.filter(
        (
          asset
        ) =>
          asset.category ===
          "debts"
      ).length,
  };

  const holdingRows = [
    {
      category:
        "stocks",

      value:
        breakdown.stocks,

      subtitle: `${
        assetCounts.stocks
      } ${
        assetCounts.stocks ===
        1
          ? "account"
          : "accounts"
      }`,

      dailyChange:
        dailyCategoryChanges
          ?.stocks || 0,
    },

    {
      category:
        "crypto",

      value:
        breakdown.crypto,

      subtitle:
        "Projects and Bitcoin",

      dailyChange:
        dailyCategoryChanges
          ?.crypto || 0,
    },

    {
      category:
        "cash",

      value:
        breakdown.cash,

      subtitle: `${
        assetCounts.cash
      } ${
        assetCounts.cash ===
        1
          ? "account"
          : "accounts"
      }`,

      dailyChange:
        dailyCategoryChanges
          ?.cash || 0,
    },

    {
      category:
        "other",

      value:
        breakdown.other,

      subtitle: `${
        assetCounts.other
      } ${
        assetCounts.other ===
        1
          ? "asset"
          : "assets"
      }`,

      dailyChange:
        dailyCategoryChanges
          ?.other || 0,
    },

    {
      category:
        "debts",

      value:
        breakdown.debts,

      subtitle: `${
        assetCounts.debts
      } ${
        assetCounts.debts ===
        1
          ? "account"
          : "accounts"
      }`,

      dailyChange:
        dailyCategoryChanges
          ?.debts || 0,
    },
  ];

  const filteredHoldingRows =
    holdingRows.filter(
      (
        row
      ) => {
        if (
          activeTab !==
            "all" &&
          row.category !==
            activeTab
        ) {
          return false;
        }

        if (
          !holdingSearch.trim()
        ) {
          return true;
        }

        const query =
          holdingSearch
            .trim()
            .toLowerCase();

        return (
          CATEGORY_CONFIG[
            row.category
          ].label
            .toLowerCase()
            .includes(
              query
            ) ||
          row.subtitle
            .toLowerCase()
            .includes(
              query
            )
        );
      }
    );

  const todayChange =
    dailyNetWorthChange
      ?.change || 0;

  const todayPositive =
    todayChange >= 0;

  const currentMonth =
    history.find(
      (
        item
      ) =>
        item.monthKey ===
        getMonthKey()
    );

  /* =======================================================
     UI
  ======================================================= */

  const now = new Date();
  const todayKey = pacificDayKey(now);
  const currentMonthKey = todayKey.slice(0, 7);

  // Private profile monthly values are user-confirmed history.
  // Ignore duplicate snapshots for those months rather than replacing them.
  // Outside that known history, preserve genuine numeric zeros and discard
  // missing/invalid values (Number(null) and Number("") both become zero).
  const parseHistoricalValue = raw => {
    if (raw == null || typeof raw === "boolean" || (typeof raw === "string" && raw.trim() === "")) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
  };
  const toHistoryPoint = (dateInput, rawValue) => {
    if (dateInput == null || dateInput === "") return null;
    const date = new Date(dateInput);
    const value = parseHistoricalValue(rawValue);
    if (!Number.isFinite(date.getTime()) || value === null) return null;
    // Date-only imported records are calendar dates, not UTC timestamps.
    const dayKey = typeof dateInput === "string" && /^\d{4}-\d{2}-\d{2}$/.test(dateInput) ? dateInput : pacificDayKey(date);
    return { date, dayKey, value };
  };
  const privateHistory = Array.isArray(getPrivateAccountingProfile()?.netWorthHistory)
    ? getPrivateAccountingProfile().netWorthHistory
    : [];
  const importedMonths = new Set(privateHistory.map(p => String(p?.date || "").slice(0, 7)));
  const isImportedMonth = point => importedMonths.has(point.dayKey.slice(0, 7));
  const livePoints = (liveHistory || [])
    .map(p => p && toHistoryPoint(p.timestamp || p.date || p.time, p.value))
    .filter(p => p && !isImportedMonth(p));
  const monthPoints = (history || [])
    .map(p => p && toHistoryPoint(p.monthKey ? p.monthKey + "-01" : (p.timestamp || p.date || p.time), p.value ?? p.total_net_worth))
    .filter(p => p && !isImportedMonth(p));
  const importedPoints = privateHistory.map(p => toHistoryPoint(p.date, p.value)).filter(Boolean);
  const currentPoint = hasVerifiedNetWorth && lastUpdated ? toHistoryPoint(lastUpdated, totalNetWorth) : null;
  // A previously persisted May 9, 2026 zero snapshot is not a verified
  // portfolio valuation. Hide that exact point on the chart only; leave all
  // underlying server-backed history and other legitimate zero values intact.
  const isUnverifiedMay9Zero = point =>
    point.value === 0 &&
    point.dayKey === "2026-05-09";
  // The current month is a live month: display one up-to-date value at
  // today's date instead of both a first-of-month snapshot and today's value.
  // Historical records stay in storage unchanged.
  const recorded = [...importedPoints, ...monthPoints, ...livePoints]
    .filter(p => !currentPoint || currentPoint.dayKey.slice(0, 7) !== currentMonthKey || p.dayKey.slice(0, 7) !== currentMonthKey)
    .concat(currentPoint && currentPoint.dayKey.slice(0, 7) === currentMonthKey ? [currentPoint] : [])
    .filter(p => !isUnverifiedMay9Zero(p))
    .sort((a,b) => a.dayKey.localeCompare(b.dayKey) || a.date-b.date);
  // Do not clear the stored history. Only the default display period rolls over.
  // Daily periods use only actual dated valuations. A legacy month-only
  // value is not evidence of a valuation on the first day of that month.
  const exactByDay = new Map();
  const verifiedDaily = dailyNetWorthHistory.map(p => toHistoryPoint(p.dateKey, p.value)).filter(Boolean);
  for (const point of [...livePoints, ...importedPoints, ...verifiedDaily, ...(currentPoint ? [currentPoint] : [])]) {
    if (!isUnverifiedMay9Zero(point) && point.dayKey <= todayKey) exactByDay.set(point.dayKey, point);
  }
  const exactPoints = [...exactByDay.values()].sort((a,b) => a.dayKey.localeCompare(b.dayKey));
  const currentPeriod = netWorthPeriodStart(chartRange, todayKey);
  const selectedPeriod = chartSelections[chartRange] || currentPeriod;
  const earliestDay = [...recorded, ...exactPoints].map(point => point.dayKey).filter(key => key <= todayKey).sort()[0] || todayKey;
  const earliestPeriod = netWorthPeriodStart(chartRange, earliestDay);
  const historicalPeriod = chartRange !== "ALL" && selectedPeriod !== currentPeriod;
  const canGoPrevious = chartRange !== "ALL" && selectedPeriod > earliestPeriod;
  const canGoNext = chartRange !== "ALL" && selectedPeriod < currentPeriod;
  const navigateNetWorth = direction => {
    const next = shiftNetWorthPeriod(chartRange, selectedPeriod, direction);
    setChartSelections(prior => ({ ...prior, [chartRange]: next === currentPeriod ? null : next }));
  };
  let combined = filterNetWorthPeriod(chartRange === "1W" || chartRange === "1M" ? exactPoints : recorded, chartRange, selectedPeriod, todayKey);
  // A monthly view can show a recorded monthly valuation if it has no daily
  // observations. Label it as a month, not as a fabricated exact date.
  if (chartRange === "1M" && !combined.length) {
    combined = filterNetWorthPeriod(monthPoints, chartRange, selectedPeriod, todayKey).map(point => ({...point, monthOnly:true}));
  }
  // Keep observations evenly spaced and use their Pacific calendar dates.
  const netChart = combined.map((p, pointIndex) => ({ pointIndex, dateKey: p.dayKey, value: p.value, monthOnly: p.monthOnly }));
  const netChartTicks = netWorthTickIndices(netChart.length, netChartWidth);
  const archiveValue = historicalPeriod && combined.length ? combined[combined.length - 1].value : null;
  const netWorthPointLabel = (index, includeYear = false) => {
    const point = netChart[index];
    return point?.monthOnly ? netWorthPeriodLabel("1M", point.dateKey.slice(0,7) + "-01") : chartDateLabel(point?.dateKey, includeYear);
  };
  const [cashYear, cashMonthNum] = cashMonth.split("-").map(Number);
  const days = new Date(cashYear, cashMonthNum, 0).getDate();
  const cashDays = Array.from({length:days}, (_,i) => ({day:String(i+1),income:0,expenses:0}));
  bankTransactions.filter(t => t.date?.startsWith(cashMonth)).forEach(t => {
    const day = Number(t.date.slice(-2));
    if (day < 1 || day > days) return;
    const amount = Math.abs(Number(t.amount || 0));
    if (t.category === "Income") cashDays[day-1].income += amount;
    else if (!["Transfers","Payments"].includes(t.category)) cashDays[day-1].expenses += amount;
  });
  const incomeTotal = cashDays.reduce((sum,d) => sum+d.income,0);
  const expenseTotal = cashDays.reduce((sum,d) => sum+d.expenses,0);
  const card = "min-w-0 overflow-hidden rounded-[14px] border border-border/50 bg-card shadow-[0_8px_24px_rgba(0,0,0,0.08)]";
  const monthTitle = new Date(cashYear, cashMonthNum - 1, 1).toLocaleDateString("en-US", { month: "long", year: "numeric" });
  const bankTotal = bankAccounts.reduce((sum, account) => sum + Number(account.currentBalance ?? 0), 0);
  const sortedBankAccounts = [...bankAccounts].sort((a, b) => {
    const balanceA = a.currentBalance == null ? -Infinity : Number(a.currentBalance);
    const balanceB = b.currentBalance == null ? -Infinity : Number(b.currentBalance);
    return (Number.isFinite(balanceB) ? balanceB : -Infinity) - (Number.isFinite(balanceA) ? balanceA : -Infinity);
  });
  const netCashFlow = incomeTotal - expenseTotal;
  const nextBills = recurringBills.map(bill => {
    const date = new Date(`${bill.dueDate}T12:00:00`);
    if (!Number.isFinite(date.getTime())) return null;
    const today = new Date();
    today.setHours(0,0,0,0);
    if (bill.frequency === "monthly") {
      const day = date.getDate();
      let due = new Date(today.getFullYear(), today.getMonth(), Math.min(day, new Date(today.getFullYear(),today.getMonth()+1,0).getDate()),12);
      if (due < today) due = new Date(today.getFullYear(),today.getMonth()+1,Math.min(day,new Date(today.getFullYear(),today.getMonth()+2,0).getDate()),12);
      return { ...bill, nextDate: due };
    }
    return date >= today ? { ...bill, nextDate: date } : null;
  }).filter(Boolean).sort((a,b) => a.nextDate-b.nextDate);
  const netWorthCategories = [...allocationCategories].map(category => ({
    category,
    label: CATEGORY_CONFIG[category].shortLabel,
    change: Number(dailyCategoryChanges?.[category]) || 0,
  })).sort((a,b) => Math.abs(b.change)-Math.abs(a.change));
  const categoryChangeTotal = netWorthCategories.reduce((sum,item) => sum + item.change, 0);
  const hasDailyChange = dailyCategoryChanges !== null && netWorthCategories.some(item => item.change !== 0);

  const chartTooltipStyle = { background: "#17191d", border: "1px solid #30343b", borderRadius: 10, color: "#f1f5f9", fontSize: 12 };

  return (
    <div className="w-full min-w-0 max-w-none space-y-3 pb-7" data-testid="dashboard">
      <header className="flex flex-wrap items-center justify-between gap-4 pb-1">
        <div className="min-w-0">
          <h1 className="text-[22px] font-semibold leading-tight tracking-tight" data-testid="page-title">Hi Christian</h1>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="outline" onClick={handleRefreshPrices} disabled={refreshingPrices} className="h-9 border-border/60 bg-card px-3 text-xs">
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />Refresh
          </Button>
          <Button size="sm" onClick={() => setAddDialogOpen(true)} className="h-9 px-3 text-xs">
            <Plus className="mr-1.5 h-3.5 w-3.5" />Add asset
          </Button>
        </div>
      </header>

      <div className="grid min-w-0 items-stretch gap-[13px] md:grid-cols-2 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)_minmax(0,1fr)]">
        <section className={card + " md:col-span-2 xl:col-span-3"} aria-label="Net worth">
          <div className="flex items-center justify-between border-b border-border/40 px-4 py-3">
            <h2 className="text-[10px] font-semibold uppercase tracking-[0.17em] text-muted-foreground">Net worth</h2>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[10px] text-muted-foreground">{historicalPeriod ? "Last recorded value" : "Total portfolio"}</span>
              {chartRange !== "ALL" && <div className="flex items-center rounded-md border border-border/60 bg-background" aria-label="Net worth chart date selector">
                <button type="button" aria-label="Previous period" disabled={!canGoPrevious} onClick={() => navigateNetWorth(-1)} className="rounded-l-md p-1.5 text-muted-foreground hover:text-foreground disabled:cursor-not-allowed disabled:opacity-30"><ChevronLeft className="h-3.5 w-3.5"/></button>
                <span aria-live="polite" className="whitespace-nowrap px-1 text-[11px] font-medium tabular-nums">{netWorthPeriodLabel(chartRange, selectedPeriod)}</span>
                <button type="button" aria-label="Next period" disabled={!canGoNext} onClick={() => navigateNetWorth(1)} className="rounded-r-md p-1.5 text-muted-foreground hover:text-foreground disabled:cursor-not-allowed disabled:opacity-30"><ChevronRight className="h-3.5 w-3.5"/></button>
              </div>}
            </div>
          </div>
          <div className="px-4 pt-3">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-2">
              <p className="text-[clamp(24px,2.2vw,30px)] font-semibold leading-none tracking-tight tabular-nums">{historicalPeriod ? (archiveValue !== null ? formatCurrency(archiveValue) : "Unavailable") : hasVerifiedNetWorth ? formatCurrency(totalNetWorth) : "Unavailable"}</p>
              {!historicalPeriod && hasVerifiedNetWorth && dailyNetWorthChange && <span className={`text-xs font-medium tabular-nums ${todayPositive ? "text-emerald-400" : "text-rose-400"}`}>
                {todayPositive ? "+" : "−"}{formatCurrency(Math.abs(todayChange))} today
              </span>}
            </div>
            <div className="mt-2 h-[clamp(270px,40vh,440px)] w-full">
              {netChart.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%" onResize={width => setNetChartWidth(width)}>
                  <AreaChart data={netChart} margin={{ top: 18, right: 22, bottom: 0, left: 22 }}>
                    <defs>
                      <linearGradient id="dashboardNetFill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor="#38a5df" stopOpacity={0.19} />
                        <stop offset="100%" stopColor="#38a5df" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <XAxis dataKey="pointIndex" type="category" axisLine={false} tickLine={false} tick={{ fill: "#78828d", fontSize: 10 }} ticks={netChartTicks} interval={0} dy={8} tickFormatter={index => netWorthPointLabel(index)} />
                    <YAxis hide domain={["auto", "auto"]} />
                    <Tooltip offset={12} formatter={value => formatCurrency(value)} labelFormatter={index => netWorthPointLabel(index, true)} contentStyle={chartTooltipStyle} />
                    <Area dataKey="value" type="monotone" stroke="#38a5df" fill="url(#dashboardNetFill)" strokeWidth={2.25} dot={netChart.length < 3 ? { r: 2.5, fill: "#38a5df" } : false} activeDot={{ r: 4 }} />
                  </AreaChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-muted-foreground">No net worth history recorded for this period yet.</div>
              )}
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/40 px-4 py-2.5">
            <span className="text-[11px] text-muted-foreground">{netChart.length < 3 ? `${netChart.length} recorded ${netChart.length === 1 ? "value" : "values"} in this range` : "Net worth history · recorded values spaced evenly"}</span>
            {<div className="flex flex-wrap items-center gap-0.5 rounded-lg bg-background/70 p-0.5" aria-label="Net worth time range">
              {["1W", "1M", "3M", "YTD", "ALL"].map(range => (
                <button key={range} type="button" onClick={() => setChartRange(range)}
                  aria-pressed={chartRange === range}
                  className={`min-w-9 rounded-md px-2.5 py-1.5 text-[10px] font-medium transition-colors ${chartRange === range ? "bg-secondary text-foreground" : "text-muted-foreground hover:bg-secondary/60 hover:text-foreground"}`}>
                  {{ "1W":"Weekly", "1M":"Monthly", "3M":"Quarterly", YTD:"Yearly", ALL:"All Years" }[range]}
                </button>
              ))}
            </div>}
          </div>
        </section>

        <section className={card + " xl:min-h-[320px]"} aria-label="Cash flow">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/40 px-4 py-3">
            <h2 className="text-[10px] font-semibold uppercase tracking-[0.17em] text-muted-foreground">Cash flow</h2>
            <input type="month" aria-label="Cash flow month" value={cashMonth} onChange={event => setCashMonth(event.target.value)}
              className="max-w-full rounded-md border border-border/60 bg-background px-2 py-1 text-[11px] text-foreground" />
          </div>
          <div className="px-4 pb-3 pt-3">
            <p className="text-[11px] text-muted-foreground">{monthTitle}</p>
            <div className="mt-3 grid grid-cols-3 gap-2 border-b border-border/30 pb-3">
              <div className="min-w-0"><p className="text-[11px] text-muted-foreground">Income</p><p className="mt-1 text-[clamp(14px,1.5vw,21px)] font-semibold tabular-nums text-emerald-400">{formatCurrency(incomeTotal)}</p></div>
              <div className="min-w-0"><p className="text-[11px] text-muted-foreground">Expenses</p><p className="mt-1 text-[clamp(14px,1.5vw,21px)] font-semibold tabular-nums">{formatCurrency(expenseTotal)}</p></div>
              <div className="min-w-0"><p className="text-[11px] text-muted-foreground">Net cash flow</p><p className={`mt-1 text-[clamp(14px,1.5vw,21px)] font-semibold tabular-nums ${netCashFlow >= 0 ? "text-emerald-400" : "text-rose-400"}`}>{formatCurrency(netCashFlow)}</p></div>
            </div>
            <div className="mt-2 h-[152px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={cashDays} barGap={1} margin={{ top: 6, right: 0, bottom: 0, left: -10 }}>
                  <XAxis dataKey="day" axisLine={false} tickLine={false} tick={{ fill: "#78828d", fontSize: 10 }} minTickGap={18} />
                  <YAxis tickLine={false} axisLine={false} tick={{ fill: "#78828d", fontSize: 10 }} width={48} tickFormatter={value => "$" + value} />
                  <Tooltip cursor={false} contentStyle={chartTooltipStyle} formatter={value => formatCurrency(value)} />
                  <Bar dataKey="income" name="Income" fill="#36b990" radius={[2, 2, 0, 0]} />
                  <Bar dataKey="expenses" name="Expenses" fill="#d97a9b" radius={[2, 2, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="mt-2 flex items-center gap-5 text-[11px] text-muted-foreground">
              <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-[#36b990]" />Income</span>
              <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-[#d97a9b]" />Expenses</span>
            </div>
          </div>
        </section>

        <section className={card + " xl:min-h-[320px]"} aria-label="Net worth change breakdown">
          <div className="flex items-center justify-between border-b border-border/40 px-4 py-3">
            <h2 className="text-[10px] font-semibold uppercase tracking-[0.17em] text-muted-foreground">Net worth change</h2>
            <span className="text-[10px] text-muted-foreground">Today</span>
          </div>
          <div className="px-4 py-3">
            <p className={`mb-3 text-[23px] font-semibold tabular-nums ${todayChange >= 0 ? "text-emerald-400":"text-rose-400"}`}>{todayChange >= 0 ? "+" : ""}{formatCurrency(todayChange)}</p>
            {dailyCategoryChanges === null ? <p className="py-4 text-xs text-muted-foreground">Daily change data is not available yet.</p> : (
              <div className="space-y-2.5">
                {netWorthCategories.map(item => {
                  const Icon = CATEGORY_CONFIG[item.category].icon;
                  return <div key={item.category} className="flex items-center gap-2 text-xs">
                    <Icon className={`h-3.5 w-3.5 ${CATEGORY_CONFIG[item.category].color}`} />
                    <span className="min-w-0 flex-1">{item.label}</span>
                    <span className={`tabular-nums ${item.change > 0 ? "text-emerald-400" : item.change < 0 ? "text-rose-400":"text-muted-foreground"}`}>{item.change > 0 ? "+" : ""}{formatCurrency(item.change)}</span>
                    <span className="w-12 text-right tabular-nums text-muted-foreground">{Math.abs(categoryChangeTotal) > 0 ? `${(item.change / categoryChangeTotal * 100).toFixed(1)}%` : "—"}</span>
                  </div>;
                })}
                {!hasDailyChange && <p className="pt-1 text-[10px] text-muted-foreground">No category changes recorded today.</p>}
              </div>
            )}
          </div>
        </section>

        <section className={card + " md:col-span-2 xl:col-span-1 xl:min-h-[320px]"} aria-label="Balances">
          <div className="border-b border-border/40 px-4 py-3">
            <h2 className="text-[10px] font-semibold uppercase tracking-[0.17em] text-muted-foreground">Balances</h2>
          </div>
          <div className="space-y-2 px-4 py-3">
            {[...allocationCategories].sort((a, b) =>
              Math.abs(Number(homeBalance(b)) || 0) -
              Math.abs(Number(homeBalance(a)) || 0)).map(category => (
              <button key={category} type="button" onClick={() => openCategoryModal(category)}
                className="block w-full rounded-lg px-1 py-1.5 text-left transition-colors hover:bg-secondary/35"
                aria-label={`View ${category === "crypto" ? "Crypto Business" : category} details`}>
                <AllocationBar category={category}
                  value={homeBalance(category)}
                  label={category === "crypto" ? "Crypto Business" : undefined}
                  unverified={!hasVerifiedNetWorth || (category === "crypto" && financialAssets.incomplete)}
                  maxValue={maxAllocation} />
              </button>
            ))}
          </div>
        </section>
      </div>

      {editingFinance && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm" onMouseDown={event => { if(event.target === event.currentTarget) setEditingFinance(null); }}>
          <div role="dialog" aria-modal="true" aria-label={editingFinance.type === "goal" ? "Edit financial goal" : "Edit recurring bill"} className="w-full max-w-md rounded-xl border border-border/70 bg-card p-5 shadow-2xl">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-semibold">{editingFinance.id ? "Edit" : "Add"} {editingFinance.type === "goal" ? "financial goal" : "recurring bill"}</h2>
              <button type="button" onClick={() => setEditingFinance(null)} aria-label="Close editor"><X className="h-4 w-4 text-muted-foreground" /></button>
            </div>
            <form onSubmit={saveFinanceItem} className="space-y-3">
              <label className="block text-xs text-muted-foreground">Name
                <input required maxLength={80} value={financeDraft.title || ""} onChange={event => setFinanceDraft({...financeDraft,title:event.target.value})} className="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground" placeholder={editingFinance.type === "goal" ? "Goal name" : "Bill name"} />
              </label>
              {editingFinance.type === "goal" ? (<>
                <label className="block text-xs text-muted-foreground">Current savings
                  <input required type="number" min="0" step="0.01" value={financeDraft.saved ?? ""} onChange={event => setFinanceDraft({...financeDraft,saved:event.target.value})} className="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground" />
                </label>
                <label className="block text-xs text-muted-foreground">Target
                  <input required type="number" min="0.01" step="0.01" value={financeDraft.target ?? ""} onChange={event => setFinanceDraft({...financeDraft,target:event.target.value})} className="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground" />
                </label>
              </>) : (<>
                <label className="block text-xs text-muted-foreground">Amount
                  <input required type="number" min="0" step="0.01" value={financeDraft.amount ?? ""} onChange={event => setFinanceDraft({...financeDraft,amount:event.target.value})} className="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground" />
                </label>
                <label className="block text-xs text-muted-foreground">First due date
                  <input required type="date" value={financeDraft.dueDate || ""} onChange={event => setFinanceDraft({...financeDraft,dueDate:event.target.value})} className="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground" />
                </label>
                <label className="block text-xs text-muted-foreground">Repeat
                  <select value={financeDraft.frequency || "monthly"} onChange={event => setFinanceDraft({...financeDraft,frequency:event.target.value})} className="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground"><option value="monthly">Monthly</option><option value="once">One-time</option></select>
                </label>
              </>)}
              <div className="flex items-center justify-between gap-2 pt-2">
                {editingFinance.id ? <button type="button" onClick={deleteFinanceItem} className="flex items-center gap-1 text-xs text-rose-400"><Trash2 className="h-3.5 w-3.5" />Delete</button> : <span />}
                <div className="flex items-center gap-2">
                  <Button type="button" variant="outline" size="sm" onClick={() => setEditingFinance(null)}>Cancel</Button>
                  <Button type="submit" size="sm">Save</Button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* =================================================
          DETAILS MODAL
      ================================================= */}

      {detailsModalOpen &&
        selectedCategory && (
<div
  className="
    fixed
    inset-0
    z-40
    flex
    items-center
    justify-center
    bg-black/75
    p-4
    backdrop-blur-sm
  "
            onMouseDown={(
              event
            ) => {
              if (
                event.target ===
                event.currentTarget
              ) {
                closeCategoryModal();
              }
            }}
          >
            <div
              className="
                flex
                max-h-[88vh]
                w-full
                max-w-5xl
                flex-col
                overflow-hidden
                rounded-lg
                border
                border-border/60
                bg-card
                shadow-2xl
              "
              role="dialog"
              aria-modal="true"
              aria-labelledby="holding-details-title"
            >
              {/* HEADER */}

              <div
                className="
                  flex
                  shrink-0
                  items-center
                  justify-between
                  border-b
                  border-border/40
                  px-6
                  py-5
                "
              >
                <div className="flex items-center gap-4">
                  {(() => {
                    const Icon =
                      CATEGORY_CONFIG[
                        selectedCategory
                      ].icon;

                    return (
                      <div
                        className="
                          flex
                          h-11
                          w-11
                          items-center
                          justify-center
                          rounded-md
                          bg-secondary
                        "
                      >
                        <Icon
                          className={`h-6 w-6 ${
                            CATEGORY_CONFIG[
                              selectedCategory
                            ].color
                          }`}
                          strokeWidth={
                            1.8
                          }
                        />
                      </div>
                    );
                  })()}

                  <div>
                    <h2
                      id="holding-details-title"
                      className="
                        text-xl
                        font-semibold
                        text-foreground
                      "
                    >
                      {
                        selectedCategory === "crypto" ? "Crypto Business" :
                        CATEGORY_CONFIG[selectedCategory].label
                      }
                    </h2>

                    <p className="mt-1 text-sm text-muted-foreground">
                      {selectedCategory ===
                      "crypto"
                        ? "Balance Sheet total, including BTC and equipment"
                        : selectedCategory ===
                            "other"
                          ? `${assetCounts.other} ${
                              assetCounts.other ===
                              1
                                ? "asset"
                                : "assets"
                            }`
                          : `${
                              assetCounts[
                                selectedCategory
                              ] ||
                              0
                            } ${
                              assetCounts[
                                selectedCategory
                              ] ===
                              1
                                ? "account"
                                : "accounts"
                            }`}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-4">
                  <p className="hidden text-xl font-semibold text-foreground sm:block">
                    {selectedCategory ===
                    "debts"
                      ? "−"
                      : ""}

                    {selectedCategory === "crypto" && financialAssets.incomplete
                      ? "—"
                      : formatCurrency(Math.abs(
                          selectedCategory === "crypto"
                            ? financialAssets.value
                            : breakdown[selectedCategory] || 0
                        ))}
                  </p>

                  <button
                    type="button"
                    onClick={
                      closeCategoryModal
                    }
                    className="
                      flex
                      h-10
                      w-10
                      items-center
                      justify-center
                      rounded-md
                      text-muted-foreground
                      transition-colors
                      hover:bg-secondary
                      hover:text-foreground
                    "
                    aria-label="Close details"
                  >
                    <X
                      className="h-5 w-5"
                      strokeWidth={
                        1.8
                      }
                    />
                  </button>
                </div>
              </div>

              {/* MOBILE TOTAL */}

              <div className="border-b border-border/40 px-6 py-4 sm:hidden">
                <p className="text-xs uppercase tracking-wide text-muted-foreground">
                  Total
                </p>

                <p className="mt-1 text-2xl font-semibold text-foreground">
                  {selectedCategory ===
                  "debts"
                    ? "−"
                    : ""}

                  {selectedCategory === "crypto" && financialAssets.incomplete
                      ? "—"
                      : formatCurrency(Math.abs(
                          selectedCategory === "crypto"
                            ? financialAssets.value
                            : breakdown[selectedCategory] || 0
                        ))}
                </p>
              </div>

              {selectedCategory === "crypto" && (
                <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6">
                  <CryptoBreakdown />
                </div>
              )}

              {selectedCategory !== "crypto" && (
                <div className="min-h-0 flex-1 overflow-y-auto p-6">
                  <AssetBreakdown
                    key={`modal-${selectedCategory}`}
                    category={selectedCategory}
                    assets={assets}
                    onUpdate={handleAssetUpdated}
                    onDelete={handleAssetDeleted}
                    defaultOpen
                    hideSummary
                    dailyChange={dailyCategoryChanges?.[selectedCategory] || 0}
                  />
                </div>
              )}
            </div>
          </div>
        )}

      {/* =================================================
          ADD ASSET
      ================================================= */}

      <AddAssetDialog
        open={
          addDialogOpen
        }
        onOpenChange={
          setAddDialogOpen
        }
        onCreated={
          handleAssetCreated
        }
        defaultCategory={
          selectedCategory ===
            "other" ||
          selectedCategory ===
            "debts"
            ? selectedCategory
            : "other"
        }
        allowStocks
      />

      {/* Keeps lastUpdated alive without displaying it */}

      {lastUpdated && (
        <span className="hidden">
          {
            lastUpdated.toISOString()
          }
        </span>
      )}
    </div>
  );
}
