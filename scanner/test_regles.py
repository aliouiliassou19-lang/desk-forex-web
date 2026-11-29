"""Tests du moteur de regles (bougies fabriquees avec des cas connus, aucun acces reseau)."""
import unittest
from datetime import datetime, timezone

import regles as R

M15 = R.M15
DAY0 = int(datetime(2026, 11, 30, tzinfo=timezone.utc).timestamp() * 1000)     # lundi 30/11/2026, 0 h UTC
ASSET = {"id": "TEST", "name": "Test", "currencies": ["USD"]}


def build(points, start_ms, per_seg=4, wick=0.02):
    """Chemin lineaire par morceaux -> bougies M15 (ouverture = cloture precedente)."""
    closes = [points[0]]
    for a, b in zip(points, points[1:]):
        closes += [a + (b - a) * s / per_seg for s in range(1, per_seg + 1)]
    bars, prev = [], closes[0]
    for i, c in enumerate(closes):
        bars.append({"t": start_ms + i * M15, "o": prev, "h": max(prev, c) + wick, "l": min(prev, c) - wick, "c": c})
        prev = c
    return bars


def scenario():
    """10 jours de hausse en zigzag (biais H4 haussier), puis aujourd'hui : range asiatique, prise du bas
    asiatique, rebond qui casse la structure M15 (CHoCH), repli dans l'order block H1."""
    pts, p = [], 100.0
    while len(pts) * 48 < 10 * 96:
        pts += [p + 3, p + 1.5]
        p += 1.5
    hist = [b for b in build([100.0] + pts, DAY0 - 10 * 86400000, per_seg=48, wick=0.05) if b["t"] < DAY0][:960]
    last = hist[-1]["c"]
    today = build([last, last + 0.4, last - 0.3, last + 0.3, last - 0.2, last + 0.2, last,
                   last - 1.2, last + 0.6, last + 0.1, last + 1.4, last + 0.5], DAY0, per_seg=4, wick=0.05)
    return hist + today


def mirror(bars, axis=300.0):
    return [{"t": b["t"], "o": axis - b["o"], "h": axis - b["l"], "l": axis - b["h"], "c": axis - b["c"]} for b in bars]


class Candles(unittest.TestCase):
    def test_resample_h1_h4(self):
        bars = build([1, 2, 3, 2, 4, 3, 5, 4, 6], DAY0, per_seg=4)         # 33 bougies M15 de 0 h a 8 h 00
        h4 = R.resample(bars, R.H4)
        self.assertEqual([b["t"] for b in h4], [DAY0, DAY0 + R.H4, DAY0 + 2 * R.H4])
        self.assertEqual(h4[0]["o"], bars[0]["o"])
        self.assertEqual(h4[0]["h"], max(b["h"] for b in bars[:16]))
        self.assertEqual(h4[0]["c"], bars[15]["c"])
        self.assertEqual([b["partial"] for b in h4], [False, False, True])  # 8 h 00 : une seule bougie M15
        self.assertFalse(R.resample(bars[:32], R.H4)[-1]["partial"])

    def test_atr(self):
        bars = build([1, 2] * 10, DAY0, per_seg=1, wick=0)
        self.assertAlmostEqual(R.atr(bars), 1.0)
        self.assertIsNone(R.atr(bars[:5]))


class Structure(unittest.TestCase):
    def test_bos_then_choch_without_lookahead(self):
        bars = build([100, 110, 105, 115, 108, 120, 112, 104], DAY0, per_seg=4, wick=0)
        st = R.structure(bars, 2)
        self.assertEqual([(e["type"], e["dir"], e["level"]) for e in st["events"]],
                         [("BOS", "up", 110), ("BOS", "up", 115), ("CHoCH", "down", 108)])
        for e in st["events"]:
            self.assertGreaterEqual(e["i"], e["swing_i"] + 2)           # le sommet etait deja confirme
        self.assertEqual(st["trend"], "down")

    def test_bias_neutral_when_no_break(self):
        flat = build([100, 101, 100, 101, 100], DAY0, per_seg=16)
        self.assertIsNone(R.bias(R.resample(flat, R.H4))["dir"])


class Zones(unittest.TestCase):
    def test_fvg_and_fill(self):
        bars = [{"t": DAY0 + i * R.H1, "o": o, "h": h, "l": l, "c": c} for i, (o, h, l, c) in
                enumerate([(10, 10.2, 9.8, 10), (10, 11.5, 10, 11.4), (11.4, 11.8, 10.6, 11.6), (11.6, 11.9, 11.2, 11.8)])]
        z = R.fvgs(bars, "H1")
        self.assertEqual([(x["dir"], x["low"], x["high"]) for x in z], [("up", 10.2, 10.6)])
        bars.append({"t": DAY0 + 4 * R.H1, "o": 11.8, "h": 11.9, "l": 10.1, "c": 11})   # le trou est comble
        bars.append({"t": DAY0 + 5 * R.H1, "o": 11, "h": 11.5, "l": 10.9, "c": 11})
        self.assertEqual(R.fvgs(bars, "H1"), [])

    def test_order_block_before_impulsive_break(self):
        card = R.analyse(ASSET, scenario(), DAY0 + 11 * R.H1 + 15 * 60000, [])
        ob = card["setup"]["zone"]
        self.assertEqual((ob["kind"], ob["tf"], ob["dir"]), ("ob", "H1", "up"))

    def test_liquidity_levels(self):
        bars = scenario()
        lv = {x["label"]: x["p"] for x in R.liquidity(bars, R.resample(bars, R.H1), DAY0 + 9 * R.H1, 0.5)}
        prev = [b for b in bars if DAY0 - 86400000 <= b["t"] < DAY0]
        asia = [b for b in bars if DAY0 <= b["t"] < DAY0 + 7 * R.H1]
        self.assertEqual(lv["Plus haut de la veille"], max(b["h"] for b in prev))
        self.assertEqual(lv["Bas du range asiatique"], min(b["l"] for b in asia))
        early = {x["label"] for x in R.liquidity(bars, R.resample(bars, R.H1), DAY0 + 5 * R.H1, 0.5)}
        self.assertNotIn("Bas du range asiatique", early)                  # range pas termine avant 7 h UTC


class SessionsNews(unittest.TestCase):
    def test_sessions_benin_and_dst(self):
        at = lambda h, m=0, d=30: int(datetime(2026, 11, d, h, m, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(R.session_at(at(10)), "Londres")
        self.assertEqual(R.session_at(at(14)), "Londres + New York")
        self.assertEqual(R.session_at(at(21, 30)), "New York")
        self.assertIsNone(R.session_at(at(6)))
        self.assertIsNone(R.session_at(at(10, d=28)))                       # samedi
        july = int(datetime(2026, 7, 6, 7, 30, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(R.session_at(july), "Londres")                     # heure d'ete : Londres ouvre a 7 h UTC

    def test_news_window(self):
        news = [{"timeMs": DAY0 + 13 * R.H1 + 30 * 60000, "currency": "USD", "event": "NFP", "impact": "high"},
                {"timeMs": DAY0 + 13 * R.H1 + 30 * 60000, "currency": "EUR", "event": "PMI", "impact": "medium"}]
        self.assertEqual(R.news_block(["USD"], news, DAY0 + 13 * R.H1)["event"], "NFP")
        self.assertIsNone(R.news_block(["USD"], news, DAY0 + 12 * R.H1 + 50 * 60000))
        self.assertIsNone(R.news_block(["EUR"], news, DAY0 + 13 * R.H1 + 30 * 60000))   # impact moyen


class Setup(unittest.TestCase):
    NOW = DAY0 + 11 * R.H1 + 15 * 60000                                     # lundi 11 h 15 UTC (12 h 15 au Benin)

    def test_valid_bullish_setup_and_trade_plan(self):
        card = R.analyse(ASSET, scenario(), self.NOW, [])
        self.assertEqual(card["bias"]["dir"], "up")
        self.assertEqual((card["status"], card["score"]), ("valide", 5))
        self.assertTrue(all(c["ok"] for c in card["criteria"]))
        self.assertEqual(card["setup"]["sweep"]["label"], "Bas du range asiatique")
        a = card["alert"]
        self.assertEqual((a["dir"], a["session"]), ("up", "Londres"))
        self.assertLess(a["sl"], card["setup"]["sweep"]["extreme"])         # SL sous la meche de la prise de liquidite
        self.assertLess(a["sl"], a["entry"])
        self.assertGreater(a["tp"], a["entry"])
        self.assertGreaterEqual(a["rr"], 2.0)

    def test_mirror_gives_bearish_setup(self):
        card = R.analyse(ASSET, mirror(scenario()), self.NOW, [])
        self.assertEqual((card["bias"]["dir"], card["status"]), ("down", "valide"))
        a = card["alert"]
        self.assertEqual(a["dir"], "down")
        self.assertGreater(a["sl"], a["entry"])
        self.assertLess(a["tp"], a["entry"])
        self.assertGreaterEqual(a["rr"], 2.0)

    def test_no_alert_near_news_or_outside_sessions(self):
        news = [{"timeMs": self.NOW + 20 * 60000, "currency": "USD", "event": "CPI", "impact": "high"}]
        card = R.analyse(ASSET, scenario(), self.NOW, news)
        self.assertEqual(card["status"], "valide")
        self.assertIsNone(card["alert"])
        self.assertIn("CPI", card["blocked"])
        eur = R.analyse({**ASSET, "currencies": ["EUR"]}, scenario(), self.NOW, news)
        self.assertIsNotNone(eur["alert"])                                  # annonce USD : sans effet sur un actif EUR
        bars = scenario()
        shifted = [{**b, "t": b["t"] - 9 * R.H1} for b in bars]             # meme setup, mais a 2 h 15 UTC
        night = R.analyse(ASSET, shifted, self.NOW - 9 * R.H1, [])
        self.assertIsNone(night["alert"])

    def test_not_enough_history_and_neutral_bias(self):
        self.assertEqual(R.analyse(ASSET, scenario()[-50:], self.NOW, [])["error"], "historique insuffisant")
        flat = build([100, 101] * 60, DAY0 - 5 * 86400000, per_seg=8)
        card = R.analyse(ASSET, flat, flat[-1]["t"] + M15, [])
        self.assertEqual((card["status"], card["score"], card["alert"]), ("rien", 0, None))


if __name__ == "__main__":
    unittest.main()
