from datetime import datetime, timezone
import unittest
from backend.pokeidle_public_market import (
    parse_page, scan_public_market, retain_last_quotes, ROBOTS_URL, SOURCE_URL,
)

NOW = datetime(2026, 12, 30, 18, tzinfo=timezone.utc)
PAGE = """
<p>Lido em 30/12, às 14h27.</p>
<p>Preço médio de venda em gemas nos últimos 7 dias</p>
<table><thead><tr><th>Item</th><th>Preço médio</th><th>Vendidos</th></tr></thead>
<tbody>
<tr><td>Bronze Boss Token</td><td>8</td><td>550.000</td></tr>
<tr><td>Fragmento de Chave</td><td>143</td><td>24.000</td></tr>
<tr><td>Fragmento de Shiny Stone</td><td>36</td><td>24.000</td></tr>
<tr><td>Fragmento de Bicicleta</td><td>94</td><td>18.000</td></tr>
<tr><td>Osso do Sacrifício</td><td>5</td><td>19.000</td></tr>
<tr><td>Fragmento de MEGA Stone</td><td>90</td><td>5.000</td></tr>
<tr><td>Fragmento de MEGA Shiny Stone</td><td>589</td><td>3.563</td></tr>
<tr><td>Fragmento de Z-Move</td><td>311</td><td>4.800</td></tr>
<tr><td>AoE TM Disk Piece</td><td>404</td><td>5.000</td></tr>
<tr><td>Fragmento de Ovo Shiny</td><td>411</td><td>1.329</td></tr>
<tr><td>Safari Ticket</td><td>294</td><td>218</td></tr>
<tr><td>Mystic Ticket</td><td>11.000</td><td>2</td></tr>
</tbody></table>
<p>Preço médio de venda em coins nos últimos 7 dias</p>
<table><tr><th>Item</th><th>Preço médio</th></tr><tr><td>Bronze Boss Token</td><td>99.999</td></tr></table>
"""


class PublicMarketTests(unittest.TestCase):
    def test_all_12_and_coin_exclusion(self):
        result = parse_page(PAGE, NOW)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["quotes"]), 12)
        self.assertEqual(result["quotes"]["Boss Token"]["gems"], 8)
        self.assertEqual(result["quotes"]["Mystic Ticket"]["gems"], 11000)
        self.assertEqual(result["sourceAt"], "2026-12-30T17:27:00+00:00")

    def test_paused_and_old_prices_never_accepted(self):
        paused = parse_page("<p>Esta página não é atualizada desde 29 de dezembro.</p>"+PAGE, NOW)
        stale = parse_page(PAGE.replace("30/12", "28/12"), NOW)
        self.assertEqual(paused["status"], "paused")
        self.assertEqual(stale["status"], "stale")
        self.assertNotIn("quotes", paused)
        self.assertNotIn("quotes", stale)

    def test_no_ambiguous_table(self):
        with self.assertRaises(ValueError):
            parse_page(PAGE.replace("em gemas", "em coins"), NOW)
        with self.assertRaises(ValueError):
            parse_page(PAGE.replace("Lido em", "Updated"), NOW)

    def test_stale_and_failed_scan_preserve_previous_price(self):
        good = parse_page(PAGE, NOW)
        for bad in ({"status":"unavailable"}, {"status":"paused"}, {"status":"stale"}):
            self.assertEqual(retain_last_quotes(good,bad)["quotes"],good["quotes"])
        old = parse_page(PAGE.replace("30/12, às 14h27", "30/12, às 13h27").replace("<td>8</td>", "<td>9</td>"), NOW)
        self.assertEqual(retain_last_quotes(good, old)["quotes"]["Boss Token"]["gems"], 8)

    def test_only_allowed_public_gets_and_robots(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return "User-agent: *\nDisallow: /hoje/" if url == ROBOTS_URL else PAGE
        self.assertEqual(scan_public_market(NOW,fetch)["status"], "blocked")
        self.assertEqual(calls,[ROBOTS_URL])
        calls.clear()
        def ok(url):
            calls.append(url)
            return "User-agent: *\nDisallow:" if url == ROBOTS_URL else PAGE
        self.assertEqual(scan_public_market(NOW,ok)["status"],"ok")
        self.assertEqual(calls,[ROBOTS_URL,SOURCE_URL])


if __name__ == "__main__":
    unittest.main()
