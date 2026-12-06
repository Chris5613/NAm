"""Parity fixtures for new server accounting projections."""
import unittest

from backend.financial_core import (
    auto_income_journal, build_statement_rows, project_break_even,
    project_automatic_expenses, split_revenue, trial_balance,
    balance_sheet_totals, evaluate_statement,
)
from backend.income_history_core import (
    reconcile_lulo_months, historical_income, legacy_months,
)
from backend.lifetime_income import (
    lifetime_earned_from_snapshots, chart_history_with_booked_months,
    lifetime_earned_from_history, reconcile_rollercoin_lifetime_display,
)


class BackendAccountingMigrationTests(unittest.TestCase):
    def test_rollercoin_historical_lifetime_bridge_matches_break_even(self):
        history = {"months": [
            {"monthKey": "2026-06", "total": 40,
             "sources": {"RollerCoin": 40}},
            {"monthKey": "2026-11", "total": 60,
             "sources": {"RollerCoin": 60}},
        ], "annualUndated": []}
        bridged = reconcile_rollercoin_lifetime_display(history, 172.40)
        self.assertAlmostEqual(
            bridged["annualReconciliations"][0]["sources"]["RollerCoin"], 72.40)
        self.assertAlmostEqual(lifetime_earned_from_history(
            bridged, "2026-11")["totalUsd"], 172.40)
        self.assertNotIn("annualReconciliations", history)
        self.assertEqual(history["months"][0]["total"], 40)
        self.assertEqual(reconcile_rollercoin_lifetime_display(
            history, 90)["annualReconciliations"], [])

    def test_lifetime_includes_2025_early_2026_and_recent_booked_earnings(self):
        history = {"months": [
            {"monthKey": "2025-06", "total": 20, "sources": {"Mining": 20}},
            {"monthKey": "2026-05", "total": 12, "sources": {"Clore AI": 12}},
            {"monthKey": "2026-09", "total": 330, "sources": {"Kryptex": 330}},
            {"monthKey": "2026-10", "total": 202, "sources": {"Salad": 202}},
            {"monthKey": "2026-11", "total": 178, "sources": {"Unetwork": 178}},
        ], "annualUndated": []}
        result = lifetime_earned_from_history(history, "2026-11")
        self.assertEqual(result["totalUsd"], 742)
        self.assertEqual(result["fromMonth"], "2025-06")
        self.assertEqual(result["source"], "recorded-income-history-v1")

    def test_2025_annual_only_is_counted_once_without_month_fabrication(self):
        history = {"months": [
            {"monthKey": "2025-03", "total": 10, "sources": {"Mining": 10}},
            {"monthKey": "2026-11", "total": 5, "sources": {"Kryptex": 5}},
        ], "annualUndated": [{"year": "2025", "sources": {
            "Mining": 200, "Unrelated passive income": 40}, "total": 240}]}
        result = lifetime_earned_from_history(history, "2026-11")
        self.assertEqual(result["totalUsd"], 55)
        self.assertEqual(result["fromMonth"], "2025-01")

    def test_lifetime_fails_closed_on_inconsistent_source_subtotal(self):
        history = {"months": [
            {"monthKey": "2026-11", "total": 100, "sources": {"Kryptex": 50}},
        ]}
        self.assertIsNone(lifetime_earned_from_history(history, "2026-11"))

    def test_annual_chart_matches_booked_lifetime_without_double_counting_legacy(self):
        snapshots = {
            "2026-09": {"monthKey": "2026-09", "total": 330.062266,
                        "platforms": [{"platform": "Kryptex", "amount": 330.062266}]},
            "2026-10": {"monthKey": "2026-10", "total": 202.769111,
                        "platforms": [{"platform": "Salad", "amount": 202.769111}]},
            "2026-11": {"monthKey": "2026-11", "total": 177.309143,
                        "platforms": [{"platform": "Unetwork", "amount": 177.309143}]},
        }
        history = {"sourceOfCalculation": "backend-persisted-income-history",
                   "months": [
                       {"monthKey": "2025-12", "total": 8, "sources": {"Legacy": 8}},
                       {"monthKey": "2026-09", "total": 310,
                        "sources": {"Kryptex": 310}},
                       {"monthKey": "2026-10", "total": 220,
                        "sources": {"Salad": 220}},
                       {"monthKey": "2026-11", "total": 130,
                        "sources": {"Unetwork": 130}},
                   ]}
        aligned = chart_history_with_booked_months(history, snapshots, "2026-11")
        current = [row for row in aligned["months"] if row["monthKey"].startswith("2026-")]
        self.assertAlmostEqual(sum(row["total"] for row in current),
                               lifetime_earned_from_snapshots(snapshots, "2026-11")["totalUsd"], 5)
        self.assertEqual(aligned["months"][0]["total"], 8)
        self.assertEqual(history["months"][1]["total"], 310)
        self.assertEqual(aligned["months"][-1]["sources"]["Unetwork"], 177.309143)

    def test_booked_provider_reconciliation_keeps_distinct_legacy_earnings(self):
        snapshots = {
            "2026-09": {"total": 100, "platforms": [
                {"platform": "Kryptex", "amount": 100}]},
            "2026-10": {"total": 20, "platforms": [
                {"platform": "Kryptex", "amount": 20}]},
            "2026-11": {"total": 10, "platforms": [
                {"platform": "Kryptex", "amount": 10}]},
        }
        history = {"months": [{"monthKey": "2026-09",
                              "sources": {"Kryptex": 80, "Clore AI": 45, "Stocks": 3},
                              "total": 128, "stocks": 3}]}
        aligned = chart_history_with_booked_months(history, snapshots, "2026-11")
        september = aligned["months"][0]
        self.assertEqual(september["sources"]["Kryptex"], 100)
        self.assertEqual(september["sources"]["Clore AI"], 45)
        self.assertEqual(september["sources"]["Stocks"], 3)
        self.assertEqual(september["total"], 148)

    def test_incomplete_booked_months_do_not_override_source_history(self):
        history = {"months": [{"monthKey": "2026-11", "total": 22,
                               "sources": {"Kryptex": 22}}]}
        self.assertIs(chart_history_with_booked_months(
            history, {"2026-11": {"total": 10, "platforms": []}}, "2026-11"), history)

    def test_auto_income_subtracts_manually_posted_credit_not_withdrawal(self):
        month = "2026-11"
        income = {"total": 9, "sources": {"Kryptex": 6, "Salad": 3}}
        manual = [
            {"date": "2026-11-14", "description": "Kryptex",
             "debitAccount": "platform:kryptex",
             "creditAccount": "revenue", "amount": 2},
            {"date": "2026-11-14", "description": "Transfer",
             "debitAccount": "cash", "creditAccount": "luloCash", "amount": 50},
        ]
        result = auto_income_journal(month, income, manual, month,
                                     "2026-11-14")
        self.assertEqual(result["manualRevenueTotal"], 2)
        self.assertEqual(result["generatedRevenueTotal"], 7)
        per_provider = {entry["description"]: entry["amount"]
                        for entry in result["entries"]}
        self.assertEqual(per_provider["Synced Kryptex income"], 4)
        self.assertEqual(per_provider["Synced Salad income"], 3)
        self.assertFalse(result["pendingReview"])

    def test_encoded_journal_source_matches_browser_revenue_classification(self):
        journal = [{
            "id": "synced-income:2026-11:roller%20coin",
            "date": "2026-11-15",
            "lines": [{"account": "platform:rollercoin", "debit": 4},
                      {"account": "revenue", "credit": 4}],
        }]
        result = split_revenue(journal)
        self.assertEqual(result["mining"], 4)
        self.assertEqual(result["unclassified"], 0)

    def test_unknown_source_cannot_generate_fabricated_receivable(self):
        result = auto_income_journal("2026-11", {
            "total": 3, "sources": {"Unidentified Crypto Yield": 3},
        }, [], "2026-11", "2026-11-14")
        self.assertFalse(result["entries"])
        self.assertEqual(result["pendingReviewTotal"], 3)

    def test_backend_auto_expenses_do_not_double_book_manual_depreciation(self):
        rows = [
            {"category": "equipment", "depreciation": 8.33},
            {"category": "equipment", "depreciation": 32.5},
        ]
        manual = [{
            "id": "manual-dep", "date": "2026-11-15",
            "lines": [
                {"account": "depreciation", "debit": 8.33, "credit": 0},
                {"account": "accDep", "debit": 0, "credit": 8.33},
            ],
        }]
        result = project_automatic_expenses("2026-11", rows, manual, 0)
        self.assertAlmostEqual(result["scheduledDepreciationUsd"], 40.83)
        self.assertAlmostEqual(result["manualDepreciationUsd"], 8.33)
        self.assertAlmostEqual(result["autoDepreciationUsd"], 32.5)
        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(result["entries"][0]["id"], "auto-depreciation:2026-11")
        self.assertEqual(result["entries"][0]["lines"][0]["debit"], 32.5)

    def test_backend_auto_expenses_separate_nominal_power_and_paid_cash(self):
        result = project_automatic_expenses(
            "2026-11", [], [], 0
        )
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["powerEstimateUsd"], 0)
        metered = project_automatic_expenses("2026-11", [], [], 3.42)
        self.assertEqual(len(metered["entries"]), 1)
        power = metered["entries"][0]
        self.assertTrue(power["estimated"])
        self.assertEqual(power["lines"][0]["account"], "electric")
        self.assertEqual(power["lines"][1]["account"], "payable")
        self.assertFalse(any(line["account"] == "cash" for line in power["lines"]))

    def test_backend_auto_expenses_ignore_past_preledger_month(self):
        result = project_automatic_expenses(
            "2026-08", [{"category": "equipment", "depreciation": 8}], [], 2)
        self.assertEqual(result["entries"], [])
        self.assertEqual(result["autoDepreciationUsd"], 0)

    def test_trial_balance_uses_cumulative_signed_subaccounts_without_browser_math(self):
        entries = [
            {"id": "purchase", "lines": [
                {"account": "equipment", "debit": 1950, "credit": 0},
                {"account": "cash", "debit": 0, "credit": 1250},
                {"account": "equipment:hardware:rtx5070", "debit": 0, "credit": 491.67},
                {"account": "gainDisposal", "debit": 0, "credit": 208.33},
            ]},
        ]
        accounts = [
            {"id": "equipment", "name": "Equipment"},
            {"id": "cash", "name": "Cash"},
            {"id": "equipment:hardware:rtx5070", "name": "Traded GPU"},
            {"id": "gainDisposal", "name": "Disposal gain"},
            {"id": "revenue", "name": "Unused"},
        ]
        result = trial_balance(accounts, entries)
        self.assertEqual(len(result["rows"]), 4)
        self.assertEqual(result["debitsUsd"], 1950)
        self.assertEqual(result["creditsUsd"], 1950)
        self.assertEqual(result["differenceUsd"], 0)
        self.assertTrue(result["balanced"])
        self.assertEqual(result["rows"][0]["debit"], 1950)
        self.assertEqual(result["rows"][1]["credit"], 1250)

    def test_statement_cash_unknown_remains_null_even_with_journal_activity(self):
        rows = build_statement_rows([], [{
            "date": "2026-11-14",
            "debitAccount": "cash", "creditAccount": "equity", "amount": 100,
        }])
        cash = next(x for x in rows if x["id"] == "ledger:cash")
        self.assertIsNone(cash["end"])
        self.assertTrue(cash["unverifiedOpening"])
        self.assertEqual(cash["journalChange"], 100)

    def test_explicit_cash_balance_is_not_credited_twice(self):
        rows = build_statement_rows([{
            "id": "bank", "name": "Cash / Bank", "category": "cash",
            "start": 500, "end": 600,
        }], [{
            "id": "receipt", "date": "2026-11-14",
            "debitAccount": "cash", "creditAccount": "revenue", "amount": 100,
        }], cash_opening=500)
        self.assertEqual(rows[0]["end"], 600)
        self.assertEqual(rows[0]["unreconciledCash"], 0)

    def test_lulo_backfill_competes_with_daily_not_additive(self):
        months = [{"monthKey": "2026-11", "total": 7,
                   "platforms": [{"platform": "Lulo", "amount": 2},
                                 {"platform": "Salad", "amount": 5}]}]
        result = reconcile_lulo_months(
            months, {"wallet": {"2026-11": 2.5}},
            {"wallet": {"2026-11": 3}}, "2026-11",
            [{"id": "wallet", "lulo_daily_performance": [
                {"date": "2026-11-14", "amount": 1},
                {"date": "2026-11-13", "amount": 2},
            ]}], "2026-11-14")
        self.assertEqual(result[0]["total"], 8)
        self.assertEqual(next(x["amount"] for x in result[0]["platforms"]
                              if x["platform"] == "Lulo"), 3)

    def test_stock_payout_and_manual_import_are_not_double_counted(self):
        monthly = [{"monthKey": "2026-11", "total": 10,
                    "platforms": [{"platform": "Kryptex", "amount": 10}]}]
        payouts = {"VTI:2026-11-13": {
            "symbol": "VTI", "date": "2026-11-13", "amount": 2.5}}
        result = historical_income(
            monthly, payouts, "2026-11",
            {"months": {}}, {"2026-11": {"kryptex": 5, "Other": 3}})
        self.assertEqual(result[0]["total"], 15.5)
        self.assertEqual(result[0]["sources"]["Kryptex"], 10)
        self.assertEqual(result[0]["sources"]["Other"], 3)
        self.assertEqual(result[0]["sources"]["Stocks"], 2.5)

    def test_backend_balance_sheet_totals_preserve_missing_value_flags(self):
        rows = [
            {"name": "Equipment", "category": "equipment",
             "start": 500, "end": 480},
            {"name": "Cash", "category": "cash",
             "start": None, "end": None},
            {"name": "Accounts payable", "category": "liabilities",
             "start": 10, "end": 12},
        ]
        data = balance_sheet_totals(rows)
        self.assertEqual(data["sourceOfCalculation"],
                         "backend-financial-statement-totals-v1")
        self.assertIsNone(data["assetsStart"])
        self.assertIsNone(data["assetsEnd"])
        self.assertIsNone(data["netEnd"])
        self.assertEqual(data["missingAssetCount"], 1)
        self.assertEqual(data["knownAssetsSubtotal"], 480)
        self.assertEqual(data["debtStart"], 10)
        self.assertEqual(data["debtEnd"], 12)

    def test_neb_holding_is_excluded_from_current_display_totals_only(self):
        rows = [
            {"id": "ledger:cash", "name": "Cash", "category": "cash",
             "start": 10, "end": 10.44},
            {"id": "project:neb", "name": "Neural Engine Byte (NEB)", "category": "crypto",
             "start": 0, "end": 0},
        ]
        data = {
            "month": "2026-12", "rows": rows, "entries": [{
                "date": "2026-12-05", "description": "NEB sale", "lines": [
                    {"account": "cash", "debit": 0.44, "credit": 0},
                    {"account": "balance:asset:project:neb", "debit": 0, "credit": 0.44},
                ],
            }],
        }
        result = evaluate_statement({**data, "hideNebHolding": True})
        self.assertEqual(result["statementRows"][1]["end"], -0.44)
        self.assertEqual(result["statementTotals"]["netEnd"], 10)
        self.assertEqual(result["displayTotals"]["netEnd"], 10.44)
        self.assertEqual(evaluate_statement(data)["displayTotals"]["netEnd"], 10)
        archived = evaluate_statement({
            **data, "displayRows": [rows[0], {**rows[1], "end": 1}],
        })
        self.assertEqual(archived["displayTotals"]["netEnd"], 11.44)

    def test_backend_archived_display_totals_stay_separate_from_current_ledger(self):
        result = evaluate_statement({
            "month": "2026-11", "entries": [], "rows": [],
            "displayRows": [
                {"id": "cash", "name": "Cash", "category": "cash",
                 "start": 300, "end": 350},
                {"id": "payable", "name": "Debt", "category": "liabilities",
                 "start": 50, "end": 40},
            ],
        })
        archive = result["displayTotals"]
        self.assertEqual(archive["assetsEnd"], 350)
        self.assertEqual(archive["debtEnd"], 40)
        self.assertEqual(archive["netStart"], 250)
        self.assertEqual(archive["netEnd"], 310)
        self.assertEqual(archive["netChange"], 60)
        self.assertEqual(result["business"]["knownSubtotal"], 0)
        self.assertNotEqual(result["statementTotals"]["assetsEnd"], 350)
        self.assertEqual(result["cashMovements"], {"cashIn": 0, "cashOut": 0})

    def test_break_even_preserves_lulo_loopscale_without_counting_principal(self):
        quick = {"projects": [
            {"yield_tracking": "lulo_lending", "lulo_total_balance_usd": 1000,
             "lulo_weighted_apy": 5, "lulo_lifetime_interest_usd": 3},
        ], "loopscaleSnapshot": {
            "positionValueUsd": 500, "netApy": 10, "pnlUsd": 7,
        }}
        costs = {"lulo-live": {"totalSpent": 20},
                 "loopscale-live": {"totalSpent": 25}}
        result = project_break_even([], {}, costs, quick)
        rows = {row["id"]: row for row in result["rows"]}
        self.assertEqual(rows["lulo-live"]["earned"], 3)
        self.assertEqual(rows["loopscale-live"]["earned"], 7)
        self.assertEqual(rows["lulo-live"]["spent"], 20)
        self.assertEqual(rows["loopscale-live"]["spent"], 25)
        self.assertAlmostEqual(rows["lulo-live"]["daily"], 1000 * .05 / 365)
        self.assertAlmostEqual(rows["loopscale-live"]["daily"], 500 * .10 / 365)
        self.assertEqual(result["totalEarned"], 10)
        self.assertEqual(result["totalSpent"], 45)

    def test_break_even_never_treats_portfolio_balance_as_earnings(self):
        stats = {
            "salad": {"lifetimeUsd": 4, "estimatedDailyUsd": 1},
            "rollercoin": {}, "unetwork": {}, "kryptex": {},
        }
        result = project_break_even([{
            "platform": "Lulo", "balance": 10000,
            "earned": 2, "apy": 5,
        }], stats, {"salad-project": {"totalSpent": 10}})
        lulo = next(r for r in result["rows"] if r["name"] == "Lulo")
        self.assertEqual(lulo["earned"], 2)
        self.assertEqual(result["totalEarned"], 4)
        self.assertEqual(result["totalSpent"], 10)
        salad = next(r for r in result["rows"] if r["name"] == "Salad")
        self.assertEqual(salad["daysToProfit"], 6)


if __name__ == "__main__":
    unittest.main()
