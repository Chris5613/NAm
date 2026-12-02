"""Route-level accounting validation and raw-vs-display regressions."""
import asyncio
from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from backend.routers import project_tracking


class FakeDb:
    def __init__(self):
        self.commits = 0
        self.added = []

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.commits += 1


class RouteAccountingTests(unittest.TestCase):
    def test_rabid_earnings_use_todays_pacific_credits_when_prl_is_unavailable(self):
        credits = [
            {"found_unix": datetime.fromisoformat("2026-12-02T07:59:59+00:00").timestamp(),
             "amount_planck": 300_000_000},
            {"found_unix": datetime.fromisoformat("2026-12-02T08:00:00+00:00").timestamp(),
             "amount_planck": 200_000_000},
            {"found_unix": datetime.fromisoformat("2026-12-02T09:00:00+00:00").timestamp(),
             "amount_planck": 100_000_000, "status": "orphan"},
        ]
        with patch.object(project_tracking, "private_accounting_profile", return_value={
            "rabidNebAddress": "neb-test", "rabidPrlAddress": "prl-test",
        }), patch.object(project_tracking, "rabid_neb_miner", return_value={
            "known": True, "credits": credits, "paid_planck": 450_000_000,
        }), patch.object(project_tracking, "read_rabid_pool", return_value=None), \
             patch.object(project_tracking, "neb_price", return_value={"quote": {"price": .20}}):
            inputs = asyncio.run(project_tracking.read_rabid_earnings_inputs(None, "2026-12-02"))
        self.assertEqual(project_tracking.accrue_rabid_earnings({}, inputs), {
            "NEB": {"units": 200_000_000, "usd": .40},
        })

    def test_rabid_refresh_only_prices_new_credits_and_persists_them(self):
        user = SimpleNamespace(id=1)
        db = Mock()
        store = {}
        day = "2026-12-02"
        key = project_tracking.RABID_EARNINGS_PREFIX + day
        db.scalar.side_effect = lambda query: 1 if query.column_descriptions[0]["name"] == "id" else store.get(key)

        def write_setting(_db, _user_id, key, value):
            store[key] = value

        with patch.object(project_tracking, "setting", side_effect=lambda _, uid, key: store.get(key)), \
             patch.object(project_tracking, "save_setting", side_effect=write_setting), \
             patch.object(project_tracking, "read_rabid_earnings_inputs") as read:
            read.return_value = {"NEB": (200_000_000, .15), "PRL": (100_000_000, .25)}
            asyncio.run(project_tracking.refresh_rabid_earnings(user, db, day))
            for inputs in (
                {"NEB": (200_000_000, .10), "PRL": (None, None)},
                {"NEB": (200_000_000, .20), "PRL": (100_000_000, .35)},
                {"NEB": (100_000_000, .20)},
                {"NEB": (300_000_000, None)},
            ):
                read.return_value = inputs
                asyncio.run(project_tracking.refresh_rabid_earnings(user, db, day))
                self.assertEqual(store[key]["NEB"], {"units": 200_000_000, "usd": .30})
                self.assertEqual(store[key]["PRL"], {"units": 100_000_000, "usd": .25})

            read.return_value = {"NEB": (300_000_000, .20)}
            asyncio.run(project_tracking.refresh_rabid_earnings(user, db, day))
            asyncio.run(project_tracking.refresh_rabid_earnings(user, db, day))
        self.assertEqual(store[key]["NEB"], {"units": 300_000_000, "usd": .50})
        self.assertEqual(db.commit.call_count, 2)


    def test_acurast_opening_keeps_first_usd_value_while_wallet_card_reprices(self):
        db = Mock()
        db.scalar.return_value = None
        balance_key = project_tracking.ACURAST_BALANCE_KEY
        opening_key = project_tracking.ACURAST_OPENING_KEY
        saved = {balance_key: {"balanceAcu": 2.29}}

        def write_setting(_db, _uid, key, value):
            saved[key] = value

        with patch.object(project_tracking, "setting", side_effect=lambda _, uid, key: saved.get(key)), \
             patch.object(project_tracking, "save_setting", side_effect=write_setting), \
             patch.object(project_tracking, "acurast_price_usd", side_effect=[None, .20, .40]):
            first = asyncio.run(project_tracking.acurast_dashboard_observation(db, 1, "2026-12-02"))
            self.assertIsNone(first[1])
            _, opening = asyncio.run(
                project_tracking.acurast_dashboard_observation(db, 1, "2026-12-02"))
            saved[balance_key] = {"balanceAcu": 3}
            wallet, later_opening = asyncio.run(
                project_tracking.acurast_dashboard_observation(db, 1, "2026-12-03"))

        self.assertEqual(opening, {"date": "2026-12-02", "amountUsd": .458})
        self.assertEqual(later_opening, saved[opening_key])
        self.assertAlmostEqual(wallet["balanceUsd"], 1.20)
        db.commit.assert_called_once()

    def test_neb_holding_uses_paid_amount_and_current_quote(self):
        with patch.object(project_tracking, "private_accounting_profile",
                          return_value={"rabidNebAddress": "configured-neb-test-address"}), \
             patch.object(project_tracking, "rabid_neb_miner", return_value={
                 "known": True, "balance_planck": 250_000_000, "paid_planck": 450_000_000,
             }), \
             patch.object(project_tracking, "neb_price", return_value={"quote": {"price": 0.20}}):
            holding = asyncio.run(project_tracking.neb_holding(None))
        self.assertEqual(holding, {"quantity": 4.5, "valueUsd": 0.9})

    def test_unknown_neb_pool_balance_stays_unknown(self):
        with patch.object(project_tracking, "private_accounting_profile",
                          return_value={"rabidNebAddress": "configured-neb-test-address"}), \
             patch.object(project_tracking, "rabid_neb_miner", return_value=None), \
             patch.object(project_tracking, "neb_price", return_value={"quote": None}):
            holding = asyncio.run(project_tracking.neb_holding(None))
        self.assertEqual(holding, {"quantity": None, "valueUsd": None})

    def test_chart_only_kryptex_sync_preserves_machine_telemetry(self):
        from backend.earnings_dashboard import provider_entries

        user = SimpleNamespace(id=1)
        db = Mock()
        store = {}
        day = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()

        def write_setting(_db, _user_id, key, value):
            store[key] = value

        with patch.object(project_tracking, "setting", side_effect=lambda _, uid, key: store.get(key)), \
             patch.object(project_tracking, "save_setting", side_effect=write_setting):
            first = asyncio.run(project_tracking.receive_kryptex_machine(
                {"machine": {"id": "rig"},
                 "status": {"balance_usd": 25, "profitability_usd_day": 3}},
                user, db,
            ))
            original_machines = store[project_tracking.KRYPTEX_MACHINES_KEY]
            result = asyncio.run(project_tracking.receive_kryptex_machine(
                {"machine": {"id": "browser"}, "status": None,
                 "earnings": {"daily_sats": {day: 2000}, "daily_usd": {day: 1.8}}},
                user, db,
            ))

        self.assertEqual(result["status"], first["status"])
        self.assertEqual(result["machine_count"], 1)
        self.assertIs(store[project_tracking.KRYPTEX_MACHINES_KEY], original_machines)
        self.assertEqual(result["tracker"]["lastSyncedAt"], first["tracker"]["lastSyncedAt"])
        daily = provider_entries(day, {}, {"Kryptex": result["tracker"]})
        self.assertEqual(daily["sources"]["Kryptex"], 1.8)

    def test_daily_earnings_preserve_raw_downward_correction(self):
        user = SimpleNamespace(id=1)
        db = FakeDb()
        store = {}
        day = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()

        def read_setting(_db, user_id, key):
            return store.get((user_id, key))

        def write_setting(_db, user_id, key, value):
            store[(user_id, key)] = value

        with patch.object(project_tracking, "setting", side_effect=read_setting), \
             patch.object(project_tracking, "save_setting", side_effect=write_setting):
            first = asyncio.run(project_tracking.store_daily_earnings(
                {"date": day, "sources": {"Kryptex": 1.25}},
                user,
                db,
            ))
            second = asyncio.run(project_tracking.store_daily_earnings(
                {"date": day, "sources": {"Kryptex": 0.90}},
                user,
                db,
            ))

        self.assertEqual(first["totalUsd"], 1.25)
        self.assertEqual(first["rawTotalUsd"], 1.25)
        self.assertEqual(second["totalUsd"], 1.25)
        self.assertEqual(second["rawTotalUsd"], 0.9)

        saved = store[(1, f"yield_server_daily_income_{day}")]
        self.assertEqual(saved["sources"]["Kryptex"], 1.25)
        self.assertEqual(saved["rawSources"]["Kryptex"], 0.9)
        self.assertEqual(saved["observations"][-1]["totalUsd"], 1.25)
        self.assertEqual(saved["rawObservations"][-1]["totalUsd"], 0.9)


if __name__ == "__main__":
    unittest.main()
