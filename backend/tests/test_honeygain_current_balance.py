from backend.routers.honeygain import combined_wallet_observation


def reading(credits, label, wallet):
    return {"latest": {"jumpTaskBalanceCredits": credits,
                       "balanceUsd": credits / 1000,
                       "evidenceLabel": label, "wallet": wallet,
                       "observedAt": "2026-12-22T15:57:00+00:00"},
            "dailyHistory": {"2026-12-22": {
                "firstCredits": credits - 100, "lastCredits": credits}}}


def test_transferred_earnings_are_not_current_balance():
    jump = reading(25448.74, "transferred-to-jumptask", "jumptask")
    regular = reading(16068.57, "current-balance", "honeygain")
    result = combined_wallet_observation(jump, regular)
    assert result["balanceUsd"] == 16.06857
    assert result["balanceCredits"] == 16068.57
    assert result["wallets"]["jumptask"]["jumpTaskBalanceCredits"] == 25448.74
    assert result["dailyHistory"]["2026-12-22"]["lastCredits"] == 200


def test_actual_jumptask_wallet_balance_is_included():
    jump = reading(500, "jumptask-balance", "jumptask")
    regular = reading(1000, "current-balance", "honeygain")
    assert combined_wallet_observation(jump, regular)["balanceUsd"] == 1.5
