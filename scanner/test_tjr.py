"""Tests du module TJR (bougies synthetiques, sans reseau)."""
import math
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tjr as TJ  # noqa: E402

M15 = 15 * 60000
T0 = int(datetime(2026, 12, 7, tzinfo=timezone.utc).timestamp() * 1000)     # lundi 00:00 UTC


def bar(t, o, c, h=None, l=None):
    # meches un peu plus longues sur les bougies du sens du mouvement : des sommets stricts (pas d'egalite)
    return {"t": t, "o": o, "c": c, "h": h if h is not None else max(o, c) + 0.05 + 0.001 * (c > o),
            "l": l if l is not None else min(o, c) - 0.05 - 0.001 * (c < o)}


def scenario():
    """Lundi : oscillation large ; mardi 00:00-07:00 : oscillation (range d'Asie) ; puis sweep du bas a 07:00,
    remontee avec FVG et cassure de structure a 07:45."""
    bars, prev = [], 100.0
    for t_jour in (T0 - 3 * 86400000, T0):                    # vendredi puis lundi
        for i in range(96):
            mid = 100 + 0.5 * math.sin(2 * math.pi * i / 12)
            bars.append(bar(t_jour + i * M15, prev, mid)); prev = mid
    t1 = T0 + 86400000
    for i in range(28):                                        # mardi, Asie
        mid = 100 + 0.4 * math.sin(2 * math.pi * i / 12)
        bars.append(bar(t1 + i * M15, prev, mid)); prev = mid
    t = t1 + 28 * M15                                          # 07:00
    bars += [bar(t, 99.8, 99.7, h=99.9, l=99.0),               # sweep : meche sous le bas d'Asie, cloture au-dessus
             bar(t + M15, 99.7, 99.95, h=100.0, l=99.6),
             bar(t + 2 * M15, 99.95, 100.35, h=100.4, l=99.9),
             bar(t + 3 * M15, 100.35, 100.9, h=101.0, l=100.3)]  # cassure + FVG (100.0 -> 100.3)
    return bars, t


class TJRTest(unittest.TestCase):
    def test_alerte_achat(self):
        bars, t = scenario()
        res = TJ.live(bars, t + 4 * M15 + 60000, "EURUSD")
        al = res["alert"]
        self.assertIsNotNone(al, res["state"])
        self.assertEqual(al["dir"], "up")
        self.assertAlmostEqual(al["entry"], 100.3)
        self.assertLess(al["sl"], 99.0)
        self.assertAlmostEqual(al["tp"] - al["entry"], 2 * (al["entry"] - al["sl"]))
        self.assertEqual(al["kz"], "Londres")
        self.assertIn("NON validée", al["stats"])
        self.assertEqual(al["exit_by"], t - 7 * 3600000 + 17 * 3600000)

    def test_pas_d_alerte_avant_la_cassure(self):
        bars, t = scenario()
        res = TJ.live(bars[:-1], t + 3 * M15 + 60000, "EURUSD")
        self.assertIsNone(res["alert"])
        self.assertIn("sweep", res["state"])

    def test_bougie_en_cours_ignoree(self):
        bars, t = scenario()
        res = TJ.live(bars, t + 3 * M15 + 60000, "EURUSD")     # la bougie de cassure n'est pas encore cloturee
        self.assertIsNone(res["alert"])

    def test_vente_miroir(self):
        bars, t = scenario()
        inv = [{"t": b["t"], "o": 200 - b["o"], "c": 200 - b["c"], "h": 200 - b["l"], "l": 200 - b["h"]} for b in bars]
        al = TJ.live(inv, t + 4 * M15 + 60000, "EURUSD")["alert"]
        self.assertIsNotNone(al)
        self.assertEqual(al["dir"], "down")
        self.assertAlmostEqual(al["entry"], 99.7)
        self.assertGreater(al["sl"], 101.0)

    def test_historique_insuffisant(self):
        bars, t = scenario()
        self.assertIsNone(TJ.live(bars[-50:], t + 4 * M15 + 60000)["alert"])


if __name__ == "__main__":
    unittest.main()
