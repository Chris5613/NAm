import unittest
from datetime import datetime, timezone, timedelta
from backend.reward_tracker import _merge_market_quotes, quote_with_price_change
from backend.pokeidle_public_market import retain_last_quotes

NOW = datetime(2026,12,30,18,0,tzinfo=timezone.utc)
def q(gems, at=NOW):
    return {"gems":gems,"at":at.isoformat()}

class PriceChanges(unittest.TestCase):
    def test_increase_decrease_repeat_and_first(self):
        initial=quote_with_price_change(None,q(7))
        self.assertNotIn("previousGems",initial)
        up=quote_with_price_change(initial,q(8,NOW+timedelta(hours=1)))
        self.assertEqual(up["gems"]-up["previousGems"],1)
        same=quote_with_price_change(up,q(8,NOW+timedelta(hours=2)))
        self.assertEqual(same["previousGems"],7)
        self.assertEqual(same["priceChangedAt"],up["priceChangedAt"])
        down=quote_with_price_change(same,q(7,NOW+timedelta(hours=3)))
        self.assertEqual(down["gems"]-down["previousGems"],-1)

    def test_game_quote_deduplication(self):
        quotes={"i70000":q(7,NOW-timedelta(hours=1))}
        def update(gems, at):
            _merge_market_quotes(quotes,{},[{"itemId":"i70000","name":"Boss Token","gems":gems,"at":at.isoformat()}],NOW)
        update(8,NOW)
        self.assertEqual(quotes["i70000"]["previousGems"],7)
        update(6,NOW-timedelta(minutes=1))
        update(6,NOW)
        self.assertEqual(quotes["i70000"]["gems"],8)

    def test_public_retains_change_across_failed_and_unchanged_fetches(self):
        initial={"quotes":{"Boss Token":q(7,NOW-timedelta(hours=1))}}
        up=retain_last_quotes(initial,{"quotes":{"Boss Token":q(8)}})
        same=retain_last_quotes(up,{"quotes":{"Boss Token":q(8,NOW+timedelta(hours=1))}})
        failed=retain_last_quotes(same,{"status":"paused"})
        self.assertEqual(failed["quotes"]["Boss Token"]["previousGems"],7)
        self.assertEqual(failed["quotes"]["Boss Token"]["priceChangedAt"],NOW.isoformat())

if __name__=="__main__":
    unittest.main()
