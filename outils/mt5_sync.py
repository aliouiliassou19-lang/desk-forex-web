"""Desk Forex V2 : envoi automatique des trades CLOTURES de MT5 vers le journal (Supabase).

LECTURE SEULE : le script lit l'historique du terminal MT5 deja ouvert ; il ne passe JAMAIS d'ordre
et n'a besoin d'aucun mot de passe MT5. Il envoie les trades avec la « cle d'envoi » (fonction
ingest_trades), qui peut seulement ajouter ou mettre a jour des trades : ni les lire, ni les effacer.

Configuration locale (ignoree par Git) : outils/mt5_sync_config.json
  {"supabaseUrl": "...", "anonKey": "sb_publishable_...", "ingestKey": "...", "label": "PC MT5"}
Usage :
  python outils/mt5_sync.py              # envoie les trades fermes depuis le dernier passage (3 jours de recouvrement)
  python outils/mt5_sync.py --days 90    # renvoie les 90 derniers jours
  python outils/mt5_sync.py --dry-run    # montre ce qui serait envoye, sans rien envoyer
Lance par le Planificateur de taches de Windows toutes les 15 minutes quand le PC est allume.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mt5_export import build_closed_positions, detect_offset_hours  # noqa: E402  (code deja teste)

UTC = timezone.utc
CONFIG_PATH = HERE / "mt5_sync_config.json"
STATE_PATH = HERE / "mt5_sync_state.json"
LONDON, NEW_YORK = ZoneInfo("Europe/London"), ZoneInfo("America/New_York")
BATCH = 200
OVERLAP_DAYS = 3                  # on renvoie toujours les 3 derniers jours (mise a jour sans doublon)
FIRST_DAYS = 90                   # premier passage : 90 jours d'historique


# ------------------------------------------------------------------ calculs (fonctions pures, testees)
def session_of(ms: int) -> str:
    """Session a l'ouverture du trade (heure d'ete geree)."""
    dt = datetime.fromtimestamp(ms / 1000, UTC)
    lon, ny = dt.astimezone(LONDON), dt.astimezone(NEW_YORK)
    in_lon = 8 * 60 <= lon.hour * 60 + lon.minute < 16 * 60 + 30
    in_ny = 8 * 60 <= ny.hour * 60 + ny.minute < 17 * 60
    if in_lon and in_ny:
        return "Londres + New York"
    if in_lon:
        return "Londres"
    if in_ny:
        return "New York"
    return "Asie" if dt.hour < 8 else "Hors session"


def r_multiple(side, open_price, close_price, sl):
    """Resultat en R d'apres les prix : (sortie - entree) / (entree - stop de depart). None sans stop."""
    if not sl or not open_price:
        return None
    risk = abs(open_price - sl)
    if risk <= 0:
        return None
    move = (close_price - open_price) if side == "buy" else (open_price - close_price)
    return round(move / risk, 2)


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_row(p: dict, account: str) -> dict:
    """Position fermee (format de mt5_export) -> ligne du journal."""
    return {
        "account": account, "ticket": int(p["ticket"]), "symbol": p["symbol"], "side": p["side"], "volume": p["volume"],
        "open_time": iso(p["openTime"]), "close_time": iso(p["closeTime"]),
        "open_price": round(p["openPrice"], 6), "close_price": round(p["closePrice"], 6),
        "sl": p.get("sl"), "tp": p.get("tp"), "profit": p["profit"], "commission": p.get("commission", 0), "swap": p.get("swap", 0),
        "r_multiple": r_multiple(p["side"], p["openPrice"], p["closePrice"], p.get("sl")),
        "duration_min": max(0, round((p["closeTime"] - p["openTime"]) / 60000)),
        "session": session_of(p["openTime"]),
    }


def batches(rows, n=BATCH):
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


# ------------------------------------------------------------------ envoi
def send(cfg: dict, rows: list, post=None) -> int:
    """Envoie par paquets ; -> nombre de trades enregistres. Leve une erreur claire si la cle est refusee."""
    url = cfg["supabaseUrl"].rstrip("/") + "/rest/v1/rpc/ingest_trades"
    def default_post(body):
        req = urllib.request.Request(url, method="POST", data=json.dumps(body).encode(),
                                     headers={"apikey": cfg["anonKey"], "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:          # noqa: S310 (adresse du projet en https)
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
    post = post or default_post
    total = 0
    for part in batches(rows):
        status, text = post({"p_key": cfg["ingestKey"], "p_trades": part})
        if status != 200:
            try:
                msg = json.loads(text).get("message", text)
            except ValueError:
                msg = text
            raise RuntimeError(f"Supabase a refuse l'envoi (HTTP {status}) : {str(msg)[:200]}")
        total += int(text or 0)
    return total


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def main(argv=None, mt5=None, now=None):
    p = argparse.ArgumentParser(description="Envoi des trades MT5 fermes vers le journal (lecture seule).")
    p.add_argument("--days", type=int, default=None, help="jours d'historique a renvoyer (par defaut : depuis le dernier passage)")
    p.add_argument("--dry-run", action="store_true", help="montre ce qui serait envoye, sans rien envoyer")
    a = p.parse_args(argv)
    cfg = load_json(CONFIG_PATH, {})
    missing = [k for k in ("supabaseUrl", "anonKey", "ingestKey") if not cfg.get(k)]
    if missing and not a.dry_run:
        print("Configuration incomplete dans outils/mt5_sync_config.json :", ", ".join(missing)); return 2
    if mt5 is None:
        import MetaTrader5 as mt5  # noqa: N813  (lu seulement ici : le module n'est pas necessaire aux tests)
    now = now or datetime.now(UTC)
    state = load_json(STATE_PATH, {})
    if not mt5.initialize(timeout=60000):
        print("MT5 indisponible (terminal ferme ?) :", mt5.last_error()); return 1
    try:
        acc = mt5.account_info()
        account = str(acc.login) if acc else "inconnu"
        offset = detect_offset_hours(mt5)
        if offset is None:
            offset = state.get("offset_h", 0)                 # marche ferme : dernier decalage connu
        if a.days is not None:
            since = now - timedelta(days=a.days)
        elif state.get("last_ok"):
            since = datetime.fromisoformat(state["last_ok"]) - timedelta(days=OVERLAP_DAYS)
        else:
            since = now - timedelta(days=FIRST_DAYS)
        frm = since + timedelta(hours=offset)                 # heure du serveur MT5
        to = now + timedelta(hours=offset) + timedelta(days=1)
        deals = mt5.history_deals_get(frm, to) or []
        positions = build_closed_positions(deals, lambda pid: mt5.history_orders_get(position=pid), offset)
    finally:
        mt5.shutdown()                                        # aucun ordre n'a ete passe : lecture seulement
    rows = [to_row(x, account) for x in positions]
    print(f"{now:%Y-%m-%d %H:%M} UTC | compte {account} | trades fermes depuis le {since:%Y-%m-%d} : {len(rows)}"
          f" | sans stop (R inconnu) : {sum(r['r_multiple'] is None for r in rows)}")
    if a.dry_run:
        for r in rows[-5:]:
            print(f"  {r['close_time']} {r['symbol']:10} {r['side']:4} {r['volume']} lots  P&L {r['profit']:+.2f}  R {r['r_multiple']}  {r['session']}")
        return 0
    n = send(cfg, rows) if rows else 0
    state.update(last_ok=now.isoformat(), offset_h=offset, last_count=n)
    STATE_PATH.write_text(json.dumps(state, indent=1), encoding="utf-8")
    print(f"Envoyes au journal : {n}")
    return 0


if __name__ == "__main__":
    # --log : ecrit dans outils/mt5_sync.log (lance sans fenetre par le Planificateur, avec pythonw.exe)
    if "--log" in sys.argv:
        sys.argv.remove("--log")
        log = open(HERE / "mt5_sync.log", "a", encoding="utf-8")      # noqa: SIM115
        sys.stdout = sys.stderr = log
    try:
        code = main()
    except Exception as e:  # noqa: BLE001  (message clair dans le journal)
        print("Erreur :", e); code = 1
    sys.stdout.flush()
    sys.exit(code)
