"""Backfilled reward days cannot be credited before the 5080 started."""
import copy
import unittest

from backend.hardware_payback_lifetime import build_lifetime_hardware_payback


def input_rows():
    devices = [
        {"id":"2080","name":"RTX 2080 PC","cost":500,
         "startMonth":"2026-11","earningsStartDay":"2026-11-01",
         "sources":["Kryptex"],
         "checkpoint":{"month":"2026-11","baseline":0,"carried":0}},
        {"id":"5080","name":"RTX 5080","cost":1250,
         "startMonth":"2026-11","earningsStartDay":"2026-11-13",
         "sources":["Kryptex","Salad"],
         "checkpoint":{"month":"2026-11","baseline":21.04920985714286,
                       "carried":0.02737899999999982}},
    ]
    history = {
        "2026-11-01":{"sources":{"Kryptex":34.25480378}},
        "2026-11-13":{"sources":{"Kryptex":2.96635159,"Salad":.02737941}},
        "2026-11-14":{"sources":{"Kryptex":4.19122475,"Salad":.00046496}},
    }
    k = {
        "kryptexConfirmedDays":{"2026-11-01":True,"2026-11-13":True,
                                "2026-11-14":True},
        "kryptexMiningDaily":{"2026-11-01":34.25480378,
                              "2026-11-13":2.96635159,"2026-11-14":4.19122475},
    }
    return devices, history, {"Kryptex":k}


class HardwarePaybackLifetimeTests(unittest.TestCase):
    def test_5080_excludes_all_prior_kryptex_even_if_checkpoint_wrong(self):
        devices,history,trackers=input_rows()
        original=copy.deepcopy((devices,history,trackers))
        result=build_lifetime_hardware_payback(devices,history,trackers,"2026-11-14")
        rows={r["id"]:r for r in result["devices"]}
        self.assertAlmostEqual(rows["5080"]["observedCreditUsd"],7.18542071)
        self.assertAlmostEqual(rows["5080"]["observedRemainingUsd"],1242.81457929)
        self.assertTrue(0 < rows["5080"]["observedProgressPct"] < 1)
        self.assertAlmostEqual(result["sumDeviceCashCostUsd"],1750)
        self.assertAlmostEqual(result["sumObservedRemainingUsd"],
                               1750-result["sumObservedDeviceCreditsUsd"])
        self.assertAlmostEqual(rows["5080"]["verifiedRewardSubtotalUsd"],7.18495575)
        self.assertAlmostEqual(rows["5080"]["provisionalRewardSubtotalUsd"],.00046496)
        self.assertIsNone(rows["5080"]["verifiedRecoveryUsd"])
        self.assertTrue(rows["5080"]["checkpointBaselineUnderstatesPriorRewards"])
        self.assertAlmostEqual(rows["5080"]["confirmedBeforeEarningsStartUsd"],34.25480378)
        self.assertAlmostEqual(result["repeatedDeviceCreditsUsd"],7.15757634)
        self.assertFalse(result["complete"])
        self.assertTrue(result["mathReconciles"])
        self.assertEqual((devices,history,trackers),original)

    def test_honeygain_daily_growth_is_counted_once_and_not_wallet_balance(self):
        devices = [{"id": "laptop", "cost": 20, "startMonth": "2026-11",
                    "earningsStartDay": "2026-11-28",
                    "sources": ["Honeygain", "Bixberry"]}]
        history = {"2026-11-29": {"sources": {"Honeygain": 100}}}
        trackers = {
            "Honeygain": {"dailyHistory": {
                "2026-11-27": {"firstCredits": 0, "lastCredits": 50000},
                "2026-11-29": {"firstCredits": 1000, "lastCredits": 7000},
                "2026-11-30": {"firstCredits": 7000, "lastCredits": 5000},
                "2026-12-01": {"firstCredits": 5000, "lastCredits": 13000},
                "2026-12-02": {"firstCredits": -1, "lastCredits": 8000},
            }, "latest": {"balanceUsd": 200}},
            "Bixberry": {"daily": {"2026-11-29": 7, "2026-12-01": 1}},
        }
        before = copy.deepcopy((devices, history, trackers))
        result = build_lifetime_hardware_payback(
            devices, history, trackers, "2026-12-02")
        row = result["devices"][0]
        self.assertEqual(row["observedCreditUsd"], 22)
        self.assertEqual(row["observedProgressPct"], 100)
        self.assertEqual(row["observedRemainingUsd"], 0)
        self.assertFalse(row["complete"])
        self.assertEqual(row["missingSourceDayCount"], 5)
        self.assertEqual(row["verifiedRewardSubtotalUsd"], 0)
        self.assertEqual((devices, history, trackers), before)

    def test_missing_day_is_not_implicit_zero_or_certified(self):
        devices,history,trackers=input_rows()
        devices=[devices[0]]
        outcome=build_lifetime_hardware_payback(devices,history,trackers,"2026-11-14")
        self.assertFalse(outcome["devices"][0]["complete"])
        self.assertEqual(outcome["devices"][0]["missingSourceDayCount"],11)
        self.assertIsNone(outcome["devices"][0]["verifiedRecoveryUsd"])

    def test_full_coverage_can_certify_one_machine_without_any_price_quote(self):
        devices,history,trackers=input_rows()
        devices=[devices[0]]
        for i in range(2,13):
            d=f"2026-11-{i:02d}"
            trackers["Kryptex"]["kryptexMiningDaily"][d]=0
            trackers["Kryptex"]["kryptexConfirmedDays"][d]=True
        result=build_lifetime_hardware_payback(devices,history,trackers,"2026-11-14")
        self.assertTrue(result["complete"])
        self.assertAlmostEqual(result["devices"][0]["verifiedRecoveryUsd"],41.41238012)
        self.assertAlmostEqual(result["selectedSourceRevenueUsd"] if "selectedSourceRevenueUsd" in result else result["observedSelectedSourceRevenueUsd"],41.41238012)
        self.assertEqual(result["devices"][0]["paidMiningPowerUsd"],0)

    def test_invalid_or_future_earnings_start_never_invents_money(self):
        devices,history,trackers=input_rows()
        devices[1]["earningsStartDay"]="2026-12-01"
        result=build_lifetime_hardware_payback(devices,history,trackers,"2026-11-14")
        row=next(x for x in result["devices"] if x["id"]=="5080")
        self.assertIsNone(row["verifiedRecoveryUsd"])
        self.assertFalse(row["complete"])

    def test_duplicate_aliases_and_device_ids_cannot_add_fake_rewards(self):
        devices,history,trackers=input_rows()
        devices.append(copy.deepcopy(devices[0]))
        devices[1]["sources"]=["Kryptex","Kryptex","Salad","Salad"]
        result=build_lifetime_hardware_payback(devices,history,trackers,"2026-11-14")
        self.assertIn("duplicate-device-id:2080",result["reviewFlags"])
        self.assertTrue(result["mathReconciles"])

    def test_estimated_payback_from_seven_completed_days_and_not_today(self):
        devices, history, trackers = input_rows()
        devices = [devices[0]]
        # Seven completed, confirmed reward days are the forecast basis.
        for day in range(8, 15):
            key = f"2026-11-{day:02d}"
            trackers["Kryptex"]["kryptexConfirmedDays"][key] = True
            trackers["Kryptex"]["kryptexMiningDaily"][key] = 5.0
        trackers["Kryptex"]["kryptexConfirmedDays"]["2026-11-15"] = True
        trackers["Kryptex"]["kryptexMiningDaily"]["2026-11-15"] = 300.0
        result = build_lifetime_hardware_payback(
            devices, history, trackers, "2026-11-15")
        row = result["devices"][0]
        self.assertEqual(row["forecastBasis"], "trailing-seven-completed-days")
        self.assertEqual(row["estimatedDailyCreditUsd"], 5.0)
        self.assertEqual(row["estimatedDaysRemaining"],
                         __import__("math").ceil(row["observedRemainingUsd"] / 5))
        self.assertIsNotNone(row["estimatedPaybackDate"])
        self.assertTrue(row["forecastPartial"])  # No fresh machine telemetry.
        self.assertIsNone(row["forecastLiveKryptexDailyUsd"])

    def test_blend_kryptex_and_salad_without_mutating_earned_credit(self):
        devices, history, trackers = input_rows()
        before = copy.deepcopy((devices, history, trackers))
        for i in range(8, 15):
            day = f"2026-11-{i:02d}"
            trackers["Kryptex"]["kryptexConfirmedDays"][day] = True
            trackers["Kryptex"]["kryptexMiningDaily"][day] = 3.0
            history[day] = {"sources": {"Salad": 0.70}}
        before = copy.deepcopy((devices, history, trackers))
        blended = build_lifetime_hardware_payback(
            devices, history, trackers, "2026-11-15",
            current_kryptex_daily=7.0)
        original = build_lifetime_hardware_payback(
            devices, history, trackers, "2026-11-15")
        rows = {r["id"]: r for r in blended["devices"]}
        self.assertEqual(rows["2080"]["forecastBasis"],
                         "blend-70pct-7day-30pct-live-kryptex")
        self.assertAlmostEqual(rows["2080"]["estimatedDailyCreditUsd"], 4.2)
        self.assertAlmostEqual(rows["5080"]["forecastOtherDailyUsd"], .7)
        self.assertAlmostEqual(rows["5080"]["estimatedDailyCreditUsd"], 4.9)
        self.assertAlmostEqual(rows["2080"]["forecastLiveKryptexDailyUsd"], 7)
        for key in rows:
            previous = next(r for r in original["devices"] if r["id"] == key)
            self.assertEqual(rows[key]["observedCreditUsd"], previous["observedCreditUsd"])
            self.assertEqual(rows[key]["observedRemainingUsd"], previous["observedRemainingUsd"])
            self.assertEqual(rows[key]["observedProgressPct"], previous["observedProgressPct"])
        self.assertTrue(blended["mathReconciles"])
        self.assertEqual((devices, history, trackers), before)

    def test_missing_or_invalid_live_rate_uses_history_not_fake_zero(self):
        devices, history, trackers = input_rows()
        for i in range(8, 15):
            day = f"2026-11-{i:02d}"
            trackers["Kryptex"]["kryptexConfirmedDays"][day] = True
            trackers["Kryptex"]["kryptexMiningDaily"][day] = 3.0
        for candidate in (None, -7, float("nan"), "invalid"):
            result = build_lifetime_hardware_payback(
                devices, history, trackers, "2026-11-15",
                current_kryptex_daily=candidate)
            row = next(x for x in result["devices"] if x["id"] == "2080")
            self.assertAlmostEqual(row["estimatedDailyCreditUsd"], 3.0)
            self.assertEqual(row["forecastBasis"], "trailing-seven-completed-days")
            self.assertTrue(row["forecastPartial"])

    def test_partial_provider_history_is_labeled_provisional(self):
        devices, history, trackers = input_rows()
        for day in range(8, 15):
            key = f"2026-11-{day:02d}"
            trackers["Kryptex"]["kryptexConfirmedDays"][key] = True
            trackers["Kryptex"]["kryptexMiningDaily"][key] = 3.0
        row = next(r for r in build_lifetime_hardware_payback(
            devices, history, trackers, "2026-11-15")["devices"]
            if r["id"] == "5080")
        self.assertTrue(row["forecastPartial"])
        self.assertIsNotNone(row["estimatedPaybackDate"])
        self.assertEqual(row["forecastProviderCoverage"]["kryptex"], 7)
        self.assertEqual(row["forecastProviderCoverage"]["salad"], 2)

    def test_missing_recent_history_does_not_make_up_payback_date(self):
        devices, history, trackers = input_rows()
        result = build_lifetime_hardware_payback(
            [devices[0]], history, trackers, "2026-11-14")
        row = result["devices"][0]
        self.assertIsNone(row["estimatedPaybackDate"])
        self.assertEqual(row["forecastBasis"], "insufficient-history")

    def test_source_switch_never_reassigns_old_kryptex_to_new_provider(self):
        devices, history, trackers = input_rows()
        devices[1]["sources"] = ["Salad"]
        devices[1]["source"] = "Salad"
        devices[1]["sourceSegments"] = [
            {"startDay": "2026-11-13", "endDay": "2026-11-14",
             "sources": ["kryptex", "salad"]},
            {"startDay": "2026-11-15", "sources": ["salad"]},
        ]
        history["2026-11-15"] = {"sources": {"Kryptex": 99.0, "Salad": 1.0}}
        trackers["Kryptex"]["kryptexConfirmedDays"]["2026-11-15"] = True
        trackers["Kryptex"]["kryptexMiningDaily"]["2026-11-15"] = 99.0
        before = copy.deepcopy((devices, history, trackers))
        result = build_lifetime_hardware_payback(
            devices, history, trackers, "2026-11-15")
        row = next(item for item in result["devices"] if item["id"] == "5080")
        self.assertTrue(row["datedSourceSegmentsApplied"])
        self.assertEqual(row["sourceSwitchEffectiveDay"], "2026-11-15")
        self.assertAlmostEqual(row["observedCreditUsd"], 8.18542071)
        self.assertAlmostEqual(result["repeatedDeviceCreditsUsd"], 7.15757634)
        self.assertFalse(row["checkpointAppliedToRevenue"])
        self.assertTrue(result["mathReconciles"])
        self.assertEqual((devices, history, trackers), before)

    def test_future_source_switch_preserves_current_day_credit(self):
        devices, history, trackers = input_rows()
        original = build_lifetime_hardware_payback(
            devices, history, trackers, "2026-11-14")
        devices[1]["sources"] = ["Salad"]
        devices[1]["sourceSegments"] = [
            {"startDay": "2026-11-13", "endDay": "2026-11-14",
             "sources": ["kryptex", "salad"]},
            {"startDay": "2026-11-15", "sources": ["salad"]},
        ]
        switched = build_lifetime_hardware_payback(
            devices, history, trackers, "2026-11-14")
        original_row = next(row for row in original["devices"] if row["id"] == "5080")
        switched_row = next(row for row in switched["devices"] if row["id"] == "5080")
        self.assertAlmostEqual(original_row["observedCreditUsd"],
                               switched_row["observedCreditUsd"])
        self.assertTrue(switched_row["datedSourceSegmentsApplied"])

    def test_overlapping_or_forged_source_periods_fail_closed(self):
        devices, history, trackers = input_rows()
        devices[1]["sources"] = ["Salad"]
        devices[1]["sourceSegments"] = [
            {"startDay": "2026-11-13", "endDay": "2026-11-15",
             "sources": ["kryptex", "salad"]},
            {"startDay": "2026-11-15", "sources": ["salad"]},
        ]
        result = build_lifetime_hardware_payback(
            devices, history, trackers, "2026-11-15")
        row = next(item for item in result["devices"] if item["id"] == "5080")
        self.assertFalse(row["complete"])
        self.assertIsNone(row["observedCreditUsd"])
        self.assertIn("invalid-dated-source-assignments", row["reasons"])

    def test_daily_earnings_not_affected_by_market_quote_repricing(self):
        devices,history,trackers=input_rows()
        first=build_lifetime_hardware_payback(devices,history,trackers,"2026-11-14")
        history["2026-11-13"]["btcUsdPrice"]=65000
        history["2026-11-14"]["btcUsdPrice"]=81180
        later=build_lifetime_hardware_payback(devices,history,trackers,"2026-11-14")
        self.assertEqual(first["sumObservedDeviceCreditsUsd"],later["sumObservedDeviceCreditsUsd"])


if __name__=="__main__":
    unittest.main()
