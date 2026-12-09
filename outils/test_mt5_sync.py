"""Tests de l'envoi des trades MT5 vers le journal (faux terminal, faux Supabase : aucun acces reel)."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import mt5_sync as S

UTC = timezone.utc
T0 = int(datetime(2026, 12, 8, 14, 35, tzinfo=UTC).timestamp() * 1000)   # 14 h 35 UTC : Londres + New York


class Calculs(unittest.TestCase):
    def test_r_multiple(self):
        self.assertEqual(S.r_multiple("buy", 1.1000, 1.1030, 1.0985), 2.0)
        self.assertEqual(S.r_multiple("sell", 2400.0, 2405.0, 2410.0), -0.5)
        self.assertIsNone(S.r_multiple("buy", 1.1, 1.2, None))
        self.assertIsNone(S.r_multiple("buy", 1.1, 1.2, 1.1))

    def test_sessions(self):
        at = lambda h, m=0, mo=12: int(datetime(2026, mo, 8, h, m, tzinfo=UTC).timestamp() * 1000)  # noqa: E731
        self.assertEqual(S.session_of(at(14, 35)), "Londres + New York")
        self.assertEqual(S.session_of(at(10)), "Londres")
        self.assertEqual(S.session_of(at(20)), "New York")
        self.assertEqual(S.session_of(at(3)), "Asie")
        self.assertEqual(S.session_of(at(23)), "Hors session")
        self.assertEqual(S.session_of(at(7, 30, mo=7)), "Londres")              # heure d'ete

    def test_row(self):
        p = {"ticket": 123, "symbol": "EURUSDm", "side": "buy", "volume": 0.1, "openTime": T0, "closeTime": T0 + 95 * 60000,
             "openPrice": 1.1, "closePrice": 1.103, "sl": 1.0985, "tp": 1.106, "profit": 30.0, "commission": 0.7, "swap": 0}
        r = S.to_row(p, "998877")
        self.assertEqual((r["account"], r["ticket"], r["open_time"], r["duration_min"], r["r_multiple"], r["session"]),
                         ("998877", 123, "2026-12-08T14:35:00Z", 95, 2.0, "Londres + New York"))
        self.assertEqual(list(S.batches(list(range(450)), 200))[-1], list(range(400, 450)))


class Envoi(unittest.TestCase):
    CFG = {"supabaseUrl": "https://x.supabase.co", "anonKey": "sb_publishable_test", "ingestKey": "k" * 64}

    def test_send_batches_and_errors(self):
        calls = []
        def post(body):
            calls.append(body)
            return 200, str(len(body["p_trades"]))
        self.assertEqual(S.send(self.CFG, [{"ticket": i} for i in range(450)], post), 450)
        self.assertEqual([len(c["p_trades"]) for c in calls], [200, 200, 50])
        self.assertEqual(calls[0]["p_key"], "k" * 64)
        with self.assertRaises(RuntimeError) as e:
            S.send(self.CFG, [{"ticket": 1}], lambda b: (403, json.dumps({"message": "cle d'envoi inconnue"})))
        self.assertIn("cle d'envoi inconnue", str(e.exception))


def deal(pid, entry, t, price, typ=0, vol=0.1, profit=0.0, symbol="XAUUSDm"):
    return NS(type=typ, position_id=pid, entry=entry, time=t, price=price, volume=vol, commission=0.0, fee=0.0, swap=0.0,
              profit=profit, symbol=symbol, magic=0)


class FakeMT5:
    """Terminal factice : il ne connait QUE des fonctions de lecture (aucun envoi d'ordre possible)."""
    def __init__(self):
        self.closed = False
        t = int(datetime(2026, 12, 8, 14, 40, tzinfo=UTC).timestamp())
        self._deals = [deal(1, 0, t, 2400.0), deal(1, 1, t + 1800, 2410.0, typ=1, profit=100.0),     # fermee
                       deal(2, 0, t + 60, 2401.0)]                                                     # encore ouverte
        self._orders = {1: [NS(time_setup=t, sl=2395.0, tp=2420.0)]}
    def initialize(self, **kw): return True
    def last_error(self): return (1, "Success")
    def account_info(self): return NS(login=998877)
    def symbol_info_tick(self, s): return None
    def symbols_get(self): return []
    def history_deals_get(self, a, b): return self._deals
    def history_orders_get(self, position): return self._orders.get(position, [])
    def shutdown(self): self.closed = True


class Passage(unittest.TestCase):
    def test_dry_run_and_real_run(self):
        with tempfile.TemporaryDirectory() as d:
            cfgp, statep = Path(d) / "c.json", Path(d) / "s.json"
            cfgp.write_text(json.dumps(Envoi.CFG), encoding="utf-8")
            sent = []
            with mock.patch.object(S, "CONFIG_PATH", cfgp), mock.patch.object(S, "STATE_PATH", statep), \
                 mock.patch.object(S, "send", lambda cfg, rows: sent.extend(rows) or len(rows)):
                m = FakeMT5()
                self.assertEqual(S.main(["--dry-run"], mt5=m, now=datetime(2026, 12, 8, 20, tzinfo=UTC)), 0)
                self.assertTrue(m.closed)
                self.assertEqual(sent, [])                                  # essai a blanc : rien d'envoye
                self.assertFalse(statep.exists())
                self.assertEqual(S.main([], mt5=FakeMT5(), now=datetime(2026, 12, 8, 20, tzinfo=UTC)), 0)
            self.assertEqual(len(sent), 1)                                   # seule la position fermee
            r = sent[0]
            self.assertEqual((r["side"], r["r_multiple"], r["duration_min"], r["account"]), ("buy", 2.0, 30, "998877"))
            st = json.loads(statep.read_text(encoding="utf-8"))
            self.assertEqual(st["last_count"], 1)

    def test_no_order_function_is_ever_called(self):
        src = Path(S.__file__).read_text(encoding="utf-8")
        for forbidden in ("order_send", "order_check", "positions_get", "Close("):
            self.assertNotIn(forbidden, src)


if __name__ == "__main__":
    unittest.main()
