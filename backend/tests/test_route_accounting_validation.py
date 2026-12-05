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
    def test_rabid_keeps_rental_wallet_payouts_separate(self):
        day = "2026-12-04"
        created = datetime.fromisoformat(day + "T12:00:00-08:00").timestamp()
        profile = {"rabidNebAddress": "personal", "rabidRentalNebAddress": "rentals"}
        def miner(address):
            payout = {"status": "sent", "created_unix": created,
                      "amount_planck": 100_000_000 if address == "personal" else 200_000_000}
            return {"known": True, "payouts": [payout]}

        with patch.object(project_tracking, "private_accounting_profile", return_value=profile), \
             patch.object(project_tracking, "rabid_neb_miner", side_effect=miner) as fetch, \
             patch.object(project_tracking, "neb_price", return_value={"quote": {"price": .20}}):
            inputs = asyncio.run(project_tracking.read_rabid_earnings_inputs(None, day))
            self.assertEqual(inputs[day], {"NEB_PAID": (100_000_000, .20),
                                           "NEB_RENTALS": (200_000_000, .20)})
            profile["rabidRentalNebAddress"] = "personal"
            same_wallet = asyncio.run(project_tracking.read_rabid_earnings_inputs(None, day))
            self.assertNotIn("NEB_RENTALS", same_wallet[day])
            self.assertEqual(fetch.await_count, 3)

        saved = project_tracking.accrue_rabid_earnings({}, inputs[day])
        db = Mock()
        db.execute.return_value.all.return_value = [
            (project_tracking.RABID_EARNINGS_PREFIX + day, saved),
        ]
        self.assertEqual(project_tracking.recorded_rabid_earnings(db, 1, day, day),
                         ({day: .20}, {day: .40}))

    def test_neb_uses_todays_sent_and_confirmed_payouts_even_if_credits_are_truncated(self):
        def payout(time, amount, status):
            created = datetime.fromisoformat(time).timestamp()
            return {"created_unix": created, "updated_unix": created + 3600,
                    "amount_planck": amount, "status": status}

        payouts = [
            payout("2026-12-02T07:59:59+00:00", 300_000_000, "confirmed"),
            payout("2026-12-02T12:20:18+00:00", 110_498_265, "confirmed"),
            payout("2026-12-02T16:20:01+00:00", 125_918_147, "confirmed"),
            payout("2026-12-02T19:20:01+00:00", 122_678_776, "confirmed"),
            payout("2026-12-02T22:20:02+00:00", 112_120_011, "sent"),
            payout("2026-12-02T23:20:00+00:00", 100_000_000, "pending"),
        ]
        with patch.object(project_tracking, "private_accounting_profile", return_value={
            "rabidNebAddress": "neb-test", "rabidPrlAddress": "prl-test",
        }), patch.object(project_tracking, "rabid_neb_miner", return_value={
            "known": True, "payouts": payouts, "credits": [],
        }), patch.object(project_tracking, "read_rabid_pool", return_value=None), \
             patch.object(project_tracking, "neb_price", return_value={"quote": {"price": .20}}):
            inputs = asyncio.run(project_tracking.read_rabid_earnings_inputs(None, "2026-12-02"))

        self.assertEqual(inputs["2026-12-02"]["NEB_PAID"], (471_215_199, .20))
        self.assertEqual(inputs["2026-12-01"], {"NEB_PAID": (300_000_000, .20)})
        old = {"NEB": {"units": 173_728_316, "usd": .31}, "PRL": {"units": 10, "usd": .01}}
        replaced = project_tracking.accrue_rabid_earnings(old, inputs["2026-12-02"])
        self.assertNotIn("NEB", replaced)
        self.assertAlmostEqual(replaced["NEB_PAID"]["usd"], .942430398)
        self.assertEqual(replaced["PRL"], old["PRL"])

    def test_neb_replays_payout_dates_since_december_1_across_missed_days(self):
        def sent(time, units):
            return {"created_unix": datetime.fromisoformat(time).timestamp(),
                    "amount_planck": units, "status": "sent"}

        miner = {"known": True, "payouts": [
            sent("2026-12-01T07:59:59+00:00", 90),
            sent("2026-12-01T08:00:00+00:00", 100),
            sent("2026-12-03T08:00:00+00:00", 200),
            sent("2026-12-04T07:59:59+00:00", 300),
            sent("2026-12-05T08:00:00+00:00", 400),
        ]}
        self.assertEqual(project_tracking.neb_paid_units_by_day(miner, "2026-12-05"), {
            "2026-12-01": 100,
            "2026-12-03": 500,
            "2026-12-05": 400,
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
            read.return_value = {day: {"NEB_PAID": (200_000_000, .15), "PRL": (100_000_000, .25)}}
            asyncio.run(project_tracking.refresh_rabid_earnings(user, db, day))
            for inputs in (
                {"NEB_PAID": (200_000_000, .10), "PRL": (None, None)},
                {"NEB_PAID": (200_000_000, .20), "PRL": (100_000_000, .35)},
                {"NEB_PAID": (100_000_000, .20)},
                {"NEB_PAID": (300_000_000, None)},
            ):
                read.return_value = {day: inputs}
                asyncio.run(project_tracking.refresh_rabid_earnings(user, db, day))
                self.assertEqual(store[key]["NEB_PAID"], {"units": 200_000_000, "usd": .30})
                self.assertEqual(store[key]["PRL"], {"units": 100_000_000, "usd": .25})

            read.return_value = {day: {"NEB_PAID": (300_000_000, .20)}}
            asyncio.run(project_tracking.refresh_rabid_earnings(user, db, day))
            asyncio.run(project_tracking.refresh_rabid_earnings(user, db, day))
        self.assertEqual(store[key]["NEB_PAID"], {"units": 300_000_000, "usd": .50})
        self.assertEqual(db.commit.call_count, 2)


    def test_rabid_refresh_backfills_a_missed_date_without_repricing_today(self):
        user = SimpleNamespace(id=1)
        today, missed_day = "2026-12-05", "2026-12-01"
        today_key = project_tracking.RABID_EARNINGS_PREFIX + today
        missed_key = project_tracking.RABID_EARNINGS_PREFIX + missed_day
        todays_value = {"NEB_PAID": {"units": 471_215_199, "usd": .80}}
        saved = {today_key: todays_value, missed_key: {"NEB": {"units": 50, "usd": .01}}}
        db = Mock()
        db.scalar.side_effect = [1, saved[missed_key]]
        inputs = {
            today: {"NEB_PAID": (471_215_199, .20)},
            missed_day: {"NEB_PAID": (214_879_269, .20)},
        }

        with patch.object(project_tracking, "setting", side_effect=lambda _, uid, key: saved.get(key)), \
             patch.object(project_tracking, "save_setting") as write, \
             patch.object(project_tracking, "read_rabid_earnings_inputs", return_value=inputs):
            asyncio.run(project_tracking.refresh_rabid_earnings(user, db, today))

        write.assert_called_once()
        _, _, saved_key, updated = write.call_args.args
        self.assertEqual(saved_key, missed_key)
        self.assertNotIn("NEB", updated)
        self.assertEqual(updated["NEB_PAID"]["units"], 214_879_269)
        self.assertAlmostEqual(updated["NEB_PAID"]["usd"], .429758538)
        db.commit.assert_called_once()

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

    def test_neb_withdrawal_persists_the_paid_checkpoint_without_reducing_it(self):
        db, user = Mock(), SimpleNamespace(id=1)
        miner = {"known": True, "paid_planck": 450_000_000}
        old_reading = {"known": True, "paid_planck": 400_000_000}
        key = project_tracking.NEB_WITHDRAWAL_KEY
        saved = {}

        def save(_db, user_id, setting_key, value):
            saved[(user_id, setting_key)] = value

        with patch.object(project_tracking, "private_accounting_profile",
                          return_value={"rabidNebAddress": "personal"}), \
             patch.object(project_tracking, "rabid_neb_miner",
                          side_effect=[miner, old_reading, miner]), \
             patch.object(project_tracking, "setting",
                          side_effect=lambda _db, uid, setting_key: saved.get((uid, setting_key))), \
             patch.object(project_tracking, "save_setting", side_effect=save) as persist:
            for _ in range(2):
                result = asyncio.run(project_tracking.record_neb_withdrawal(user, db))
                self.assertEqual(result["withdrawnPlanck"], 450_000_000)
            response = Mock(headers={})
            reading = asyncio.run(project_tracking.read_rabid_neb(response, user, db))
            self.assertEqual(reading, {"miner": miner, "withdrawnPlanck": 450_000_000})
            self.assertEqual(project_tracking.neb_withdrawn_planck(db, 2, "personal"), 0)
            self.assertEqual(project_tracking.neb_withdrawn_planck(db, 1, "other"), 0)
            persist.assert_called_once()
        self.assertEqual(saved, {(1, key): {"address": "personal", "paidPlanck": 450_000_000}})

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
