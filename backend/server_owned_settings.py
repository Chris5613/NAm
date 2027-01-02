"""Protect server-owned accounting evidence from generic client settings writes.

Dedicated authenticated endpoints validate wallet registration, project feeds,
and parity observations. The generic legacy settings endpoint must never be
an alternate path to forge their server-side output.
"""

SERVER_OWNED_SETTING_KEYS = frozenset({
    "private_accounting_profile_v1",
    "acurast_balance_v1",
    "project_neb_withdrawal_v1",
    "acurast_opening_earnings_v1",
    "financial_core_parity_v1",
    # Backend source registration is written only by PUT /api/yield-sources/wallets.
    "yield_backend_source_wallets_v1",
    # Read-only upstream observations and reconciliation outputs.
    "yield_backend_source_snapshots_v1",
    "yield_backend_source_observations_v1",
    "yield_backend_lulo_monthly_ledger_v1",
    "yield_backend_loopscale_pnl_ledger_v1",
    "yield_backend_lulo_transaction_previews_v1",
    # Same-input parity reports are written only by POST /api/yield-sources/lulo-parity.
    "yield_lulo_transaction_parity_reports_v1",
    # Original financial checkpoints are immutable from client settings.
    "yield_loopscale_cutover_backup_v1",
    "rollercoin_gap_allocation_backup_2026_12_28_29_v1",
    "rollercoin_gap_allocation_2026_12_28_29_v1",
    # Validated project feed and sync health belong to project_tracking.
    "yield_project_latest_balance_feed_v1",
    "yield_project_sync_alerts_v1",
    # The project feed endpoint owns the validated aggregate, not the browser.
    "project_income_portfolio_summary_v1",
    # Smart-plug bridge secrets and telemetry are only written by /api/power.
    "power_ingest_token_v1",
    "project_income_bixberry_tracker_v1",
    "bixberry_bridge_digest_v1",
    "grass_reward_bridge_digest_v1",
    "pokeidle_reward_bridge_digest_v1",
    "minocraft_reward_bridge_digest_v1",
    "minocraft_tracker_observation_v1",
    "grass_tracker_observation_v2",
    "pokeidle_tracker_observation_v1",
    "power_telemetry_v1",
    "daily_net_worth_history_v1",
})

SERVER_OWNED_SETTING_PREFIXES = (
    "acurast_daily_balance_v1_",
    "yield_lulo_cutover_backup_v1_",
    "yield_project_balance_backup_",
    "yield_server_daily_income_",
    "yield_rabid_daily_earned_v1_",
)


def is_server_owned_setting(key: str) -> bool:
    """Block generic PUT, including keys that have not yet been created."""
    return key in SERVER_OWNED_SETTING_KEYS or any(
        key.startswith(prefix) for prefix in SERVER_OWNED_SETTING_PREFIXES
    )
