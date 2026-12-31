"""Server-financial calculation parity and no-silent-invention checks."""
import unittest
from backend.financial_core import (
    compute_profit, classify_cash_flows, split_revenue, equipment_schedule,
    calculate_net_worth, sum_business_rows, evaluate_statement, activity,
    build_statement_rows, auto_income_journal, debit_for_income, trial_balance,
)


class FinancialCoreTests(unittest.TestCase):
    def test_pokeidle_income_is_recognized_without_duplicate_revenue(self):
        month = "2026-12"
        income = {"total": 10.56, "sources": {"PokeIdle": 10.56}}
        result = auto_income_journal(month, income, [], month, "2026-12-31")
        self.assertEqual(result["pendingReviewTotal"], 0)
        self.assertEqual(result["generatedRevenueTotal"], 10.56)
        self.assertEqual(len(result["entries"]), 1)
        entry = result["entries"][0]
        self.assertEqual(entry["id"], "synced-income:2026-12:pokeidle")
        self.assertEqual(entry["lines"], [
            {"account": debit_for_income("pokeidle"), "debit": 10.56, "credit": 0},
            {"account": "revenue", "debit": 0, "credit": 10.56},
        ])
        self.assertEqual(debit_for_income("pokeidle"), "balance:asset:project:pokeidle")
        manual = [{"date": "2026-12-31", "description": "PokeIdle income",
                   "lines": [{"account": "balance:asset:project:pokeidle", "debit": 10.56},
                             {"account": "revenue", "credit": 10.56}]}]
        self.assertEqual(auto_income_journal(month, income, manual, month)["entries"], [])
        unknown = auto_income_journal(month, {"total": 1, "sources": {"Unknown": 1}},
                                      [], month)
        self.assertEqual(unknown["pendingReviewTotal"], 1)

    def test_new_chart_accounts_affect_correct_statements(self):
        def entry(debit, credit, amount):
            return {"lines": [{"account": debit, "debit": amount},
                              {"account": credit, "credit": amount}]}
        ledger = [entry("cash", "interestRevenue", 50),
                  entry("internetExpense", "cash", 10),
                  entry("drawings", "cash", 5),
                  entry("lossDisposal", "equipment:old", 3),
                  entry("suppliesExpense", "cash", 2),
                  entry("expense", "cash", 4)]
        profit = compute_profit(ledger, None)
        self.assertEqual(profit["revenue"], 50)
        self.assertEqual(profit["operating"], 16)
        self.assertEqual(profit["internet"], 10)
        self.assertEqual(profit["disposalLoss"], 3)
        self.assertEqual(profit["profit"], 31)
        self.assertEqual(split_revenue(ledger)["interest"], 50)
        self.assertEqual(classify_cash_flows(ledger)["totals"]["financing"], -5)
        accounts = [{"id": key} for key in ("cash", "interestRevenue", "internetExpense",
                     "drawings", "lossDisposal", "equipment:old", "expense", "suppliesExpense")]
        trial = trial_balance(accounts, ledger)
        self.assertTrue(trial["balanced"])
        self.assertEqual(next(r["debit"] for r in trial["rows"] if r["id"] == "expense"), 6)
        self.assertFalse(any(r["id"] == "suppliesExpense" for r in trial["rows"]))
        self.assertEqual(ledger[4]["lines"][0]["account"], "suppliesExpense")

    def test_interest_manual_post_does_not_duplicate_synced_income(self):
        month = "2026-12"
        manual = [{"date": "2026-12-31", "description": "Loopscale interest",
                   "lines": [{"account": "defi", "debit": 5},
                             {"account": "interestRevenue", "credit": 5}]}]
        result = auto_income_journal(month, {"total": 5, "sources": {"Loopscale": 5}}, manual, month)
        self.assertEqual(result["entries"], [])

    def test_general_investment_is_cash_outflow_not_expense(self):
        entry = {"lines": [{"account": "investments", "debit": 105},
                           {"account": "cash", "credit": 105}]}
        self.assertEqual(compute_profit([entry], None)["profit"], 0)
        self.assertEqual(classify_cash_flows([entry])["totals"]["investing"], -105)

    def test_compound_and_legacy_entries_have_matching_account_effects(self):
        old = {"id": "old", "debitAccount": "cash", "creditAccount": "revenue",
               "amount": 12.5}
        new = {"id": "new", "lines": [
            {"account": "cash", "debit": 12.5, "credit": 0},
            {"account": "revenue", "debit": 0, "credit": 12.5},
        ]}
        for entry in (old, new):
            self.assertEqual(activity([entry], "cash"), 12.5)
            self.assertEqual(compute_profit([entry], None)["revenue"], 12.5)

    def test_transfer_does_not_create_income_or_affect_profit(self):
        transfer = {"id": "transfer", "date": "2026-11-01",
                    "description": "Lulo withdrawal", "lines": [
                        {"account": "cash", "debit": 500},
                        {"account": "luloCash", "credit": 500},
                    ]}
        profit = compute_profit([transfer], None)
        self.assertEqual(profit["revenue"], 0)
        self.assertEqual(profit["profit"], 0)
        self.assertEqual(classify_cash_flows([transfer])["totals"]["transfers"], 500)

    def test_honeygain_spendable_balance_is_not_reduced_by_withdrawals_again(self):
        balance = {"id": "project:honeygain", "name": "Honeygain",
                   "category": "digital", "start": 3.59469, "end": 19.60492}
        entries = [
            {"lines": [{"account": "cash", "debit": 6.50},
                       {"account": "balance:asset:project:honeygain", "credit": 6.50}]},
            {"lines": [{"account": "cash", "debit": 18.50},
                       {"account": "fees", "debit": 0.43},
                       {"account": "balance:asset:project:honeygain", "credit": 18.93}]},
        ]
        rows = build_statement_rows([balance], entries, cash_opening=0)
        self.assertEqual(rows[0]["end"], 19.60492)
        self.assertEqual(rows[0]["start"], 3.59469)
        self.assertEqual(next(r for r in rows if r["id"] == "ledger:cash")["end"], 25)
        self.assertEqual(activity(entries, "fees"), 0.43)
        self.assertIsNone(build_statement_rows([{**balance, "end": None}], entries)[0]["end"])

    def test_income_expense_depreciation_and_saved_expense_overlap(self):
        ledger = [
            {"id": "synced-income:2026-11:kryptex", "date": "2026-11-14",
             "lines": [{"account": "platform:kryptex", "debit": 40},
                       {"account": "revenue", "credit": 40}]},
            {"id": "fee", "date": "2026-11-14", "lines": [
                {"account": "fees", "debit": 1},
                {"account": "cash", "credit": 1},
            ]},
            {"id": "depreciation", "date": "2026-11-14", "lines": [
                {"account": "depreciation", "debit": 3},
                {"account": "accDep", "credit": 3},
            ]},
        ]
        result = evaluate_statement({
            "month": "2026-11", "entries": ledger, "savedExpenses": 5,
            "rows": [{"id": "machine", "category": "equipment", "end": 97}],
            "devices": [{"id": "machine", "cost": 120,
                         "startMonth": "2026-11",
                         "usefulLifeMonths": 60}],
        })
        self.assertEqual(result["profit"]["revenue"], 40)
        self.assertEqual(result["profit"]["expenses"], 6)
        self.assertEqual(result["profit"]["profit"], 31)
        self.assertEqual(result["revenueSources"]["mining"], 40)
        self.assertEqual(result["cashFlow"]["totals"]["operating"], -1)
        self.assertEqual(result["equipmentSchedule"][0]["depreciation"], 2)

    def test_known_missing_business_asset_is_not_fabricated_zero(self):
        report = sum_business_rows([
            {"id": "bank", "name": "Cash / Bank",
             "category": "cash", "end": None},
            {"id": "equipment", "name": "PC",
             "category": "equipment", "end": 500},
        ])
        self.assertTrue(report["incomplete"])
        self.assertIsNone(report["netValue"])
        result = calculate_net_worth([{
            "category": "cash", "manual_value": 100,
        }], report, 200)
        self.assertEqual(result["breakdown"]["crypto"], 200)
        self.assertFalse(result["businessVerified"])

    def test_business_cash_is_included_without_assumed_overlap(self):
        business = sum_business_rows([
            {"id": "ledger:cash", "name": "Cash / Bank",
             "category": "cash", "end": 250},
            {"id": "equipment", "name": "PC",
             "category": "equipment", "end": 500},
            {"id": "loan", "name": "Payable",
             "category": "liabilities", "end": 50},
        ])
        result = calculate_net_worth([
            {"category": "cash", "manual_value": 200},
        ], business, 0)
        self.assertEqual(result["cashOverlapUsd"], 0)
        self.assertEqual(result["breakdown"]["crypto"], 700)
        self.assertEqual(result["total_net_worth"], 900)
        self.assertFalse(result["needsTransferReconciliation"])

    def test_equipment_depreciation_honors_start_and_end_months(self):
        d = {"cost": 120, "startMonth": "2026-05", "usefulLifeMonths": 120}
        self.assertIsNone(equipment_schedule(d, "2026-04"))
        self.assertEqual(equipment_schedule(d, "2026-05")["end"], 119)
        self.assertEqual(equipment_schedule(d, "2026-06")["depreciation"], 1)
        self.assertEqual(equipment_schedule(d, "2036-06")["end"], 0)

    def test_invalid_month_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_statement({"month": "2026-13", "entries": []})


if __name__ == "__main__":
    unittest.main()
