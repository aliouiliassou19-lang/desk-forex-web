"""Desk Forex V2 : calendrier economique de la semaine (USD, EUR, GBP ; impact fort et moyen).

Source : flux public ForexFactory (JSON, secours XML du meme fournisseur). Il couvre la semaine en cours
(dimanche-samedi) et ne donne pas le chiffre reel. Si les deux flux echouent, le passage precedent est garde.
"""
from __future__ import annotations

import hashlib
import json
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

UTC = timezone.utc
JSON_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
XML_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.xml"
CURRENCIES = ("USD", "EUR", "GBP")
IMPACTS = {"High": "high", "Medium": "medium"}
REFRESH_MS = 3 * 3600 * 1000            # au plus une lecture toutes les 3 h (le flux le demande)


def _get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "desk-forex-v2/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:       # noqa: S310 (adresses fixes en https)
        return r.read(2_000_000)


def _clean(v, n):
    return " ".join(str(v if v is not None else "").split())[:n]


def _event(title, country, when, impact, forecast, previous):
    cur, imp, t = _clean(country, 3).upper(), IMPACTS.get(_clean(impact, 10)), _clean(title, 100)
    if cur not in CURRENCIES or not imp or not t:
        return None
    iso = when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": hashlib.sha1(f"{cur}|{t.lower()}|{iso}".encode()).hexdigest()[:12], "time": iso, "timeMs": int(when.timestamp() * 1000),
            "currency": cur, "event": t, "impact": imp, "forecast": _clean(forecast, 20), "previous": _clean(previous, 20)}


def parse_json(raw: bytes) -> list[dict]:
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, list) or not data:
        raise ValueError("flux JSON vide ou inattendu")
    out = []
    for e in data:
        if not isinstance(e, dict):
            continue
        try:
            when = datetime.fromisoformat(str(e["date"]))
        except (KeyError, ValueError):
            continue
        ev = _event(e.get("title"), e.get("country"), when, e.get("impact"), e.get("forecast"), e.get("previous"))
        if ev:
            out.append(ev)
    return sorted(out, key=lambda x: (x["timeMs"], x["currency"], x["event"]))


def parse_xml(raw: bytes) -> list[dict]:
    root = ET.fromstring(raw)
    items = root.findall("event")
    if not items:
        raise ValueError("flux XML vide ou inattendu")
    out = []
    for e in items:
        g = lambda k: (e.findtext(k) or "").strip()  # noqa: E731
        try:
            d = datetime.strptime(g("date"), "%m-%d-%Y")
            t = datetime.strptime(g("time").lower(), "%I:%M%p")             # heure UTC ; « All Day », « Tentative » ignores
        except ValueError:
            continue
        ev = _event(g("title"), g("country"), d.replace(hour=t.hour, minute=t.minute, tzinfo=UTC), g("impact"), g("forecast"), g("previous"))
        if ev:
            out.append(ev)
    return sorted(out, key=lambda x: (x["timeMs"], x["currency"], x["event"]))


def update(previous: dict | None, now_ms: int, get=_get) -> dict:
    """Relit le flux si la derniere lecture date de plus de 3 h ; sinon garde le precedent.
    -> {"fetchedAt", "fetchedMs", "source", "ok", "error", "events"}"""
    prev = previous if isinstance(previous, dict) and isinstance(previous.get("events"), list) else None
    if prev and now_ms - int(prev.get("fetchedMs") or 0) < REFRESH_MS:
        return prev
    errors = []
    for name, url, parser in (("forexfactory-json", JSON_URL, parse_json), ("forexfactory-xml", XML_URL, parse_xml)):
        try:
            events = parser(get(url))
            return {"fetchedAt": datetime.fromtimestamp(now_ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "fetchedMs": now_ms,
                    "source": name, "ok": True, "error": " ; ".join(errors) or None, "events": events}
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name} : {str(e)[:120] or type(e).__name__}")
    if prev:
        return {**prev, "ok": False, "error": " ; ".join(errors)}
    return {"fetchedAt": None, "fetchedMs": 0, "source": None, "ok": False, "error": " ; ".join(errors), "events": []}


def to_news(cal: dict) -> list[dict]:
    """Format du filtre d'annonces du scanner : {timeMs, currency, event, impact}."""
    return [{"timeMs": e["timeMs"], "currency": e["currency"], "event": e["event"], "impact": e["impact"]} for e in (cal or {}).get("events", [])]
