"""Regression coverage for backend-owned daily/weekly/monthly display math."""
from datetime import datetime, timezone
import unittest

from backend.earnings_dashboard import (
    build_backend_earnings_dashboard, compare_monthly_snapshot, provider_entries,
)


class BackendEarningsDashboardTests(unittest.TestCase):
    def test_rental_wallet_payouts_add_only_to_rentals_on_each_date(self):
        today = "2026-12-04"
        trackers = {"Kryptex": {
            "kryptexConfirmedDays": {today: True},
            "kryptexMiningDaily": {today: 3.50},
            "kryptexRentalAttributionDaily": {today: {"rentalUsd": 1.25}},
        }}
        panel = build_backend_earnings_dashboard(
            "2026-12", today, {}, trackers,
            rabid_daily_usd={today: .90},
            rental_neb_daily_usd={"2026-12-03": .40, today: .60},
        )
        self.assertEqual(panel["todaySources"], {"Kryptex": 2.25, "Neb": .90, "Rentals": 1.85})
        self.assertEqual(panel["monthlySources"]["Rentals"], 2.25)
        self.assertEqual(panel["monthTotalUsd"], 5.40)
        self.assertEqual(panel["rentalEarnings"], {
            "today": {"nebUsd": .60, "kryptexPrlUsd": 1.25},
            "month": {"nebUsd": 1.0, "kryptexPrlUsd": 1.25},
        })

    def test_recorded_rabid_earnings_are_used_for_today_and_after_rollover(self):
        today = "2026-12-02"
        records = {
            "2026-12-01": {"sources": {"Neb": .21}},
            today: {"sources": {"Neb": .58, "Salad": .25}},
        }
        rabid = {today: .42}
        panel = build_backend_earnings_dashboard(
            "2026-12", today, records, {}, rabid_daily_usd=rabid)
        self.assertEqual(panel["todaySources"]["Neb"], .42)
        self.assertAlmostEqual(panel["todayTotalUsd"], .67)
        self.assertAlmostEqual(panel["monthTotalUsd"], .88)
        self.assertEqual(panel["days"][0]["sources"]["Neb"], .21)
        self.assertEqual(records[today]["sources"]["Neb"], .58)

        next_day = build_backend_earnings_dashboard(
            "2026-12", "2026-12-03", records, {}, rabid_daily_usd=rabid)
        self.assertNotIn("Neb", next_day["todaySources"])
        self.assertAlmostEqual(next_day["yesterdayTotalUsd"], .67)
        self.assertAlmostEqual(next_day["monthTotalUsd"], .88)

    def test_acurast_opening_contributes_only_on_its_recorded_day(self):
        day = "2026-12-02"
        daily = {day: {"sources": {"Neb": .31}}}
        opening = {"date": day, "amountUsd": .458}
        panel = build_backend_earnings_dashboard(
            "2026-12", day, daily, {}, acurast_opening=opening,
        )
        self.assertEqual(panel["todaySources"], {"Neb": .31, "Acurast": .458})
        self.assertEqual(panel["todayTotalUsd"], .768)

        after_rollover = build_backend_earnings_dashboard(
            "2026-12", "2026-12-03", daily, {}, acurast_opening=opening,
        )
        self.assertNotIn("Acurast", after_rollover["todaySources"])
        self.assertEqual(after_rollover["yesterdayTotalUsd"], .768)
        self.assertEqual(after_rollover["monthTotalUsd"], .768)

    def test_verified_kryptex_correction_does_not_rewrite_legacy_record(self):
        record = {"sources": {"Kryptex": 12.26862279, "Loopscale": .73005606,
                              "Unetwork": .772215}}
        trackers = {"Kryptex": {"kryptexConfirmedDays": {"2026-11-04": True},
                                  "kryptexMiningDaily": {"2026-11-04": 2.790868}}}
        original = str(record)
        row = provider_entries("2026-11-04", record, trackers)
        self.assertAlmostEqual(row["sources"]["Kryptex"], 2.790868)
        self.assertAlmostEqual(row["value"], 4.29313906)
        self.assertIn("Loopscale", row["provisionalSources"])
        self.assertGreater(abs(row["correctedSourcesUsd"]["Kryptex"]), 9)
        self.assertEqual(str(record), original)

    def test_all_rendered_totals_are_derived_from_same_server_daily_rows(self):
        today = "2026-11-14"
        rows = {
            "2026-11-13": {"sources": {"Kryptex": 2.8, "Unetwork": .62}},
            today: {"sources": {"Kryptex": 3.1, "Loopscale": 1.37,
                                "Unetwork": .620796, "RollerCoin": .37592862}},
        }
        trackers = {
            "Kryptex": {"kryptexConfirmedDays": {today: True},
                        "kryptexMiningDaily": {today: 3.43481163}},
            "Unetwork": {"daily": {today: {"usd": .620796, "micros": 620796}}},
            "RollerCoin": {"walletDaily": {today: {"usd": .37592862}}},
        }
        dashboard = build_backend_earnings_dashboard("2026-11", today, rows, trackers)
        current = dashboard["days"][13]
        self.assertAlmostEqual(current["value"], 3.43481163 + 1.37 + .620796 + .37592862)
        self.assertAlmostEqual(dashboard["todayTotalUsd"], current["value"])
        self.assertAlmostEqual(dashboard["weeklyTotalUsd"],
                               dashboard["days"][12]["value"] + current["value"])
        self.assertAlmostEqual(dashboard["monthTotalUsd"],
                               dashboard["days"][12]["value"] + current["value"])
        self.assertEqual(dashboard["days"][14]["value"], None)
        self.assertEqual(dashboard["days"][14]["future"], True)
        self.assertEqual(dashboard["sourceOfCalculation"], "backend-postgres")

    def test_no_legacy_entry_is_not_invented_as_zero(self):
        rows = build_backend_earnings_dashboard(
            "2026-11", "2026-11-14", {}, {})
        self.assertIsNone(rows["todayTotalUsd"])
        self.assertIsNone(rows["days"][12]["value"])
        self.assertEqual(rows["monthTotalUsd"], 0)

    def test_dated_provider_credit_replaces_legacy_without_double_count(self):
        record = {"sources": {"Unetwork": .8, "RollerCoin": .5, "Salad": .3}}
        trackers = {
            "Unetwork": {"daily": {"2026-11-14": {"micros": 620796,"usd":.620796}}},
            "RollerCoin": {"walletDaily": {"2026-11-14": {"usd": .37592862}}},
            "Salad": {"daily": {"2026-11-14": .22}},
        }
        row = provider_entries("2026-11-14", record, trackers)
        self.assertAlmostEqual(row["value"], .620796 + .37592862 + .22)
        self.assertNotIn("Unetwork", row["provisionalSources"])
        self.assertNotIn("RollerCoin", row["provisionalSources"])

    def test_corrected_confirmed_reward_does_not_make_month_unverified(self):
        day = "2026-11-14"
        rows = {day: {"sources": {"Kryptex": 10.0}}}
        trackers = {"Kryptex": {
            "kryptexConfirmedDays": {day: True},
            "kryptexMiningDaily": {day: 3.0},
        }}
        result = build_backend_earnings_dashboard("2026-11", day, rows, trackers)
        self.assertTrue(result["fullyVerified"])
        self.assertEqual(result["reviewDays"][0]["corrections"]["Kryptex"], -7.0)
        self.assertEqual(result["reviewDays"][0]["sources"], [])
        self.assertEqual(result["monthTotalUsd"], 3.0)

    def test_unreconciled_legacy_income_remains_explicit_and_unverified(self):
        day = "2026-11-14"
        rows = {day: {"sources": {"Loopscale": 2.5, "Lulo": 0,
                                 "Kryptex": 5.0}}}
        trackers = {"Kryptex": {
            "kryptexConfirmedDays": {day: True},
            "kryptexMiningDaily": {day: 3.0},
        }}
        result = build_backend_earnings_dashboard("2026-11", day, rows, trackers)
        self.assertFalse(result["fullyVerified"])
        self.assertEqual(result["reviewDays"][0]["sources"], ["Loopscale"])
        self.assertEqual(result["monthTotalUsd"], 5.5)
        self.assertEqual(result["days"][13]["provisionalSources"], ["Loopscale"])

    def test_month_snapshot_disagreement_is_classified_without_mutation(self):
        original = {"total": 75.44, "locked": False,
                    "platforms": [
                        {"platform": "Kryptex", "amount": 41.72},
                        {"platform": "Loopscale", "amount": 12.55},
                        {"platform": "Salad", "amount": 4.24},
                        {"platform": "Unetwork", "amount": 9.79},
                        {"platform": "RollerCoin", "amount": 7.14},
                    ]}
        receipts = {"monthTotalUsd": 82.71,
                    "monthlySources": {
                        "Kryptex": 41.72, "Loopscale": 15.21,
                        "Lulo": 4.62, "Salad": 4.25,
                        "Unetwork": 9.79, "RollerCoin": 7.12,
                    },
                    "days": [{"future": False,
                              "provisionalSources": ["Lulo", "Loopscale"]}]}
        original_before = str(original), str(receipts)
        result = compare_monthly_snapshot(receipts, original)
        self.assertEqual(result["status"], "different-basis")
        self.assertAlmostEqual(result["differenceUsd"], 7.27)
        self.assertEqual(result["providerDifferences"][0]["provider"], "Lulo")
        self.assertTrue(result["providerDifferences"][0]["provisionalDaily"])
        self.assertEqual((str(original), str(receipts)), original_before)

    def test_month_snapshot_flags_critical_confirmed_provider_mismatch(self):
        receipt = {"monthTotalUsd": 3.5, "monthlySources": {"Kryptex": 3.5},
                   "days": [{"future": False, "provisionalSources": []}]}
        book = {"total": 2, "platforms": [{"platform": "Kryptex", "amount": 2}]}
        self.assertEqual(compare_monthly_snapshot(receipt, book)["status"],
                         "needs-review")

    def test_invalid_snapshot_is_not_treated_as_booked_income(self):
        receipt = {"monthTotalUsd": 3, "monthlySources": {"Kryptex": 3},
                   "days": []}
        book = {"total": 500, "platforms": [
            {"platform": "Kryptex", "amount": 3}]}
        result = compare_monthly_snapshot(receipt, book)
        self.assertEqual(result["status"], "invalid-snapshot")
        self.assertNotIn("bookedTotalUsd", result)

    def test_negative_monthly_pnl_is_preserved_for_comparison(self):
        receipt = {"monthTotalUsd": 0, "monthlySources": {}, "days": [
            {"future": False, "provisionalSources": ["Loopscale"]}]}
        book = {"total": -1.5, "platforms": [
            {"platform": "Loopscale", "amount": -1.5}]}
        result = compare_monthly_snapshot(receipt, book)
        self.assertEqual(result["status"], "different-basis")
        self.assertEqual(result["bookedTotalUsd"], -1.5)

    def test_bad_numeric_does_not_become_fake_credit(self):
        row = provider_entries("2026-11-14", {"sources": {"Kryptex": float("nan"),
                                  "Salad": -2, "Loopscale": 1.1}}, {})
        self.assertEqual(row["value"], 1.1)
        self.assertEqual(row["sources"], {"Loopscale": 1.1})


class LifetimeEarnedTests(unittest.TestCase):
    def test_booked_months_count_once_including_owner_confirmed_lulo_loopscale(self):
        from backend.lifetime_income import lifetime_earned_from_snapshots
        entries = {
            "2026-09": {"monthKey": "2026-09", "total": 10,
                        "platforms": [{"platform": "Kryptex", "amount": 10}]},
            "2026-10": {"monthKey": "2026-10", "total": 9,
                        "platforms": [{"platform": "Loopscale", "amount": 12},
                                      {"platform": "Lulo", "amount": -3}]},
            "2026-11": {"monthKey": "2026-11", "total": 19.83,
                        "platforms": [{"platform": "Loopscale", "amount": 15.21},
                                      {"platform": "Lulo", "amount": 4.62}]},
        }
        source = str(entries)
        result = lifetime_earned_from_snapshots(entries, "2026-11")
        self.assertAlmostEqual(result["totalUsd"], 38.83)
        self.assertEqual(result["source"], "booked-provider-monthly-ledger")
        self.assertEqual(str(entries), source)
        # Missing months or corrupt snapshots must never be presented as zero.
        self.assertIsNone(lifetime_earned_from_snapshots(
            {k: v for k, v in entries.items() if k != "2026-10"}, "2026-11"))
        corrupt = {**entries, "2026-11": {**entries["2026-11"], "total": 30}}
        self.assertIsNone(lifetime_earned_from_snapshots(corrupt, "2026-11"))
        self.assertIsNone(lifetime_earned_from_snapshots({}, "2026-11"))


if __name__ == "__main__":
    unittest.main()
