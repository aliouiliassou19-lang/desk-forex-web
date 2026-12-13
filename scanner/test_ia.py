"""Tests des textes IA (faux client : aucun appel reel, aucun cout)."""
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import ia as I

UTC = timezone.utc
NOW = int(datetime(2026, 12, 9, 9, 0, tzinfo=UTC).timestamp() * 1000)          # 10 h au Benin
T_ALERT = NOW - 30 * 60000

SCAN = {"assets": [
    {"id": "XAUUSD", "name": "Or (XAU/USD)", "dec": 2, "price": 3770.5, "status": "approche", "score": 2, "blocked": None,
     "bias": {"dir": "up", "label": "haussier", "reason": "CHoCH haussier en H4"},
     "levels": [{"label": "Bas Asie", "p": 3754.8}, {"label": "Haut Asie", "p": 3790.0}],
     "tjr": {"state": "en attente d'un sweep"}},
    {"id": "EURUSD", "name": "EUR/USD", "error": "aucune bougie"}],
    "alerts": [{"id": "XAUUSD-1", "asset": "XAUUSD", "name": "Or (XAU/USD)", "dec": 2, "dir": "up", "score": 5, "t": T_ALERT,
                "entry": 3760.0, "sl": 3750.0, "tp": 3790.0, "rr": 3.0, "tp_label": "Haut du range asiatique",
                "zone": {"label": "Support H1", "low": 3754.8, "high": 3759.2}, "sweep": {"label": "Bas asiatique", "level": 3755.0},
                "bias": "CHoCH haussier en H4"}]}
CAL = {"events": [{"timeMs": NOW + 4 * 3600000, "currency": "USD", "event": "CPI y/y", "impact": "high"}]}
FON = {"day": "2026-12-09", "zones": {"USD": {"rate": {"value": 3.89, "date": "2026-12-01"}}},
       "biases": [{"id": "USD", "name": "Dollar (USD)", "label": "haussier", "signals": [{"name": "Banque centrale", "s": 1}], "text": "Fed."},
                  {"id": "OR", "name": "Or", "label": "baissier", "signals": [{"name": "Dollar", "s": -1}], "text": "Dollar fort."}],
       "mood": {"text": "VIX moyen."}}


class FakeClient:
    """Repond selon la demande (reconnue a son schema) ; garde les appels."""
    def __init__(self, answers=None, stop="end_turn", fail=False):
        self.calls, self.answers, self.stop, self.fail = [], answers or {}, stop, fail
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise ConnectionError("réseau coupé")
        assert kw["model"] == "claude-haiku-5-5" and kw["output_config"]["effort"] == "low"
        key = next(iter(kw["output_config"]["format"]["schema"]["properties"]))
        body = self.answers.get(key, {key: []})
        return NS(stop_reason=self.stop, usage=NS(input_tokens=1000, output_tokens=400),
                  content=[NS(type="text", text=json.dumps(body, ensure_ascii=False))])


GOOD = {
    "assets": {"assets": [{"id": "XAUUSD", "lines": ["Biais H4 haussier après un CHoCH.", "Zone à surveiller : support H1 3 754,80 – 3 759,20.",
                                                       "Annonce dangereuse : CPI américain à 14 h 00."]}]},
    "items": {"items": [{"id": "USD", "text": "La Fed a relevé son taux à 3,89 % et l'inflation reste haute : cela soutient le dollar pour l'instant."},
                        {"id": "OR", "text": "Un dollar fort pèse sur l'or ; un repli du dollar ou une hausse de la peur pourrait changer ce biais."}]},
    "alerts": {"alerts": [{"id": "XAUUSD-1", "lines": ["Les règles ont vu une prise du bas asiatique puis un retour en zone H1.",
                                                       "Le scénario est annulé sous 3 750,00, le niveau du stop.",
                                                       "Vérifie la réaction en zone sur MT5 et l'annonce CPI de 14 h 00."]}]},
}


class Textes(unittest.TestCase):
    def test_silver_has_no_gold_bias(self):
        scan = {"assets": [{"id": "XAGUSD", "name": "Argent (XAG/USD)", "dec": 3, "price": 47.7, "levels": []},
                           {"id": "XAUUSD", "name": "Or (XAU/USD)", "dec": 2, "price": 3770.5, "levels": []}], "alerts": []}
        prompt = I.brief_request(scan, CAL, FON, "2026-12-09")["messages"][0]["content"] if isinstance(
            I.brief_request(scan, CAL, FON, "2026-12-09"), dict) else str(I.brief_request(scan, CAL, FON, "2026-12-09"))
        bloc_argent = prompt.split("[XAGUSD]")[1].split("[XAUUSD]")[0]
        self.assertNotIn("Or baissier", bloc_argent)                       # l'argent ne reprend plus le biais de l'or
        self.assertNotIn("Dollar", bloc_argent)
        self.assertIn("Or baissier", prompt.split("[XAUUSD]")[1])

    def test_old_briefing_version_is_rewritten(self):
        c = FakeClient(GOOD)
        doc = I.update(None, NOW, SCAN, CAL, FON, client=c)
        old = json.loads(json.dumps(doc))
        old["briefing"].pop("v")                                           # briefing ecrit avant le changement de strategie
        old["tries"] = {}
        c2 = FakeClient(GOOD)
        doc2 = I.update(old, NOW + 15 * 60000, SCAN, CAL, FON, client=c2)
        self.assertEqual(len(c2.calls), 1)
        self.assertEqual(doc2["briefing"]["v"], I.BRIEF_VERSION)

    def test_three_texts_once(self):
        c = FakeClient(GOOD)
        doc = I.update(None, NOW, SCAN, CAL, FON, client=c)
        self.assertEqual(len(c.calls), 3)
        self.assertEqual(doc["briefing"]["day"], "2026-12-09")
        self.assertEqual(len(doc["briefing"]["assets"]["XAUUSD"]), 3)
        self.assertIn("3,89 %", doc["fondamental"]["items"]["USD"])
        self.assertEqual(len(doc["alerts"]["XAUUSD-1"]), 3)
        self.assertEqual(doc["usage"]["calls"], 3)
        self.assertAlmostEqual(doc["usage"]["usd"], 3 * (1000 * 0.10 + 400 * 0.50) / 1e6, places=6)
        self.assertEqual(doc["errors"], [])
        # le prompt contient les faits des regles, pas d'autre source
        self.assertIn("Bas Asie 3 754,80", c.calls[0]["messages"][0]["content"])
        self.assertNotIn("en attente d'un sweep", c.calls[0]["messages"][0]["content"])  # etat du scanner : pas fige dans le briefing
        self.assertIn("CPI y/y", c.calls[0]["messages"][0]["content"])
        # passage suivant : rien a refaire, aucun appel
        c2 = FakeClient(GOOD)
        doc2 = I.update(json.loads(json.dumps(doc)), NOW + 15 * 60000, SCAN, CAL, FON, client=c2)
        self.assertEqual(c2.calls, [])
        self.assertEqual(doc2["briefing"], doc["briefing"])
        self.assertEqual(doc2["usage"]["calls"], 3)

    def test_guards(self):
        bad = json.loads(json.dumps(GOOD))
        bad["assets"]["assets"][0]["lines"][1] = "Achète maintenant au support, gain assuré."
        bad["items"]["items"][1]["text"] = "Le biais haussier de l'or se renforce nettement avec la peur sur les marchés."   # contredit les regles
        bad["alerts"]["alerts"][0]["lines"] = bad["alerts"]["alerts"][0]["lines"][:2]
        doc = I.update(None, NOW, SCAN, CAL, FON, client=FakeClient(bad))
        self.assertEqual(doc["briefing"], {})
        self.assertEqual(list(doc["fondamental"]["items"]), ["USD"])
        self.assertEqual(doc["alerts"]["XAUUSD-1"], [])                        # notee : pas repayee
        self.assertTrue(any("garde-fous" in e for e in doc["errors"]))
        self.assertTrue(I.BANNED.search("vendez tout"))
        self.assertFalse(I.BANNED.search("Rien n'est garanti : vérifie sur MT5."))

    def test_refusal_error_budget_and_tries(self):
        doc = I.update(None, NOW, SCAN, CAL, FON, client=FakeClient(GOOD, stop="refusal"))
        self.assertEqual(doc["briefing"], {})
        self.assertTrue(all("refus" in e for e in doc["errors"]))
        doc = I.update(None, NOW, SCAN, CAL, FON, client=FakeClient(fail=True))
        self.assertTrue(any("ConnectionError" in e for e in doc["errors"]))
        # 2 essais par jour au plus pour le briefing et le fondamental
        doc = I.update(doc, NOW + 900000, SCAN, CAL, FON, client=FakeClient(fail=True))
        c = FakeClient(GOOD)
        I.update(doc, NOW + 1800000, SCAN, CAL, FON, client=c)
        self.assertEqual(c.calls, [])
        # budget du mois atteint : aucun appel
        full = {"schema": 1, "usage": {"month": "2026-12", "calls": 9, "in": 30_000_000, "out": 0}}
        c = FakeClient(GOOD)
        doc = I.update(full, NOW, SCAN, CAL, FON, client=c)
        self.assertEqual(c.calls, [])
        self.assertTrue(any("budget" in e for e in doc["errors"]))
        # nouveau mois : compteur remis a zero
        self.assertEqual(I.update(full, NOW + 40 * 86400000, {"assets": [], "alerts": []}, None, None)["usage"]["calls"], 0)

    def test_no_key_no_call_and_morning(self):
        import os
        old = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            doc = I.update(None, NOW, SCAN, CAL, FON)
            self.assertEqual(doc["errors"], [])                                # sans cle : textes des regles, sans bruit
            self.assertEqual(doc["usage"]["calls"], 0)
        finally:
            if old is not None:
                os.environ["ANTHROPIC_API_KEY"] = old
        early = int(datetime(2026, 12, 9, 5, 0, tzinfo=UTC).timestamp() * 1000)   # 6 h au Benin : pas encore de briefing
        c = FakeClient(GOOD)
        I.update(None, early, {"assets": SCAN["assets"], "alerts": []}, CAL, None, client=c)
        self.assertEqual(c.calls, [])


if __name__ == "__main__":
    unittest.main()
