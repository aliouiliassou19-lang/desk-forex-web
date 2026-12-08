"""Tests du calendrier (USD/EUR/GBP) et du fondamental par regles (reponses simulees, aucun acces reseau)."""
import json
import unittest
from datetime import datetime, timezone

import calendrier as C
import fondamental as F

NOW = int(datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc).timestamp() * 1000)
FF = json.dumps([
    {"title": "CPI y/y", "country": "GBP", "date": "2026-12-09T02:00:00-05:00", "impact": "High", "forecast": "3.6%", "previous": "3.7%"},
    {"title": "Core PCE", "country": "USD", "date": "2026-12-08T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.3%"},
    {"title": "PMI", "country": "EUR", "date": "2026-12-08T04:00:00-05:00", "impact": "Medium"},
    {"title": "Retail", "country": "JPY", "date": "2026-12-08T04:00:00-05:00", "impact": "High"},
    {"title": "Speech", "country": "USD", "date": "2026-12-08T04:00:00-05:00", "impact": "Low"},
]).encode()
XML = b"""<?xml version="1.0" encoding="windows-1252"?><weeklyevents>
<event><title>CPI y/y</title><country>GBP</country><date><![CDATA[12-09-2026]]></date><time><![CDATA[7:00am]]></time><impact><![CDATA[High]]></impact><forecast></forecast><previous></previous></event>
<event><title>Lagarde</title><country>EUR</country><date><![CDATA[12-09-2026]]></date><time><![CDATA[Tentative]]></time><impact><![CDATA[High]]></impact><forecast></forecast><previous></previous></event>
</weeklyevents>"""


class Calendrier(unittest.TestCase):
    def test_parse_three_currencies_in_utc(self):
        ev = C.parse_json(FF)
        self.assertEqual([(e["currency"], e["impact"]) for e in ev], [("EUR", "medium"), ("USD", "high"), ("GBP", "high")])
        self.assertEqual(ev[2]["time"], "2026-12-09T07:00:00Z")
        self.assertEqual(C.parse_xml(XML)[0]["id"], ev[2]["id"])           # meme annonce, meme identifiant ; « Tentative » ignore
        self.assertEqual(len(C.parse_xml(XML)), 1)

    def test_update_cache_fallback_and_failure(self):
        calls = []
        def get(url):
            calls.append(url)
            if url == C.JSON_URL:
                raise RuntimeError("HTTP 503")
            return XML
        first = C.update(None, NOW, get)
        self.assertEqual((first["source"], first["ok"]), ("forexfactory-xml", True))
        self.assertIn("HTTP 503", first["error"])
        again = C.update(first, NOW + 3600 * 1000, get)                    # moins de 3 h : pas de nouvelle lecture
        self.assertIs(again, first)
        self.assertEqual(len(calls), 2)
        def down(url):
            raise RuntimeError("panne")
        kept = C.update(first, NOW + 4 * 3600 * 1000, down)
        self.assertFalse(kept["ok"])
        self.assertEqual(kept["events"], first["events"])                  # dernieres bonnes donnees gardees
        self.assertEqual(C.update(None, NOW, down)["events"], [])
        self.assertEqual(C.to_news(first)[0]["event"], "CPI y/y")


def bls_payload():
    cpi = [{"year": "2026", "period": f"M{m:02d}", "value": str(320 + m)} for m in range(1, 10)]
    cpi += [{"year": "2025", "period": f"M{m:02d}", "value": "-" if m == 10 else str(310 + m)} for m in range(1, 13)]
    un = [{"year": "2026", "period": f"M{m:02d}", "value": v} for m, v in ((11, "4.4"), (10, "4.3"), (9, "4.2"), (8, "4.1"))]
    return json.dumps({"Results": {"series": [{"seriesID": "CUUR0000SA0", "data": cpi}, {"seriesID": "LNS14000000", "data": un}]}}).encode()


class Lecteurs(unittest.TestCase):
    def test_bls_missing_month_and_yoy(self):
        b = F.parse_bls(bls_payload())
        self.assertEqual(b["cpi"]["date"], "2026-09")
        self.assertAlmostEqual(b["cpi"]["value"], round(100 * (329 / 319 - 1), 2), places=2)
        self.assertEqual((b["unemp"]["value"], b["unemp_before"]["value"]), (4.4, 4.1))

    def test_boe_csv_and_eurostat(self):
        boe = F.parse_boe(b"DATE,IUDBEDR\n01 Oct 2026,3.75\n07 Dec 2026,4.00\n")
        self.assertEqual([(p["date"], p["value"]) for p in boe], [("2026-10-01", 3.75), ("2026-12-07", 4.0)])
        es = F.parse_eurostat(json.dumps({"dimension": {"time": {"category": {"index": {"2026-10": 0, "2026-11": 1}}}}, "value": {"0": 4.0, "1": 3.7}}).encode())
        self.assertEqual(es[-1], {"date": "2026-11", "value": 3.7})

    def test_trend(self):
        self.assertEqual(F.trend_of([100.0] * 49 + [120.0])["dir"], "up")
        self.assertIsNone(F.trend_of([1.0] * 10))


class Biais(unittest.TestCase):
    def zone(self, rate, rb, cpi, un, ub, bank="la Fed"):
        p = lambda x: None if x is None else {"date": "2026-11", "value": x}  # noqa: E731
        return {"rate": p(rate), "rate_before": p(rb), "cpi": p(cpi), "cpi_before": p(cpi), "unemp": p(un), "unemp_before": p(ub), "bank": bank}

    def test_currency_signals(self):
        hawk = F.currency_bias("USD", self.zone(4.0, 3.5, 3.5, 4.0, 4.2), -0.5)
        self.assertEqual((hawk["label"], hawk["score"]), ("haussier", 4))   # hausse de taux, inflation haute, chomage en baisse, taux reel
        self.assertIn("a monté ses taux", hawk["text"])
        dove = F.currency_bias("EUR", self.zone(2.0, 2.5, 1.5, 6.8, 6.5, "la BCE"), 0.5)
        self.assertEqual((dove["label"], dove["dir"]), ("baissier", "down"))
        flat = F.currency_bias("GBP", self.zone(4.0, None, 2.1, 4.6, 4.6), None)
        self.assertEqual(flat["label"], "neutre")
        self.assertIn("stable", flat["text"])

    def test_mood_and_assets(self):
        self.assertEqual(F.risk_mood({"VIX": {"last": 25.0}})["s"], -1)
        self.assertEqual(F.risk_mood({"VIX": {"last": 13.0}})["s"], 1)
        self.assertEqual(F.risk_mood({})["label"], "inconnu")
        usd_up = {"dir": "up"}
        gold = F.asset_bias("OR", "Or", {"dir": "down"}, {"s": 0}, usd_up, 2.0, None, "or")
        self.assertEqual((gold["label"], gold["score"]), ("baissier", -3))  # tendance, dollar fort, taux reel eleve
        nas = F.asset_bias("NASDAQ", "Nasdaq", {"dir": "up"}, {"s": 1}, usd_up, 1.0, "down", "nasdaq")
        self.assertEqual(nas["label"], "haussier")


class MiseAJour(unittest.TestCase):
    def test_daily_update_keeps_last_known_values(self):
        def get(url, data=None):
            if "newyorkfed" in url:
                return json.dumps({"refRates": [{"effectiveDate": "2026-12-07", "percentRate": 3.89, "targetRateFrom": 3.75, "targetRateTo": 4.0},
                                                {"effectiveDate": "2026-08-01", "percentRate": 3.63}]}).encode()
            if "bls.gov" in url:
                return bls_payload()
            raise RuntimeError("HTTP 503")
        f = F.update(None, NOW, get)
        self.assertEqual(f["zones"]["USD"]["rate"]["value"], 3.89)
        self.assertTrue(f["errors"])
        self.assertEqual(f["biases"][0]["id"], "USD")
        self.assertIn("règles simples", f["method"])
        prev = {**f, "zones": {**f["zones"], "GBP": {"rate": {"date": "2026-11-06", "value": 4.0}, "bank": "la Banque d'Angleterre"}}}
        f2 = F.update(prev, NOW + 4 * 3600 * 1000, get)                    # meme jour, erreurs, > 3 h : nouvel essai
        self.assertEqual(f2["zones"]["GBP"]["rate"]["value"], 4.0)          # valeur gardee
        self.assertIs(F.update(f2, NOW + 5 * 3600 * 1000, get), f2)         # < 3 h apres l'essai : pas de nouvelle lecture


if __name__ == "__main__":
    unittest.main()
