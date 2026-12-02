import { useFinancialFastQuery } from "@/hooks/useFinancialFastQuery";

/** Short-lived cache of backend source-account valuations, never wallet-derived. */
export function useBackendFinancialLiveBalances(refreshVersion) {
  const state = useFinancialFastQuery({
    path: "/api/project-tracking/financial-core/home-business",
    maxAgeMs: 10000, intervalMs: 30000, refreshVersion,
    validator: result => result?.sourceOfCalculation === "backend-home-business" &&
      result.live && typeof result.live === "object" &&
      !Array.isArray(result.live) &&
      Object.entries(result.live).every(([key, value]) =>
        (key === "neb" && value === null) ||
        (typeof value === "number" && Number.isFinite(value))),
  });
  return {
    ...state,
    live: state.data?.live || null,
    nebHolding: state.data?.nebHolding ?? null,
    observedMonth: state.data?.month,
  };
}
