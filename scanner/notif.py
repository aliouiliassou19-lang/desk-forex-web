"""Notifications ntfy : un message sur le telephone pour chaque NOUVEAU setup TJR valide (ordre limite pret).

Le robot passe toutes les 15 min ; une alerte deja presente au passage precedent (meme id) n'est pas renvoyee.
Le sujet ntfy est secret (secret GitHub NTFY_TOPIC, jamais dans le depot public) : sans lui, rien n'est envoye.
Aucun ordre n'est passe : la notification previent seulement.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta, timezone

SERVEUR = "https://ntfy.sh"
SITE = "https://aliouiliassou19-lang.github.io/desk-forex-web/app/#aujourdhui"
MAX_PAR_PASSAGE = 6
BENIN = timezone(timedelta(hours=1))


def fr(v, dec):
    return "?" if v is None else f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")


def hm(ms):
    return "?" if not ms else datetime.fromtimestamp(ms / 1000, BENIN).strftime("%H:%M")


def nouvelles(previous, doc):
    """Alertes du passage actuel absentes du passage precedent."""
    vues = {a.get("id") for a in (previous or {}).get("alerts", []) if isinstance(a, dict)}
    return [a for a in doc.get("alerts", []) if a.get("id") not in vues]


def message(a):
    achat = a.get("dir") == "up"
    dec = a.get("dec", 2)
    return {
        "title": f"TJR · {a.get('name', a.get('asset', '?'))} : {'ACHAT' if achat else 'VENTE'} limite",
        "message": (f"Entrée {fr(a.get('entry'), dec)} · Stop {fr(a.get('sl'), dec)} · Objectif {fr(a.get('tp'), dec)}"
                    f" ({fr(a.get('rr', 2), 1)} R)\n"
                    f"Ordre valable jusqu'à {hm(a.get('expires'))}, sortie forcée à {hm(a.get('exitBy'))} (heure du Bénin).\n"
                    "Stratégie non validée : démo uniquement, vérifie sur MT5."),
        "tags": ["chart_with_upwards_trend" if achat else "chart_with_downwards_trend"],
        "priority": 4,
        "click": SITE,
    }


def envoyer(alertes, sujet, ouvrir=urllib.request.urlopen):
    """Envoie les alertes a ntfy. Renvoie (nombre envoye, erreurs). Une erreur ne bloque jamais le scanner."""
    if not sujet or not alertes:
        return 0, []
    n, erreurs = 0, []
    for a in alertes[:MAX_PAR_PASSAGE]:
        corps = json.dumps({"topic": sujet, **message(a)}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(SERVEUR, data=corps, method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "desk-forex-scanner"})
        try:
            with ouvrir(req, timeout=15) as r:
                if 200 <= r.status < 300:
                    n += 1
                else:
                    erreurs.append(f"{a.get('id')} : HTTP {r.status}")
        except Exception as e:  # noqa: BLE001 - reseau : on note et on continue
            erreurs.append(f"{a.get('id')} : {type(e).__name__}")
    return n, erreurs
