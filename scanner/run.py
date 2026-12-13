"""Desk Forex V2 : passage du scanner (lance par .github/workflows/scanner.yml toutes les 15 min pendant les sessions).

1. Telecharge les bougies M15 des 7 actifs (donnees.py).
2. Applique le modele TJR (tjr.py) sur les bougies M15 uniquement : sweep, cassure de structure, FVG, ordre limite.
3. Envoie une notification ntfy pour chaque nouveau setup valide (notif.py, si le secret NTFY_TOPIC existe).
4. Ecrit scanner.json : une carte par actif (avec les bougies du graphique) et les alertes du jour
   (chaque alerte garde sa propre « capture » : bougies, zones, entree, SL et TP au moment de l'alerte).
Aucune IA, aucun ordre. Usage :
  python scanner/run.py --out sortie/scanner.json --previous ancien/scanner.json --news data/annonces.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calendrier as CAL   # noqa: E402
import donnees as D        # noqa: E402
import fondamental as FON  # noqa: E402
import ia as IA            # noqa: E402
import notif as NO         # noqa: E402
import regles as R         # noqa: E402
import tjr as TJ           # noqa: E402

UTC = timezone.utc
CHART_BARS = 160          # bougies M15 envoyees au graphique de chaque carte
SNAPSHOT_BARS = 120       # bougies gardees dans la capture d'une alerte
SCHEMA = 1


def benin_day(ms):
    return datetime.fromtimestamp(ms / 1000 + 3600, UTC).strftime("%Y-%m-%d")


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_news(path):
    """data/annonces.json (robot du calendrier) -> [{timeMs, currency, event, impact}]."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    out = []
    for e in doc.get("events", []) if isinstance(doc, dict) else []:
        try:
            t = int(datetime.fromisoformat(str(e["time"]).replace("Z", "+00:00")).timestamp() * 1000)
        except (KeyError, ValueError):
            continue
        out.append({"timeMs": t, "currency": e.get("currency"), "event": e.get("title", ""), "impact": e.get("impact")})
    return out


def compact(bars, dec):
    r = lambda x: round(x, dec + 1)  # noqa: E731
    return [[b["t"] // 1000, r(b["o"]), r(b["h"]), r(b["l"]), r(b["c"])] for b in bars]


def round_zone(z, dec):
    return {**z, "low": round(z["low"], dec + 1), "high": round(z["high"], dec + 1)}


def build(now_ms, fetched, news, previous=None, assets=D.ASSETS):
    cards, new_alerts, errors = [], [], []
    for a in assets:
        got = fetched.get(a["id"], {"bars": [], "error": "non téléchargé"})
        base = {"id": a["id"], "name": a["name"], "dec": a["dec"], "source": D.SOURCE_NOTE[a["source"]]}
        if got["error"] or not got["bars"]:
            errors.append(f"{a['name']} : {got['error']}")
            cards.append({**base, "error": got["error"] or "aucune bougie", "status": "rien", "score": 0})
            continue
        bars = got["bars"]
        tj = TJ.live(bars, now_ms, a["id"], a.get("crypto", False))          # modele TJR, M15 uniquement (non valide, demo)
        rd = lambda x: None if x is None else round(x, a["dec"])  # noqa: E731
        card = {**base, "price": rd(bars[-1]["c"]), "time": bars[-1]["t"], "alert": None, "blocked": None, "bias": None,
                "zones": [], "status": "valide" if tj["alert"] else ("approche" if tj["stage"] >= 1 else "rien"),
                "score": tj["stage"], "criteria": tj["steps"], "levels": [{**lv, "p": rd(lv["p"])} for lv in tj["levels"]],
                "tjr": {"state": tj["state"], "stats": TJ.stats_txt(a["id"]), "alert": None},
                "chart": compact(bars[-CHART_BARS:], a["dec"]),
                "stale": now_ms - bars[-1]["t"] > 3 * 3600000}                # aucune bougie depuis 3 h (marche ferme ?)
        al = tj["alert"]
        if al:
            z = {"label": "FVG", "low": rd(al["zone"]["low"]), "high": rd(al["zone"]["high"])}
            tja = {"id": f"{a['id']}-tjr-{al['setup_t']}", "strategy": TJ.NOM, "dir": al["dir"], "session": al["kz"],
                   "score": None, "entry": rd(al["entry"]), "sl": rd(al["sl"]), "tp": rd(al["tp"]), "rr": al["rr"],
                   "tp_label": al["tp_label"], "t": now_ms, "setup_t": al["setup_t"], "expires": al["expires"],
                   "exitBy": al["exit_by"], "order": al["order"], "reasons": al["reasons"], "level": rd(al["level"]),
                   "stats": al["stats"]}
            card["tjr"]["alert"] = tja
            new_alerts.append({**tja, "asset": a["id"], "name": a["name"], "dec": a["dec"], "criteria": al["reasons"],
                               "zone": z, "sweep": {"level": tja["level"], "label": "niveau pris (sweep)"},
                               "bias": (card.get("bias") or {}).get("reason", ""),
                               "chart": compact(bars[-SNAPSHOT_BARS:], a["dec"])})
        cards.append(card)
    # alertes du jour (heure du Benin) : celles deja vues + les nouvelles, sans doublon
    today = benin_day(now_ms)
    kept = [x for x in (previous or {}).get("alerts", []) if isinstance(x, dict) and benin_day(x.get("t", 0)) == today]
    ids = {x.get("id") for x in kept}
    alerts = kept + [x for x in new_alerts if x["id"] not in ids]
    alerts.sort(key=lambda x: x["t"], reverse=True)
    return {"schema": SCHEMA, "generatedAt": iso(now_ms), "day": today, "session": R.session_at(now_ms),
            "rules": "modèle TJR seul, bougies M15 : règles figées, testées sur 5 ans, NON validées (démo uniquement)",
            "assets": cards, "alerts": alerts, "errors": errors}


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


def write_json(path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def main(argv=None):
    p = argparse.ArgumentParser(description="Scanner Desk Forex V2 (lecture seule).")
    p.add_argument("--out-dir", default="sortie")
    p.add_argument("--previous-dir", default=None, help="fichiers du passage precedent (branche donnees)")
    p.add_argument("--news", default=None, help="secours : data/annonces.json du site (USD/EUR) si le calendrier est vide")
    p.add_argument("--now", default=None, help="heure UTC de reference (tests)")
    a = p.parse_args(argv)
    now_ms = int(datetime.fromisoformat(a.now.replace("Z", "+00:00")).timestamp() * 1000) if a.now else int(time.time() * 1000)
    prev_dir = Path(a.previous_dir) if a.previous_dir else None
    previous = read_json(prev_dir / "scanner.json") if prev_dir else None
    cal = CAL.update(read_json(prev_dir / "calendrier.json") if prev_dir else None, now_ms)
    fon = FON.update(read_json(prev_dir / "fondamental.json") if prev_dir else None, now_ms)
    news = CAL.to_news(cal) or (load_news(a.news) if a.news else [])
    fetched = D.fetch_all(td_key=os.environ.get("TWELVEDATA_API_KEY", ""))
    doc = build(now_ms, fetched, news, previous)
    outd = Path(a.out_dir)
    outd.mkdir(parents=True, exist_ok=True)
    out = outd / "scanner.json"
    write_json(out, doc)
    write_json(outd / "calendrier.json", cal)
    write_json(outd / "fondamental.json", fon)
    txt = IA.update(read_json(prev_dir / "textes.json") if prev_dir else None, now_ms, doc, cal, fon)
    write_json(outd / "textes.json", txt)
    sujet = os.environ.get("NTFY_TOPIC", "").strip()
    neuves = NO.nouvelles(previous, doc)
    n, errs = NO.envoyer(neuves, sujet)
    print(f"Notifications ntfy : {'sujet non configuré' if not sujet else f'{n} envoyée(s) sur {len(neuves)} nouvelle(s) alerte(s)'}"
          + (f" | erreurs : {' ; '.join(errs)}" if errs else ""))
    u = txt["usage"]
    print(f"Textes IA ({IA.MODEL}) : {u['calls']} appel(s) ce mois, {u['usd']:.4f} $ / {IA.BUDGET_USD:.2f} $"
          + (f" | {' ; '.join(txt['errors'])}" if txt["errors"] else ""))
    print(f"Calendrier : {len(cal['events'])} annonces ({cal.get('source') or 'aucune source'}) | fondamental du {fon['day']}"
          + (f" | erreurs fondamental : {len(fon['errors'])}" if fon.get("errors") else ""))
    for c in doc["assets"]:
        if c.get("error"):
            print(f"{c['name']:18} ERREUR : {c['error']}")
        else:
            print(f"{c['name']:18} statut {c['status']:9} étapes {c['score']}/4 | TJR : {c['tjr']['state']}"
                  + (" ALERTE TJR" if c["tjr"]["alert"] else ""))
    print(f"Alertes du jour : {len(doc['alerts'])} | session : {doc['session'] or 'aucune'} | fichier : {out} ({out.stat().st_size // 1024} Ko)")
    return doc


if __name__ == "__main__":
    main()
