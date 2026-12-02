import copy
import unittest

from backend.home_business_snapshot import (
    NEB_HOLDINGS_KEY, home_business_snapshot, current_live_assets, cash_opening,
    financial_statement_openings,
)


class HomeBusinessSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.saved = {
            "monthly_business_changes_v1": {
                "2026-11": {"items": [
                    {"name": "Lulo", "start": 2484.14, "end": 0},
                    {"name": "Cash / Bank", "start": 100, "end": 100},
                    {"name": "BTC", "start": 50},
                ]},
            },
            "financials_journal_v1": [],
            "hardware_payback_devices_v1": [],
            "financials_unetwork_business_phones_v1": [],
            "financials_bank_openings_v1": {"2026-11": 100},
            "yield_project_latest_balance_feed_v1": {
                "receivedAt": "2026-11-15T12:00:00Z",
                "projects": [
                    {"name": "Lulo", "balanceUsd": "1500.639169"},
                    {"name": "Kryptex", "balanceUsd": "200"},
                ],
            },
        }

    def test_lulo_withdrawal_is_not_reintroduced_by_stale_project_feed(self):
        first = home_business_snapshot(self.saved, "2026-11", 50)
        changed = copy.deepcopy(self.saved)
        changed["yield_project_latest_balance_feed_v1"]["projects"][0][
            "balanceUsd"] = "99999"
        second = home_business_snapshot(changed, "2026-11", 50)
        self.assertEqual(first["business"], second["business"])
        self.assertEqual(current_live_assets(self.saved, 50)["lulo"], 0)
        self.assertEqual(first["business"]["bankCashValue"], 100)

    def test_missing_bitcoin_quote_is_not_assumed_to_be_zero(self):
        result = home_business_snapshot(self.saved, "2026-11")
        self.assertTrue(result["business"]["incomplete"])
        self.assertFalse(result["complete"])
        self.assertFalse(result["bitcoinIncluded"])

    def test_neb_uses_current_valuation_and_preserves_unknown_quotes(self):
        saved = {**self.saved, NEB_HOLDINGS_KEY: {"quantity": 15.25}}
        original = home_business_snapshot(self.saved, "2026-11", 50)
        priced = home_business_snapshot(saved, "2026-11", 50, 2.75)
        self.assertEqual(priced["live"]["neb"], 2.75)
        self.assertEqual(priced["business"]["knownSubtotal"],
                         original["business"]["knownSubtotal"] + 2.75)
        unpriced = home_business_snapshot(saved, "2026-11", 50)
        self.assertIsNone(unpriced["live"]["neb"])
        self.assertTrue(unpriced["business"]["incomplete"])

    def test_free_power_month_does_not_post_saved_nominal_cost(self):
        saved = copy.deepcopy(self.saved)
        saved["financials_power_estimates_v1"] = {
            "2026-11": {"cost": 200, "estimated": True},
        }
        with_estimate = home_business_snapshot(saved, "2026-11", 50)
        without_estimate = home_business_snapshot(
            self.saved, "2026-11", 50)
        self.assertEqual(with_estimate["business"],
                         without_estimate["business"])

    def test_bank_carry_forward_preserves_posted_activity(self):
        openings = {"2026-11": 500}
        ledger = [{"date": "2026-11-12", "debitAccount": "equipment",
                   "creditAccount": "cash", "amount": 200}]
        self.assertEqual(cash_opening("2026-12", openings, ledger, []), 300)

    def test_locked_month_missing_asset_remains_unverified(self):
        saved = copy.deepcopy(self.saved)
        saved["financials_month_closes_v1"] = {
            "2026-11": {"rows": [
                {"id": "ledger:cash", "category": "cash", "end": 100},
                {"id": "bitcoin", "category": "digital", "end": None},
                {"id": "payable", "category": "liabilities", "end": 0},
            ]},
        }
        result = home_business_snapshot(saved, "2026-11", 50)
        self.assertEqual(result["source"], "locked-month-rows")
        self.assertFalse(result["complete"])
        self.assertTrue(result["business"]["incomplete"])
        self.assertIsNone(result["business"]["netValue"])

    def test_locked_month_missing_liability_remains_unverified(self):
        saved = copy.deepcopy(self.saved)
        saved["financials_month_closes_v1"] = {
            "2026-11": {"rows": [
                {"id": "ledger:cash", "category": "cash", "end": 100},
                {"id": "payable", "category": "liabilities", "end": None},
            ]},
        }
        result = home_business_snapshot(saved, "2026-11", 50)
        self.assertFalse(result["complete"])
        self.assertTrue(result["business"]["liabilitiesIncomplete"])
        self.assertIsNone(result["business"]["netValue"])

    def test_statement_openings_read_only_and_source_owned(self):
        saved = copy.deepcopy(self.saved)
        saved["financials_bank_openings_v1"] = {"2026-10": 500}
        saved["financials_journal_v1"] = [
            {"id": "withdrawal", "date": "2026-10-09",
             "debitAccount": "equity", "creditAccount": "cash", "amount": 100},
            {"id": "bill", "date": "2026-10-10",
             "debitAccount": "expense", "creditAccount": "payable", "amount": 25},
        ]
        original = copy.deepcopy(saved)
        result = financial_statement_openings(saved, "2026-11")
        self.assertEqual(result["cashOpening"], 400)
        self.assertEqual(result["payableOpening"], 25)
        self.assertEqual(saved, original)

    def test_missing_cash_opening_is_not_invented(self):
        saved = {"financials_journal_v1": [
            {"date": "2026-10-05", "debitAccount": "cash",
             "creditAccount": "equity", "amount": 1000},
        ]}
        result = financial_statement_openings(saved, "2026-11")
        self.assertIsNone(result["cashOpening"])
        self.assertEqual(result["payableOpening"], 0)

    def test_approved_cash_transfer_not_double_counted_against_manual_journal(self):
        saved = {
            "financials_bank_openings_v1": {"2026-10": 500},
            "financials_journal_v1": [
                {"date": "2026-10-15", "debitAccount": "luloCash",
                 "creditAccount": "cash", "amount": 75},
            ],
            "financials_confirmed_movements_v1": {"movement-1": {
                "date": "2026-10-15", "from": "cash", "to": "luloCash",
                "amount": 75,
            }},
        }
        result = financial_statement_openings(saved, "2026-11")
        self.assertEqual(result["cashOpening"], 425)

    def test_source_assets_are_read_only(self):
        original = copy.deepcopy(self.saved)
        home_business_snapshot(self.saved, "2026-11", 100)
        self.assertEqual(self.saved, original)


if __name__ == "__main__":
    unittest.main()
