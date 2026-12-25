import asyncio
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from unittest.mock import MagicMock
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from backend.models import User, Asset, Setting
from backend.routers.resources import patch_resource_records, patch_setting, replace_collection, put_setting, lock_setting_key

@compiles(JSONB, "sqlite")
def sqlite_json(element, compiler, **kwargs): return "JSON"

class GuardedResourceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        for model in (User, Asset, Setting): model.__table__.create(self.engine)
        self.db = Session(self.engine)
        self.user = User(id=1, username="user", password_hash="unused")
        self.db.add(self.user)
        self.db.add(Asset(id="a", user_id=1, name="First", category="cash", data={"note": "original"}))
        self.db.commit()

    def tearDown(self): self.db.close(); self.engine.dispose()

    def test_settings_use_distinct_postgres_transaction_locks_per_key(self):
        db = MagicMock()
        db.get_bind.return_value.dialect.name = "postgresql"
        lock_setting_key(db, 1, "tracker-one")
        lock_setting_key(db, 1, "tracker-two")
        first, second = [call.args[1]["lock_id"] for call in db.execute.call_args_list]
        self.assertNotEqual(first, second)
        db.scalar.assert_not_called()

    def test_independent_asset_edits_and_stale_rejection(self):
        from backend.schemas import row_to_dict, RESOURCES
        before = row_to_dict(self.db.get(Asset, "a"), RESOURCES["assets"][1])
        one = {**before, "note": "updated"}
        result = asyncio.run(patch_resource_records("assets", {"changes": [
            {"id": "a", "before": before, "after": one},
            {"id": "b", "before": None, "after": {"id": "b", "name": "Second", "category": "cash"}},
        ]}, self.user, self.db))
        self.assertEqual(len(result), 2)
        with self.assertRaises(HTTPException) as conflict:
            asyncio.run(patch_resource_records("assets", {"changes": [{"id": "a", "before": before,
                "after": {**before, "note": "stale"}}]}, self.user, self.db))
        self.assertEqual(conflict.exception.status_code, 409)
        self.db.rollback()
        self.assertEqual(self.db.get(Asset, "b").name, "Second")
        with self.assertRaises(HTTPException) as legacy:
            asyncio.run(replace_collection("assets", [], self.user, self.db))
        self.assertEqual(legacy.exception.status_code, 409)

    def test_monthly_snapshot_patch_reconciles_canonical_provider_trackers(self):
        month = datetime.now(timezone.utc).astimezone(
            ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")
        day = month + "-14"
        values = {
            "project_income_kryptex_tracker_v1": {
                "monthlyEarnings": {month: 41.76}},
            "project_income_salad_tracker_v1": {
                "monthlyEarnings": {month: 4.24}},
            "project_income_rollercoin_tracker_v2": {
                "walletDaily": {day: {"usd": 7.14}}},
            "project_income_unetwork_tracker_v1": {
                "daily": {day: {"micros": 9780000, "usd": 9.78}}},
        }
        initial = {month: {"monthKey": month, "locked": False,
                            "platforms": [
                                {"platform": "Kryptex", "amount": 40.0},
                                {"platform": "RollerCoin", "amount": 7.0},
                                {"platform": "Unetwork", "amount": 9.0},
                                {"platform": "Loopscale", "amount": 12.5}]}}
        for key, value in values.items():
            self.db.add(Setting(user_id=1, key=key, value=value))
        self.db.add(Setting(user_id=1, key="yield_monthly_snapshots_v1",
                            value=initial))
        self.db.commit()
        incoming = {month: {"monthKey": month, "platforms": [
            {"platform": "Kryptex", "amount": 38.0},
            {"platform": "RollerCoin", "amount": 5.0},
            {"platform": "Unetwork", "amount": 6.0},
            {"platform": "Salad", "amount": 2.0},
            {"platform": "Loopscale", "amount": 12.2},
        ]}}
        result = asyncio.run(patch_setting(
            "yield_monthly_snapshots_v1",
            {"before": initial, "after": incoming},
            self.user, self.db))
        rows = {p["platform"]: p["amount"]
                for p in result["value"][month]["platforms"]}
        self.assertEqual(rows["Kryptex"], 41.76)
        self.assertEqual(rows["RollerCoin"], 7.14)
        self.assertEqual(rows["Unetwork"], 9.78)
        self.assertEqual(rows["Salad"], 4.24)
        self.assertEqual(rows["Loopscale"], 12.2)
        self.assertAlmostEqual(result["value"][month]["total"], 75.12)
        committed = self.db.scalar(select(Setting).where(
            Setting.key == "yield_monthly_snapshots_v1")).value
        self.assertEqual(committed, result["value"])

    def test_rollercoin_selection_is_independent_of_wallet_updates(self):
        key = "rollercoin_tracked_coins_v1"
        wallet_key = "project_income_rollercoin_tracker_v2"
        wallet = {"walletDaily": {"2026-12-24": {"usd": 1.25}},
                  "coinWallets": {"BNB": {"balance": 1}}}
        self.db.add(Setting(user_id=1, key=wallet_key, value=wallet))
        self.db.commit()
        saved = asyncio.run(patch_setting(key, {"before": None,
            "after": ["XRP", "BNB", "BTC", "BNB"]}, self.user, self.db))
        self.assertEqual(saved["value"], ["BNB", "BTC", "XRP"])
        updated_wallet = {**wallet, "coinWallets": {"BNB": {"balance": 2}}}
        asyncio.run(patch_setting(wallet_key, {"before": wallet,
            "after": updated_wallet}, self.user, self.db))
        self.assertEqual(self.db.scalar(select(Setting).where(Setting.key == key)).value,
                         ["BNB", "BTC", "XRP"])
        empty = asyncio.run(patch_setting(key, {"before": saved["value"], "after": []},
                                           self.user, self.db))
        self.assertEqual(empty["value"], [])
        self.assertEqual(self.db.scalar(select(Setting).where(Setting.key == wallet_key)).value,
                         updated_wallet)
        with self.assertRaises(HTTPException) as invalid:
            asyncio.run(patch_setting(key, {"before": [], "after": ["INVALID"]},
                                      self.user, self.db))
        self.assertEqual(invalid.exception.status_code, 422)

    def test_setting_cas_and_legacy_rejection(self):
        first = {"days": {"2026-10-30": {"a": 1}}}
        asyncio.run(patch_setting("yield_daily_earnings_by_source_v2", {"before": None, "after": first}, self.user, self.db))
        with self.assertRaises(HTTPException) as conflict:
            asyncio.run(patch_setting("yield_daily_earnings_by_source_v2", {"before": None, "after": {"days": {}}}, self.user, self.db))
        self.assertEqual(conflict.exception.status_code, 409)
        with self.assertRaises(HTTPException) as legacy:
            asyncio.run(put_setting("yield_daily_earnings_by_source_v2", {"value": {}}, self.user, self.db))
        self.assertEqual(legacy.exception.status_code, 409)
        self.assertEqual(self.db.scalar(select(Setting).where(Setting.key == "yield_daily_earnings_by_source_v2")).value, first)
