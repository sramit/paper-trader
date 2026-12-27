import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import bot
import engine as e
import market

H = e.HOUR


def bars(n, last=None, start=0, vol=100.0):
    out = [[start + i * H, 100 + i * .01, 100.2 + i * .01, 99.8 + i * .01, 100 + i * .01, vol] for i in range(n)]
    if last:
        out[-1][1:] = last
    return out


class Rules(unittest.TestCase):
    def test_breakout_with_volume_buys(self):
        self.assertTrue(e.series(bars(300, [103, 106, 102, 105, 500]))[-1]["buy"])

    def test_no_volume_no_buy(self):
        s = e.series(bars(300, [103, 106, 102, 105, 100]))[-1]
        self.assertTrue(s["breakout"] and not s["buy"])

    def test_signal_ignores_the_future(self):
        b = bars(320)
        self.assertEqual(e.series(b[:300])[-1], e.series(b)[299])

    def test_round_trip_cash_and_costs(self):
        a = e.new_account()
        p = e.open_position(a, "X", 100, 1, 0, 10_000, {"close": 1, "level": 1, "vol": 1})
        t = e.close_position(a, p, 100, H, "time")
        self.assertAlmostEqual(a["cash"], 10_000 + t["pnl"])
        self.assertAlmostEqual(t["pct"], -.4, places=2)  # fee and slippage, both sides

    def test_first_stop_risks_at_most_one_percent(self):
        a = e.new_account()
        p = e.open_position(a, "X", 100, 10, 0, 10_000, {"close": 1, "level": 1, "vol": 1})
        self.assertAlmostEqual(p["qty"] * (p["entry"] - p["stop"]), 100)

    def test_gap_fills_at_open_and_stop_never_falls(self):
        p = {"stop": 90, "high_close": 100}
        self.assertEqual(e.stop_hit(p, [0, 80, 85, 79, 84, 0]), 80)
        self.assertEqual(e.stop_hit(p, [0, 95, 96, 89, 94, 0]), 90)
        self.assertIsNone(e.stop_hit(p, [0, 95, 96, 91, 94, 0]))
        e.trail(p, 99, 20)
        self.assertEqual(p["stop"], 90)

    def test_position_cap(self):
        a = e.new_account()
        for i in range(12):
            e.open_position(a, str(i), 1, .001, 0, 10_000, {"close": 1, "level": 1, "vol": 1})
        self.assertEqual(len(a["positions"]), 10)
        self.assertGreaterEqual(a["cash"], -1e-6)

    def test_stocks_and_stablecoins_are_skipped(self):
        t = {"lowPrice": "100", "highPrice": "110", "lastPrice": "105"}
        self.assertEqual([c for c in ("NVDAB", "ARB", "PAXG", "BTC") if market.is_coin(c, t)], ["ARB", "BTC"])
        self.assertFalse(market.is_coin("NEWUSD", {"lowPrice": "0.999", "highPrice": "1.001", "lastPrice": "1"}))


class Runs(unittest.TestCase):
    """Whole hourly runs against a made-up market."""

    def go(self, folder, hour, crash_low=None, fail=False, btc_down=False):
        now = hour * H + 7 * 60_000
        coins = ["BTC"] + [f"C{i}" for i in range(119)]
        tick = {c: {"lowPrice": "90", "highPrice": "110", "lastPrice": "100", "openPrice": "100", "quoteVolume": "9"} for c in coins}

        def fake(coin, interval="1h", limit=400, start=None, end=None):
            if fail and coin != "BTC":
                raise OSError("down")
            if interval == "5m":
                n = (now - start) // 300_000 + 1
                low = crash_low or 104
                return [[start + i * 300_000, 105, 105, low if i == 2 else 104, 105, 1] for i in range(n)]
            b = bars(301, start=(hour - 300) * H)
            if coin == "BTC" and btc_down:
                b = [[x[0]] + [200 - v for v in (x[1], x[3], x[2], x[4])] + [x[5]] for x in b]
            if coin == "C5":
                b[-2][1:] = [103, 106, 102, 105, 900]
                b[-1][1:] = [105, 105, 104, 105, 1]
            return b
        with mock.patch.object(market, "tickers", lambda: tick), mock.patch.object(market, "bars", fake), \
                mock.patch("builtins.print"):
            bot.run(Path(folder), now)
        return {n: json.loads((Path(folder) / f"{n}.json").read_text("utf-8")) for n in ("state", "trades", "equity", "scan")}

    def test_open_then_stop_then_cooldown(self):
        with tempfile.TemporaryDirectory() as d:
            one = self.go(d, 1000)
            self.assertEqual([p["coin"] for p in one["state"]["account"]["positions"]], ["C5"])
            self.assertEqual(len(one["scan"]["coins"]), 120)
            again = self.go(d, 1000)  # same hour twice: no second buy
            self.assertEqual(len(again["state"]["account"]["positions"]), 1)
            two = self.go(d, 1001, crash_low=50)
            self.assertEqual(two["trades"][0]["reason"], "stop")
            self.assertLess(two["trades"][0]["pnl"], 0)
            self.assertEqual(two["state"]["account"]["positions"], [])  # signal still on, cooldown blocks it
            self.assertAlmostEqual(two["state"]["equity"], 10_000 + two["trades"][0]["pnl"], places=6)

    def test_no_buying_while_btc_falls(self):
        with tempfile.TemporaryDirectory() as d:
            got = self.go(d, 1000, btc_down=True)
            self.assertFalse(got["scan"]["btc_up"])
            self.assertEqual(got["state"]["account"]["positions"], [])

    def test_feed_outage_saves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError):
                self.go(d, 1000, fail=True)
            self.assertEqual(list(Path(d).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
