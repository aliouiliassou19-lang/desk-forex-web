"""Tests des notifications ntfy (aucun envoi reel : faux reseau)."""
import json
import unittest

import notif as N

ALERTE = {"id": "XAUUSD-tjr-1", "asset": "XAUUSD", "name": "Or (XAU/USD)", "dec": 2, "dir": "up", "entry": 3857.18,
          "sl": 3835.84, "tp": 3899.88, "rr": 2.0, "expires": 1765644300000, "exitBy": 1765645200000}


class FausseReponse:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Notif(unittest.TestCase):
    def test_seulement_les_nouvelles(self):
        prev = {"alerts": [{"id": "XAUUSD-tjr-1"}]}
        doc = {"alerts": [ALERTE, {**ALERTE, "id": "EURUSD-tjr-2"}]}
        self.assertEqual([a["id"] for a in N.nouvelles(prev, doc)], ["EURUSD-tjr-2"])
        self.assertEqual(len(N.nouvelles(None, doc)), 2)

    def test_message_francais(self):
        m = N.message(ALERTE)
        self.assertEqual(m["title"], "TJR · Or (XAU/USD) : ACHAT limite")
        self.assertIn("Entrée 3 857,18 · Stop 3 835,84 · Objectif 3 899,88 (2,0 R)", m["message"])
        self.assertIn("valable jusqu'à 17:45, sortie forcée à 18:00", m["message"])
        self.assertIn("démo uniquement", m["message"])
        self.assertEqual(N.message({**ALERTE, "dir": "down"})["title"], "TJR · Or (XAU/USD) : VENTE limite")

    def test_envoi_json_et_sujet_secret(self):
        vus = []
        def ouvrir(req, timeout):
            vus.append(json.loads(req.data.decode("utf-8")))
            return FausseReponse(200)
        n, err = N.envoyer([ALERTE], "sujet-test", ouvrir)
        self.assertEqual((n, err), (1, []))
        self.assertEqual(vus[0]["topic"], "sujet-test")
        self.assertEqual(vus[0]["priority"], 4)

    def test_sans_sujet_rien_n_est_envoye(self):
        def ouvrir(req, timeout):
            raise AssertionError("ne doit pas etre appele")
        self.assertEqual(N.envoyer([ALERTE], "", ouvrir), (0, []))

    def test_erreur_reseau_ne_bloque_pas(self):
        def ouvrir(req, timeout):
            raise OSError("pas de reseau")
        n, err = N.envoyer([ALERTE, {**ALERTE, "id": "b"}], "s", ouvrir)
        self.assertEqual(n, 0)
        self.assertEqual(len(err), 2)


if __name__ == "__main__":
    unittest.main()
