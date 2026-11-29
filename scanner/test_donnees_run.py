"""Tests du telechargement (reponses simulees) et du passage complet du scanner (aucun acces reseau)."""
import unittest
from datetime import datetime, timezone

import donnees as D
import regles as R
import run as RUN
from test_regles import DAY0, scenario

KEY = "FAUSSECLE42"


def td_payload(bars):
    return {"status": "ok", "values": [{"datetime": datetime.fromtimestamp(b["t"] / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                                        "open": str(b["o"]), "high": str(b["h"]), "low": str(b["l"]), "close": str(b["c"])} for b in reversed(bars)]}


def yahoo_payload(bars):
    q = {k: [b[k[0]] for b in bars] for k in ("open", "high", "low", "close")}
    q["close"][3] = None                                                # Yahoo laisse parfois des trous
    return {"chart": {"result": [{"timestamp": [b["t"] // 1000 for b in bars], "indicators": {"quote": [q]}}], "error": None}}


class Downloads(unittest.TestCase):
    def test_parse_both_sources(self):
        bars = scenario()[-40:]
        td = D.parse_twelvedata(td_payload(bars))
        self.assertEqual(len(td), 40)
        self.assertEqual(td[0], {k: (float(v) if k != "t" else v) for k, v in bars[0].items()})
        y = D.parse_yahoo(yahoo_payload(bars))
        self.assertEqual(len(y), 39)
        self.assertEqual(y[-1]["c"], bars[-1]["c"])
        with self.assertRaises(RuntimeError):
            D.parse_twelvedata({"status": "error", "message": "This symbol is available starting with the Grow plan"})
        with self.assertRaises(RuntimeError):
            D.parse_yahoo({"chart": {"result": None, "error": {"description": "No data found"}}})

    def test_weekend_bars_removed_except_crypto(self):
        sat = int(datetime(2026, 11, 28, 12, tzinfo=timezone.utc).timestamp() * 1000)
        sun_eve = int(datetime(2026, 11, 29, 22, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertFalse(D.market_open_bar(sat, False))
        self.assertTrue(D.market_open_bar(sat, True))
        self.assertTrue(D.market_open_bar(sun_eve, False))

    def test_fetch_all_errors_and_key_hidden(self):
        bars = scenario()
        calls = []

        def get(url):
            calls.append(url)
            if "GBP" in url:
                return {"status": "error", "message": f"quota dépassé apikey={KEY}"}
            if "query1.finance.yahoo.com" in url:
                return yahoo_payload(bars)
            return td_payload(bars)
        out = D.fetch_all(td_key=KEY, get=get, pause=lambda s: None)
        self.assertEqual(len(calls), 7)
        self.assertEqual(sum("twelvedata" in u for u in calls), 4)         # 4 credits Twelve Data par passage
        self.assertIn("***", out["GBPUSD"]["error"])
        self.assertNotIn(KEY, out["GBPUSD"]["error"])
        self.assertTrue(out["NAS100"]["bars"] and out["EURUSD"]["bars"])
        nokey = D.fetch_all(td_key="", get=get, pause=lambda s: None)
        self.assertIn("TWELVEDATA_API_KEY", nokey["EURUSD"]["error"])


class Run(unittest.TestCase):
    NOW = DAY0 + 11 * R.H1 + 15 * 60000

    def fetched(self):
        bars = scenario()
        out = {a["id"]: {"bars": bars, "error": None, "source": a["source"]} for a in D.ASSETS}
        out["XAGUSD"] = {"bars": [], "error": "HTTP 503", "source": "yahoo"}
        return out

    def test_cards_alerts_and_snapshot(self):
        news = [{"timeMs": self.NOW + 10 * 60000, "currency": "GBP", "event": "BoE", "impact": "high"}]
        doc = RUN.build(self.NOW, self.fetched(), news)
        self.assertEqual(len(doc["assets"]), 7)
        by = {c["id"]: c for c in doc["assets"]}
        self.assertEqual(by["XAGUSD"]["error"], "HTTP 503")
        self.assertIsNone(by["GBPUSD"]["alert"])                            # annonce BoE : GBP/USD bloque
        self.assertIsNotNone(by["EURUSD"]["alert"])
        self.assertEqual(len(by["EURUSD"]["chart"]), RUN.CHART_BARS)
        self.assertEqual(len(doc["alerts"]), 5)                             # 7 actifs - argent (erreur) - GBP (annonce)
        al = doc["alerts"][0]
        self.assertEqual(len(al["chart"]), RUN.SNAPSHOT_BARS)
        self.assertTrue({"entry", "sl", "tp", "rr", "zone", "criteria", "bias"} <= set(al))
        self.assertEqual(doc["day"], "2026-11-30")
        self.assertIn("non encore testées", doc["rules"])

    def test_alerts_of_the_day_are_kept_without_duplicates(self):
        first = RUN.build(self.NOW, self.fetched(), [])
        again = RUN.build(self.NOW + 15 * 60000, self.fetched(), [], previous=first)
        self.assertEqual(len(again["alerts"]), len(first["alerts"]))
        nextday = RUN.build(self.NOW + 86400000, {}, [], previous=first)
        self.assertEqual(nextday["alerts"], [])                             # nouveau jour : liste remise a zero

    def test_load_news(self):
        import json, tempfile, os
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "annonces.json")
            __import__("pathlib").Path(p).write_text(encoding="utf-8", data=json.dumps({"events": [{"time": "2026-11-30T13:30:00Z", "currency": "USD", "title": "NFP", "impact": "high"}]}))
            self.assertEqual(RUN.load_news(p), [{"timeMs": DAY0 + 13 * R.H1 + 30 * 60000, "currency": "USD", "event": "NFP", "impact": "high"}])
        self.assertEqual(RUN.load_news("absent.json"), [])


if __name__ == "__main__":
    unittest.main()
