"""Kryptex daily satoshi evidence and missing-conversion safeguards."""
import unittest
from datetime import datetime, timezone

from backend.kryptex_earnings_audit import (
    audit_kryptex_days,
    reconcile_kryptex_rewards,
    recognize_mined_satoshi_increment,
)
from backend.earnings_dashboard import provider_entries


class KryptexRewardAuditTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 14, 21, 0, tzinfo=timezone.utc)

    def test_rental_only_worker_capture_reclassifies_the_same_dated_total(self):
        day = "2026-11-13"
        worker_chart = {"workers": {"Rentals": {"daily_sats": {day: 2500}}}}
        pending = reconcile_kryptex_rewards({}, {"worker_chart": worker_chart}, self.now)
        self.assertEqual(pending["kryptexRentalAttributionDaily"], {})
        tracker = reconcile_kryptex_rewards(pending, {
            "daily_sats": {day: 10000},
            "daily_usd": {day: 8.0},
        }, self.now)
        self.assertEqual(tracker["kryptexMiningDaily"][day], 8.0)
        row = provider_entries(day, {}, {"Kryptex": tracker}, rental_neb_usd=0.5)
        self.assertEqual(row["sources"], {"Kryptex": 6.0, "Rentals": 2.5})
        self.assertEqual(row["value"], 8.5)
        replay = reconcile_kryptex_rewards(tracker, {"worker_chart": worker_chart}, self.now)
        self.assertEqual(replay["kryptexRentalAttributionDaily"],
                         tracker["kryptexRentalAttributionDaily"])

    def test_worker_capture_exceeding_account_income_does_not_move_earnings(self):
        day = "2026-11-13"
        tracker = reconcile_kryptex_rewards({}, {
            "daily_sats": {day: 10000},
            "daily_usd": {day: 8.0},
            "worker_chart": {"workers": {"Rentals": {"daily_sats": {day: 12000}}}},
        }, self.now)
        self.assertEqual(tracker["kryptexRentalAttributionDaily"], {})

    def test_falling_btc_usd_cannot_reduce_earnings_or_lifetime(self):
        old = {
            "kryptexMiningDaily": {"2026-11-13": 4.25},
            "kryptexConfirmedDays": {"2026-11-13": True},
            "monthlyEarnings": {"2026-11": 4.25},
            "lifetimeEarnedUsd": 100,
            "currentBalance": 280,
        }
        next_tracker = reconcile_kryptex_rewards(
            old, {"daily_usd": {"2026-11-13": 3.25},
                  "daily_sats": {"2026-11-13": 4796.38}}, self.now
        )
        self.assertEqual(next_tracker["kryptexMiningDaily"]["2026-11-13"], 4.25)
        self.assertEqual(next_tracker["kryptexMiningSatsDaily"]["2026-11-13"], 4796.38)
        self.assertEqual(next_tracker["monthlyEarnings"]["2026-11"], 4.25)
        self.assertEqual(next_tracker["lifetimeEarnedUsd"], 100)
        self.assertEqual(old["currentBalance"], 280)

    def test_sats_without_valid_usd_are_persisted_and_flagged(self):
        tracker = reconcile_kryptex_rewards(
            {}, {"daily_sats": {"2026-11-12": 1400.5},
                 "daily_usd": {"2026-11-12": 0}}, self.now
        )
        self.assertNotIn("2026-11-12", tracker["kryptexConfirmedDays"])
        self.assertEqual(tracker["kryptexPendingEarningsDays"], ["2026-11-12"])
        report = audit_kryptex_days(tracker, "2026-11-12", "2026-11-14")
        self.assertEqual(report[0]["status"], "needs-review")
        self.assertEqual(report[1]["status"], "no-evidence")

        corrected = reconcile_kryptex_rewards(
            tracker, {"daily_usd": {"2026-11-12": 1.25}}, self.now
        )
        self.assertEqual(corrected["kryptexPendingEarningsDays"], [])
        self.assertEqual(corrected["kryptexMiningDaily"]["2026-11-12"], 1.25)

    def test_later_satoshi_snapshot_can_be_lower_without_erasing_previous(self):
        first = reconcile_kryptex_rewards(
            {}, {"daily_sats": {"2026-11-11": 5000},
                 "daily_usd": {"2026-11-11": 3.9}}, self.now
        )
        second = reconcile_kryptex_rewards(
            first, {"daily_sats": {"2026-11-11": 900},
                    "daily_usd": {"2026-11-11": 2.4}}, self.now
        )
        self.assertEqual(second["kryptexMiningSatsDaily"]["2026-11-11"], 5000)
        self.assertEqual(second["kryptexMiningDaily"]["2026-11-11"], 3.9)
        self.assertEqual(second["kryptexPendingEarningsDays"], [])

    def test_future_or_invalid_readings_are_discarded(self):
        result = reconcile_kryptex_rewards(
            {}, {"daily_usd": {"2026-11-20": 20, "2026-11-13": -4},
                 "daily_sats": {"2026-11-20": 7000, "2026-11-12": 1300}},
            self.now
        )
        self.assertNotIn("2026-11-20", result["kryptexMiningDaily"])
        self.assertNotIn("2026-11-20", result["kryptexMiningSatsDaily"])
        self.assertEqual(result["kryptexPendingEarningsDays"], ["2026-11-12"])

    def test_btc_price_rise_without_new_satoshis_does_not_create_mining_income(self):
        before = {
            "kryptexMiningDaily": {"2026-11-13": 4.0},
            "kryptexConfirmedDays": {"2026-11-13": True},
            "kryptexMiningSatsDaily": {"2026-11-13": 5000},
            "monthlyEarnings": {"2026-11": 4.0},
            "lifetimeEarnedUsd": 100.0,
        }
        after = reconcile_kryptex_rewards(
            before,
            {"daily_sats": {"2026-11-13": 5000},
             "daily_usd": {"2026-11-13": 8.0}},
            self.now,
        )
        self.assertEqual(after["kryptexMiningDaily"]["2026-11-13"], 4.0)
        self.assertEqual(after["monthlyEarnings"]["2026-11"], 4.0)
        self.assertEqual(after["lifetimeEarnedUsd"], 100.0)

    def test_new_satoshis_credit_only_newly_mined_portion(self):
        # Earlier 5000 sats at $4; now 5500 sats worth $8.80 at a
        # doubled BTC price. Only the new 500 sats create $0.80 income.
        after = recognize_mined_satoshi_increment(4.0, 5000, 5500, 8.8)
        self.assertAlmostEqual(after, 4.8, places=7)

        tracker = {
            "kryptexMiningDaily": {"2026-11-13": 4.0},
            "kryptexConfirmedDays": {"2026-11-13": True},
            "kryptexMiningSatsDaily": {"2026-11-13": 5000},
            "monthlyEarnings": {"2026-11": 4.0},
            "lifetimeEarnedUsd": 100.0,
        }
        result = reconcile_kryptex_rewards(
            tracker,
            {"daily_sats": {"2026-11-13": 5500},
             "daily_usd": {"2026-11-13": 8.8}},
            self.now,
        )
        self.assertEqual(result["kryptexMiningDaily"]["2026-11-13"], 4.8)
        self.assertEqual(result["kryptexMiningSatsDaily"]["2026-11-13"], 5500)
        self.assertEqual(result["lifetimeEarnedUsd"], 100.8)


    def test_sats_arriving_before_usd_are_credited_when_conversion_arrives(self):
        original = {
            "kryptexMiningDaily": {"2026-11-13": 4.0},
            "kryptexConfirmedDays": {"2026-11-13": True},
            "kryptexMiningSatsDaily": {"2026-11-13": 5000},
            "kryptexIncomeCreditedSatsDaily": {"2026-11-13": 5000},
            "monthlyEarnings": {"2026-11": 4.0},
            "lifetimeEarnedUsd": 100.0,
        }
        first = reconcile_kryptex_rewards(
            original, {"daily_sats": {"2026-11-13": 5500}}, self.now
        )
        self.assertEqual(first["kryptexMiningDaily"]["2026-11-13"], 4.0)
        self.assertEqual(first["kryptexIncomeCreditedSatsDaily"]["2026-11-13"], 5000)
        self.assertIn("2026-11-13", first["kryptexPendingEarningsDays"])
        self.assertEqual(
            audit_kryptex_days(first, "2026-11-13", "2026-11-13")[0]["status"],
            "needs-review",
        )

        second = reconcile_kryptex_rewards(
            first, {"daily_sats": {"2026-11-13": 5500},
                    "daily_usd": {"2026-11-13": 8.8}}, self.now
        )
        self.assertEqual(second["kryptexMiningDaily"]["2026-11-13"], 4.8)
        self.assertEqual(second["kryptexIncomeCreditedSatsDaily"]["2026-11-13"], 5500)
        self.assertEqual(second["kryptexPendingEarningsDays"], [])
        self.assertEqual(second["lifetimeEarnedUsd"], 100.8)


    def test_legacy_confirmed_usd_without_sats_cannot_be_repriced(self):
        self.assertEqual(
            recognize_mined_satoshi_increment(4.0, None, 5000, 8.0), 4.0
        )
        initial = {
            "kryptexMiningDaily": {"2026-11-12": 4.0},
            "kryptexConfirmedDays": {"2026-11-12": True},
            "monthlyEarnings": {"2026-11": 4.0},
            "lifetimeEarnedUsd": 100.0,
        }
        baseline = reconcile_kryptex_rewards(initial, {
            "daily_sats": {"2026-11-12": 5000},
            "daily_usd": {"2026-11-12": 8.0},
        }, self.now)
        self.assertEqual(baseline["kryptexMiningDaily"]["2026-11-12"], 4.0)
        self.assertEqual(
            baseline["kryptexIncomeCreditedSatsDaily"]["2026-11-12"], 5000
        )
        earned = reconcile_kryptex_rewards(baseline, {
            "daily_sats": {"2026-11-12": 5500},
            "daily_usd": {"2026-11-12": 8.8},
        }, self.now)
        self.assertEqual(earned["kryptexMiningDaily"]["2026-11-12"], 4.8)



    def test_repeated_chart_observation_does_not_double_count_income(self):
        first = reconcile_kryptex_rewards(
            {"lifetimeEarnedUsd": 0},
            {"daily_sats": {"2026-11-13": 5000},
             "daily_usd": {"2026-11-13": 4.0}},
            self.now,
        )
        repeated = reconcile_kryptex_rewards(
            first,
            {"daily_sats": {"2026-11-13": 5000},
             "daily_usd": {"2026-11-13": 4.0}},
            self.now,
        )
        self.assertEqual(repeated["kryptexMiningDaily"]["2026-11-13"], 4.0)
        self.assertEqual(repeated["monthlyEarnings"]["2026-11"], 4.0)
        self.assertEqual(repeated["lifetimeEarnedUsd"], 4.0)
        self.assertEqual(repeated["kryptexPendingEarningsDays"], [])

    def test_two_days_reconcile_without_double_counting_month(self):
        first = reconcile_kryptex_rewards(
            {},
            {"daily_sats": {"2026-11-12": 1000, "2026-11-13": 2000},
             "daily_usd": {"2026-11-12": 1.0, "2026-11-13": 2.0}},
            self.now,
        )
        repeated = reconcile_kryptex_rewards(
            first,
            {"daily_sats": {"2026-11-12": 1000, "2026-11-13": 2000},
             "daily_usd": {"2026-11-12": 1.0, "2026-11-13": 2.0}},
            self.now,
        )
        self.assertEqual(repeated["monthlyEarnings"]["2026-11"], 3.0)
        self.assertEqual(repeated["lifetimeEarnedUsd"], 3.0)


if __name__ == "__main__":
    unittest.main()
