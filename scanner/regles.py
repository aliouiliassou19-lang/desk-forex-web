"""Desk Forex V2 : moteur de regles du scanner (regles FIXES et testables, aucune IA).

Style intraday : biais en H4, zones en H1, declencheur en M15. Toutes les bougies sont des dicts
{"t": ms UTC (ouverture), "o", "h", "l", "c"}, en ordre chronologique. H1 et H4 sont reconstruites a partir des M15.

Regles (resume) :
- Structure : sommets/creux confirmes (k bougies de chaque cote), BOS (cassure dans le sens de la tendance)
  et CHoCH (premiere cassure contre la tendance), en cloture. Aucun regard vers le futur : un sommet n'est
  connu que k bougies apres sa formation.
- Zones : supports/resistances de swing H1/H4, order blocks (derniere bougie opposee avant un BOS/CHoCH
  impulsif), FVG (trou entre la meche de la bougie i-1 et celle de i+1), liquidite (plus haut/bas de la
  veille, range asiatique, egalites de sommets/creux).
- Setup valide = prise de liquidite + CHoCH en M15 dans le sens du biais H4 + retour dans une zone H1.
- Score de confluence 0-5 : biais H4 net, prise de liquidite, CHoCH M15, retour en zone H1, zone en confluence
  (zone H1 dans une zone H4, ou order block et FVG superposes). Alerte seulement si setup valide et score >= 3.
- Entree au bord de la zone, SL derriere la zone (ou la meche de la prise de liquidite) + 0,25 ATR H1,
  TP sur la premiere liquidite opposee a RR >= 2, sinon a 2 R.
- Aucune alerte hors des sessions de Londres et New York, ni 30 min avant/apres une annonce forte sur une
  devise de l'actif.
Educatif : le scanner decrit ce que les regles detectent, il ne passe aucun ordre.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc
M15, H1, H4 = 15 * 60000, 60 * 60000, 240 * 60000
K_SWING = {"M15": 2, "H1": 2, "H4": 2}
SWEEP_LOOKBACK = 24            # bougies M15 (6 h) pour chercher une prise de liquidite
NEWS_WINDOW_MIN = 30
LONDON, NEW_YORK = ZoneInfo("Europe/London"), ZoneInfo("America/New_York")


# ------------------------------------------------------------------ bougies
def resample(bars: list[dict], step_ms: int) -> list[dict]:
    """Regroupe des bougies M15 en bougies plus longues alignees sur l'heure UTC (H4 : 0 h, 4 h, 8 h...).
    La derniere bougie est gardee meme incomplete ("partial": True)."""
    out, cur = [], None
    for b in bars:
        start = b["t"] - b["t"] % step_ms
        if cur is None or cur["t"] != start:
            if cur:
                out.append(cur)
            cur = {"t": start, "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "partial": False}
        else:
            cur["h"] = max(cur["h"], b["h"]); cur["l"] = min(cur["l"], b["l"]); cur["c"] = b["c"]
    if cur:
        cur["partial"] = bars[-1]["t"] + M15 < cur["t"] + step_ms     # seule la derniere peut etre en cours
        out.append(cur)
    return out


def atr(bars: list[dict], n: int = 14) -> float | None:
    if len(bars) < n + 1:
        return None
    trs = [max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"])) for p, b in zip(bars[-n - 1:-1], bars[-n:])]
    return sum(trs) / n


# ------------------------------------------------------------------ structure
def swings(bars: list[dict], k: int) -> list[dict]:
    """Sommets (H) et creux (L) confirmes : plus haut (bas) que les k bougies avant et apres."""
    out = []
    for i in range(k, len(bars) - k):
        hi, lo = bars[i]["h"], bars[i]["l"]
        if all(hi > bars[j]["h"] for j in range(i - k, i)) and all(hi >= bars[j]["h"] for j in range(i + 1, i + k + 1)):
            out.append({"i": i, "t": bars[i]["t"], "p": hi, "kind": "H"})
        if all(lo < bars[j]["l"] for j in range(i - k, i)) and all(lo <= bars[j]["l"] for j in range(i + 1, i + k + 1)):
            out.append({"i": i, "t": bars[i]["t"], "p": lo, "kind": "L"})
    return out


def structure(bars: list[dict], k: int) -> dict:
    """Tendance et evenements BOS/CHoCH en cloture, sans regard vers le futur.
    -> {"trend": "up"|"down"|None, "events": [...], "swings": [...], "last_high", "last_low"}"""
    sw = swings(bars, k)
    by_confirm = sorted(sw, key=lambda s: s["i"] + k)
    trend, events = None, []
    last = {"H": None, "L": None}
    broken = set()
    si = 0
    for j, b in enumerate(bars):
        while si < len(by_confirm) and by_confirm[si]["i"] + k <= j:
            s = by_confirm[si]; last[s["kind"]] = s; si += 1
        h, l = last["H"], last["L"]
        if h and h["i"] not in broken and b["c"] > h["p"]:
            kind = "CHoCH" if trend == "down" else "BOS"
            events.append({"type": kind, "dir": "up", "i": j, "t": b["t"], "level": h["p"], "swing_i": h["i"]})
            broken.add(h["i"]); trend = "up"
        elif l and l["i"] not in broken and b["c"] < l["p"]:
            kind = "CHoCH" if trend == "up" else "BOS"
            events.append({"type": kind, "dir": "down", "i": j, "t": b["t"], "level": l["p"], "swing_i": l["i"]})
            broken.add(l["i"]); trend = "down"
    return {"trend": trend, "events": events, "swings": sw, "last_high": last["H"], "last_low": last["L"]}


def fmt_price(p: float, dec: int | None = None) -> str:
    """Prix a la francaise : 1,09575 (dec decimales) ; sans dec, format court."""
    return (f"{p:.{dec}f}" if dec is not None else f"{p:g}").replace(".", ",")


def bias(h4: list[dict], dec: int | None = None) -> dict:
    """Biais H4 : sens du dernier BOS/CHoCH. -> {"dir": "up"|"down"|None, "label", "reason"}"""
    st = structure([b for b in h4 if not b.get("partial")], K_SWING["H4"])
    ev = st["events"][-1] if st["events"] else None
    if not ev:
        return {"dir": None, "label": "neutre", "reason": "pas de cassure de structure claire en H4", "event": None}
    word = "haussier" if ev["dir"] == "up" else "baissier"
    what = "sommet" if ev["dir"] == "up" else "creux"
    return {"dir": ev["dir"], "label": word, "event": ev,
            "reason": f"{ev['type']} {word} en H4 : clôture au-delà du dernier {what} ({fmt_price(ev['level'], dec)})"}


# ------------------------------------------------------------------ zones
def _zone(kind, tf, low, high, label, t, direction):
    return {"kind": kind, "tf": tf, "low": min(low, high), "high": max(low, high), "label": label, "t": t, "dir": direction}


def swing_zones(bars, tf, k, a, n=3):
    sw = swings([b for b in bars if not b.get("partial")], k)
    pad = 0.15 * a
    highs = [s for s in sw if s["kind"] == "H"][-n:]
    lows = [s for s in sw if s["kind"] == "L"][-n:]
    return ([_zone("resistance", tf, s["p"] - pad, s["p"] + pad, f"Résistance {tf}", s["t"], "down") for s in highs]
            + [_zone("support", tf, s["p"] - pad, s["p"] + pad, f"Support {tf}", s["t"], "up") for s in lows])


def order_blocks(bars, tf, k, a, n=2):
    """Derniere bougie opposee avant un BOS/CHoCH impulsif (mouvement de cassure >= 1,5 ATR).
    Un order block est retire des qu'une cloture le traverse completement."""
    closed = [b for b in bars if not b.get("partial")]
    st = structure(closed, k)
    out = []
    for ev in st["events"]:
        start = ev["swing_i"]
        seg = closed[start:ev["i"] + 1]
        if not seg:
            continue
        move = (max(b["h"] for b in seg) - min(b["l"] for b in seg))
        if move < 1.5 * a:
            continue
        want_bear = ev["dir"] == "up"            # avant une cassure haussiere : derniere bougie baissiere
        for j in range(ev["i"] - 1, max(start - 6, -1), -1):
            b = closed[j]
            if (b["c"] < b["o"]) == want_bear and b["c"] != b["o"]:
                z = _zone("ob", tf, b["l"], b["h"], f"Order block {tf}", b["t"], ev["dir"])
                after = closed[ev["i"] + 1:]
                gone = any(x["c"] < z["low"] for x in after) if ev["dir"] == "up" else any(x["c"] > z["high"] for x in after)
                if not gone:
                    out.append(z)
                break
    ups = [z for z in out if z["dir"] == "up"][-n:]
    downs = [z for z in out if z["dir"] == "down"][-n:]
    return ups + downs


def fvgs(bars, tf, n=3):
    """FVG haussier : bas de la bougie i+1 au-dessus du haut de i-1 (et l'inverse). Retire une fois comble."""
    closed = [b for b in bars if not b.get("partial")]
    out = []
    for i in range(1, len(closed) - 1):
        a, c = closed[i - 1], closed[i + 1]
        if c["l"] > a["h"]:
            z = _zone("fvg", tf, a["h"], c["l"], f"FVG {tf}", closed[i]["t"], "up")
            if not any(x["l"] <= z["low"] for x in closed[i + 2:]):
                out.append(z)
        elif c["h"] < a["l"]:
            z = _zone("fvg", tf, c["h"], a["l"], f"FVG {tf}", closed[i]["t"], "down")
            if not any(x["h"] >= z["high"] for x in closed[i + 2:]):
                out.append(z)
    ups = [z for z in out if z["dir"] == "up"][-n:]
    downs = [z for z in out if z["dir"] == "down"][-n:]
    return ups + downs


def liquidity(m15, h1, now_ms, a_h1):
    """Niveaux de liquidite : plus haut/bas de la veille (jour UTC), range asiatique du jour (0 h-7 h UTC),
    egalites de sommets/creux H1 (ecart <= 0,1 ATR H1)."""
    day0 = now_ms - now_ms % 86400000
    prev = [b for b in m15 if day0 - 86400000 <= b["t"] < day0]
    asia = [b for b in m15 if day0 <= b["t"] < day0 + 7 * H1]
    out = []
    if prev:
        out.append({"label": "Plus haut de la veille", "p": max(b["h"] for b in prev), "side": "high"})
        out.append({"label": "Plus bas de la veille", "p": min(b["l"] for b in prev), "side": "low"})
    if asia and now_ms >= day0 + 7 * H1:
        out.append({"label": "Haut du range asiatique", "p": max(b["h"] for b in asia), "side": "high"})
        out.append({"label": "Bas du range asiatique", "p": min(b["l"] for b in asia), "side": "low"})
    sw = swings([b for b in h1 if not b.get("partial")], K_SWING["H1"])[-20:]
    for kind, side, name in (("H", "high", "Sommets égaux H1"), ("L", "low", "Creux égaux H1")):
        pts = [s for s in sw if s["kind"] == kind]
        for x, y in zip(pts, pts[1:]):
            if a_h1 and abs(x["p"] - y["p"]) <= 0.1 * a_h1:
                out.append({"label": name, "p": (max if side == "high" else min)(x["p"], y["p"]), "side": side})
    return out


def overlap(a, b):
    return a["low"] <= b["high"] and b["low"] <= a["high"]


# ------------------------------------------------------------------ sessions et annonces
def session_at(now_ms: int) -> str | None:
    """'Londres', 'New York', 'Londres + New York' ou None (heure d'ete geree)."""
    dt = datetime.fromtimestamp(now_ms / 1000, UTC)
    if dt.weekday() >= 5:
        return None
    lon, ny = dt.astimezone(LONDON), dt.astimezone(NEW_YORK)
    in_lon = 8 * 60 <= lon.hour * 60 + lon.minute < 16 * 60 + 30
    in_ny = 8 * 60 <= ny.hour * 60 + ny.minute < 17 * 60
    if in_lon and in_ny:
        return "Londres + New York"
    return "Londres" if in_lon else "New York" if in_ny else None


def news_block(currencies, news, now_ms):
    """Annonce forte d'une devise de l'actif a moins de 30 min (avant ou apres) -> l'evenement, sinon None."""
    for e in news or []:
        if e.get("impact") == "high" and e.get("currency") in currencies and abs(e["timeMs"] - now_ms) <= NEWS_WINDOW_MIN * 60000:
            return e
    return None


# ------------------------------------------------------------------ setup M15
def find_setup(direction, m15, zones_h1, zones_h4, levels, a_h1):
    """Cherche prise de liquidite -> CHoCH M15 -> retour en zone H1, dans le sens du biais.
    -> dict avec les criteres trouves (sweep, choch, zone, confluence)."""
    up = direction == "up"
    res = {"sweep": None, "choch": None, "zone": None, "confluence": False}
    n = len(m15)
    side = "low" if up else "high"
    targets = [lv for lv in levels if lv["side"] == side]
    for j in range(max(0, n - SWEEP_LOOKBACK), n):
        b = m15[j]
        nxt = m15[j + 1] if j + 1 < n else None
        for lv in targets:
            pierced = b["l"] < lv["p"] if up else b["h"] > lv["p"]
            back = (b["c"] > lv["p"] or (nxt and nxt["c"] > lv["p"])) if up else (b["c"] < lv["p"] or (nxt and nxt["c"] < lv["p"]))
            if pierced and back:
                ext = b["l"] if up else b["h"]
                if not res["sweep"] or (up and ext < res["sweep"]["extreme"]) or (not up and ext > res["sweep"]["extreme"]):
                    res["sweep"] = {"i": j, "t": b["t"], "level": lv["p"], "label": lv["label"], "extreme": ext}
    if not res["sweep"]:
        return res
    st = structure(m15, K_SWING["M15"])
    choch = [e for e in st["events"] if e["type"] == "CHoCH" and e["dir"] == direction and e["i"] > res["sweep"]["i"]]
    if not choch:
        return res
    res["choch"] = choch[0]
    want = ("support", "ob", "fvg")
    cands = [z for z in zones_h1 if z["dir"] == direction and z["kind"] in want]
    after = m15[res["choch"]["i"] + 1:]
    last = m15[-1]
    best = None
    for z in cands:
        if up and not (z["high"] <= res["choch"]["level"] + 0.5 * a_h1 and z["low"] >= res["sweep"]["extreme"] - 0.5 * a_h1):
            continue
        if not up and not (z["low"] >= res["choch"]["level"] - 0.5 * a_h1 and z["high"] <= res["sweep"]["extreme"] + 0.5 * a_h1):
            continue
        touched = any((x["l"] <= z["high"]) if up else (x["h"] >= z["low"]) for x in after)
        alive = last["c"] >= z["low"] if up else last["c"] <= z["high"]
        if touched and alive and (best is None or (z["high"] > best["high"] if up else z["low"] < best["low"])):
            best = z
    if best:
        res["zone"] = best
        res["confluence"] = any(overlap(best, z) for z in zones_h4 if z["dir"] == direction) or \
            any(overlap(best, z) for z in zones_h1 if z is not best and z["dir"] == direction and {z["kind"], best["kind"]} == {"ob", "fvg"})
    return res


def trade_plan(direction, zone, sweep, levels, a_h1, min_rr=2.0):
    """Entree au bord de la zone, SL derriere la zone/la meche + 0,25 ATR H1, TP a RR >= 2."""
    up = direction == "up"
    entry = zone["high"] if up else zone["low"]
    sl = (min(zone["low"], sweep["extreme"]) - 0.25 * a_h1) if up else (max(zone["high"], sweep["extreme"]) + 0.25 * a_h1)
    risk = abs(entry - sl)
    if risk <= 0:
        return None
    opp = sorted((lv["p"] for lv in levels if lv["side"] == ("high" if up else "low") and ((lv["p"] > entry) if up else (lv["p"] < entry))),
                 reverse=not up)
    tp, label = None, "2 R (pas de liquidité opposée assez loin)"
    for p in opp:
        if abs(p - entry) / risk >= min_rr:
            tp = p
            label = next(lv["label"] for lv in levels if lv["p"] == p)
            break
    if tp is None:
        tp = entry + min_rr * risk if up else entry - min_rr * risk
    return {"entry": entry, "sl": sl, "tp": tp, "rr": round(abs(tp - entry) / risk, 2), "tp_label": label}


# ------------------------------------------------------------------ analyse d'un actif
def analyse(asset: dict, m15: list[dict], now_ms: int, news=None) -> dict:
    """Analyse complete d'un actif a partir de ses bougies M15.
    asset : {"id", "name", "currencies"}. -> carte du scanner (sans les bougies du graphique)."""
    h1, h4 = resample(m15, H1), resample(m15, H4)
    closed_h1 = [b for b in h1 if not b.get("partial")]
    a_h1, a_h4 = atr(closed_h1), atr([b for b in h4 if not b.get("partial")])
    card = {"id": asset["id"], "name": asset["name"], "price": m15[-1]["c"] if m15 else None,
            "time": m15[-1]["t"] if m15 else None, "status": "rien", "score": 0, "criteria": [], "alert": None,
            "bias": None, "zones": [], "levels": [], "structure": {}, "blocked": None}
    if len(closed_h1) < 30 or a_h1 is None or a_h4 is None:
        card["error"] = "historique insuffisant"
        return card
    b = bias(h4, asset.get("dec"))
    card["bias"] = {k: b[k] for k in ("dir", "label", "reason")}
    for tf, bars in (("H4", h4), ("H1", h1), ("M15", m15)):
        st = structure([x for x in bars if not x.get("partial")], K_SWING[tf])
        ev = st["events"][-1] if st["events"] else None
        card["structure"][tf] = {"trend": st["trend"], "last": ({"type": ev["type"], "dir": ev["dir"], "level": ev["level"], "t": ev["t"]} if ev else None)}
    zones_h4 = swing_zones(h4, "H4", K_SWING["H4"], a_h4) + order_blocks(h4, "H4", K_SWING["H4"], a_h4) + fvgs(h4, "H4")
    zones_h1 = swing_zones(h1, "H1", K_SWING["H1"], a_h1) + order_blocks(h1, "H1", K_SWING["H1"], a_h1) + fvgs(h1, "H1")
    levels = liquidity(m15, h1, now_ms, a_h1)
    price = m15[-1]["c"]
    near = sorted(zones_h1 + zones_h4, key=lambda z: min(abs(price - z["low"]), abs(price - z["high"])))[:6]
    card["zones"], card["levels"] = near, levels
    if not b["dir"]:
        return card
    s = find_setup(b["dir"], m15, zones_h1, zones_h4, levels, a_h1)
    crit = [("Biais H4 net", True), ("Prise de liquidité", bool(s["sweep"])), ("CHoCH M15 dans le sens du biais", bool(s["choch"])),
            ("Retour dans une zone H1", bool(s["zone"])), ("Zone en confluence", bool(s["confluence"]))]
    card["criteria"] = [{"label": l, "ok": ok} for l, ok in crit]
    card["score"] = sum(ok for _, ok in crit)
    if s["sweep"] and s["choch"] and s["zone"]:
        card["status"] = "valide"
    elif s["sweep"] or s["choch"] or any(z["dir"] == b["dir"] and min(abs(price - z["low"]), abs(price - z["high"])) <= a_h1 for z in zones_h1):
        card["status"] = "approche"
    card["setup"] = {"sweep": s["sweep"], "choch": ({"t": s["choch"]["t"], "level": s["choch"]["level"]} if s["choch"] else None), "zone": s["zone"]}
    if card["status"] != "valide" or card["score"] < 3:
        return card
    plan = trade_plan(b["dir"], s["zone"], s["sweep"], levels, a_h1)
    if not plan:
        return card
    sess = session_at(now_ms)
    blocked = news_block(asset["currencies"], news, now_ms)
    if blocked:
        card["blocked"] = f"annonce forte {blocked['currency']} « {blocked.get('event', '')} » à moins de 30 min"
    elif not sess:
        card["blocked"] = "hors des sessions de Londres et New York"
    else:
        card["alert"] = {"id": f"{asset['id']}-{s['choch']['t']}", "dir": b["dir"], "session": sess, "score": card["score"], **plan,
                         "t": now_ms, "setup_t": s["choch"]["t"]}
    return card
