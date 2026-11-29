"""Desk Forex V2 : telechargement des bougies M15 (lecture seule).

Sources (verifiees le 29/11/2026 avec le plan gratuit) :
- Twelve Data (cle TWELVEDATA_API_KEY) : EUR/USD, GBP/USD, XAU/USD, BTC/USD. 1 credit par actif et par passage,
  limite 8 par minute et 800 par jour. XAG/USD et WTI/USD sont reserves aux offres payantes.
- Yahoo Finance (API publique des graphiques, celle qu'utilise yfinance ; non officielle) : argent (SI=F),
  petrole WTI (CL=F), Nasdaq 100 (NQ=F). Ce sont des contrats a terme : leurs prix different un peu des CFD
  de ton courtier. Historique M15 limite a 60 jours.
Seules les bougies M15 sont telechargees ; H1 et H4 sont reconstruites dans regles.py.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UTC = timezone.utc
M15 = 15 * 60000
USER_AGENT = "Mozilla/5.0 (desk-forex-scanner)"

# id, nom affiche, source, symbole chez la source, devises (filtre des annonces), decimales, crypto (ouvert le week-end)
ASSETS = [
    {"id": "EURUSD", "name": "EUR/USD", "source": "twelvedata", "symbol": "EUR/USD", "currencies": ["EUR", "USD"], "dec": 5},
    {"id": "GBPUSD", "name": "GBP/USD", "source": "twelvedata", "symbol": "GBP/USD", "currencies": ["GBP", "USD"], "dec": 5},
    {"id": "XAUUSD", "name": "Or (XAU/USD)", "source": "twelvedata", "symbol": "XAU/USD", "currencies": ["USD"], "dec": 2},
    {"id": "XAGUSD", "name": "Argent (XAG/USD)", "source": "yahoo", "symbol": "SI=F", "currencies": ["USD"], "dec": 3},
    {"id": "USOIL", "name": "Pétrole WTI", "source": "yahoo", "symbol": "CL=F", "currencies": ["USD"], "dec": 2},
    {"id": "BTCUSD", "name": "BTC/USD", "source": "twelvedata", "symbol": "BTC/USD", "currencies": ["USD"], "dec": 1, "crypto": True},
    {"id": "NAS100", "name": "Nasdaq 100", "source": "yahoo", "symbol": "NQ=F", "currencies": ["USD"], "dec": 1},
]
SOURCE_NOTE = {
    "twelvedata": "Twelve Data (prix moyen du marché)",
    "yahoo": "Yahoo Finance (contrat à terme : écart possible avec le CFD de ton courtier)",
}


def scrub(msg, key):
    return str(msg).replace(key, "***") if key else str(msg)


def _get_json(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:            # noqa: S310 (adresses fixes en https)
            return json.loads(r.read(5_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read(200_000).decode("utf-8", "replace"))
        except ValueError:
            raise RuntimeError(f"HTTP {e.code}") from None


def market_open_bar(t_ms: int, crypto: bool) -> bool:
    """Ecarte les bougies du week-end (forex, metaux, petrole, indices) : du samedi au dimanche 21 h UTC."""
    if crypto:
        return True
    d = datetime.fromtimestamp(t_ms / 1000, UTC)
    return not (d.weekday() == 5 or (d.weekday() == 6 and d.hour < 21))


# ------------------------------------------------------------------ Twelve Data
def parse_twelvedata(payload) -> list[dict]:
    if not isinstance(payload, dict) or payload.get("status") != "ok" or not isinstance(payload.get("values"), list):
        msg = payload.get("message") if isinstance(payload, dict) else "réponse inattendue"
        raise RuntimeError(str(msg)[:200])
    out = []
    for v in payload["values"]:
        try:
            t = int(datetime.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC).timestamp() * 1000)
            out.append({"t": t, "o": float(v["open"]), "h": float(v["high"]), "l": float(v["low"]), "c": float(v["close"])})
        except (KeyError, ValueError, TypeError):
            continue
    return sorted(out, key=lambda b: b["t"])


def fetch_twelvedata(symbol, key, size=2000, get=_get_json):
    qs = urllib.parse.urlencode({"symbol": symbol, "interval": "15min", "outputsize": size, "timezone": "UTC", "apikey": key})
    try:
        return parse_twelvedata(get("https://api.twelvedata.com/time_series?" + qs))
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(scrub(e, key)) from None


# ------------------------------------------------------------------ Yahoo Finance
def parse_yahoo(payload) -> list[dict]:
    try:
        res = payload["chart"]["result"][0]
        ts, q = res["timestamp"], res["indicators"]["quote"][0]
    except (KeyError, IndexError, TypeError):
        err = (payload or {}).get("chart", {}).get("error") if isinstance(payload, dict) else None
        raise RuntimeError(str((err or {}).get("description", "réponse inattendue"))[:200]) from None
    out = []
    for i, t in enumerate(ts):
        o, h, l, c = (q.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c):
            continue
        tm = int(t) * 1000
        out.append({"t": tm - tm % M15, "o": float(o), "h": float(h), "l": float(l), "c": float(c)})
    dedup = {}
    for b in out:
        dedup[b["t"]] = b
    return [dedup[k] for k in sorted(dedup)]


def fetch_yahoo(symbol, days=30, get=_get_json):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?interval=15m&range={days}d"
    return parse_yahoo(get(url))


# ------------------------------------------------------------------ tous les actifs
def fetch_all(assets=ASSETS, td_key="", get=_get_json, pause=time.sleep):
    """-> {id: {"bars": [...], "error": None|str, "source": str}}. Les bougies en cours (la derniere) sont gardees."""
    out = {}
    td_count = 0
    for a in assets:
        try:
            if a["source"] == "twelvedata":
                if not td_key:
                    raise RuntimeError("pas de clé TWELVEDATA_API_KEY")
                if td_count and td_count % 7 == 0:
                    pause(61)                                        # limite gratuite : 8 demandes par minute
                bars = fetch_twelvedata(a["symbol"], td_key, get=get)
                td_count += 1
            else:
                bars = fetch_yahoo(a["symbol"], get=get)
            bars = [b for b in bars if market_open_bar(b["t"], a.get("crypto", False))]
            out[a["id"]] = {"bars": bars, "error": None if bars else "aucune bougie", "source": a["source"]}
        except Exception as e:  # noqa: BLE001
            out[a["id"]] = {"bars": [], "error": scrub(e, td_key)[:200], "source": a["source"]}
    return out
