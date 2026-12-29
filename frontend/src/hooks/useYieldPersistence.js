import { useEffect } from "react";
import {
  saveLoopscaleHistory,
  saveLuloMonthlyBaselines,
  saveMonthlyBackfills,
  savePositions,
  saveProjectLogos,
  saveSaladTracker,
  saveUnetworkTracker,
} from "@/lib/yieldFarmingAccounting";

export function useYieldPersistence({
  manualPositions,
  projectLogos,
  monthlyBackfills,
  luloMonthlyBaselines,
  loopscaleHistory,
  saladTracker,
  unetworkTracker,
}) {
  useEffect(() => savePositions(manualPositions), [manualPositions]);
  useEffect(() => saveProjectLogos(projectLogos), [projectLogos]);
  useEffect(() => saveMonthlyBackfills(monthlyBackfills), [monthlyBackfills]);
  useEffect(() => saveLuloMonthlyBaselines(luloMonthlyBaselines), [luloMonthlyBaselines]);
  useEffect(() => saveLoopscaleHistory(loopscaleHistory), [loopscaleHistory]);
  useEffect(() => saveSaladTracker(saladTracker), [saladTracker]);
  useEffect(() => saveUnetworkTracker(unetworkTracker), [unetworkTracker]);
}
