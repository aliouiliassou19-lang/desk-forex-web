"""Desk Forex V2, phase 4 : textes rediges par l'IA (Claude Haiku 5.5, le modele le moins cher).

L'IA ne decide RIEN : elle reformule en francais simple ce que les regles ont deja calcule.
Trois usages seulement, chacun une seule fois :
  - le briefing du jour (5 lignes au plus par actif), une fois par jour (heure du Benin) ;
  - le biais fondamental (2-3 phrases par devise et par actif), quand fondamental.json change de jour ;
  - 3 lignes par alerte du scanner, a sa premiere apparition.
Garde-fous :
  - cle ANTHROPIC_API_KEY lue dans l'environnement (secret GitHub), jamais dans le code ;
  - budget du mois plafonne (BUDGET_USD) et 3 appels au plus par passage ;
  - reponse au format JSON impose, puis verifiee : longueur, nombre de lignes, aucun conseil d'achat/vente,
    aucune promesse de gain ; sinon le texte est ignore et le site garde le texte des regles ;
  - sans cle, sans SDK, en cas d'erreur ou de refus : rien ne casse, le scanner continue.
Resultat : textes.json (branche « donnees »), relu au passage suivant pour ne jamais payer deux fois.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10, 0.50          # dollars par million de jetons (prompt de 100 000 jetons au plus)
BUDGET_USD = 3.0                          # plafond du mois pour ces textes (le plafond du compte reste 10 $)
MAX_CALLS = 3                             # appels au plus par passage du scanner
MAX_TRIES = 2                             # essais par jour et par type de texte (un echec ne coute pas toutes les 15 min)
BRIEF_FROM_H = 7                          # briefing du jour a partir de 7 h (Benin)
SCHEMA_VERSION = 1

BANNED = re.compile(
    r"\b(ach[eè]te[rz]?|achetez|vends|vendez|vendre|prends? (une )?position|ouvre[zs]? (un|une) (achat|vente)|"
    r"entre[zs]? (à l'achat|à la vente|maintenant)|buy|sell|conseill?e)\b"
    r"|(?<!pas )(?<!n'est )(?<!jamais )(?<!rien de )garanti|(?<!n'est )(?<!jamais )(?<!pas )sans risque"
    r"|gain assur|profit assur|https?://", re.I)

SYSTEM = (
    "Tu écris pour un débutant francophone qui trade sur un compte démo. Tu reformules en français simple, "
    "court et concret, UNIQUEMENT les faits fournis (chiffres, niveaux, biais déjà calculés par des règles fixes). "
    "Tu n'ajoutes aucun fait, aucun chiffre, aucune actualité qui n'est pas dans les données. "
    "Tu ne donnes jamais de conseil d'investissement : jamais « achète », « vends », « entre », jamais de promesse "
    "de gain ; tu décris ce que les règles montrent et ce qu'il faut surveiller. Tu ne changes jamais le sens d'un "
    "biais calculé (haussier, baissier, neutre). Prix avec la virgule française, heures du Bénin. "
    "Pas de titre, pas de markdown, pas d'émoji."
)


# ------------------------------------------------------------------ outils
def benin(ms):
    return datetime.fromtimestamp(ms / 1000, UTC) + timedelta(hours=1)


def benin_day(ms):
    return benin(ms).strftime("%Y-%m-%d")


def fr(v, dec):
    if v is None:
        return "?"
    return f"{v:,.{dec}f}".replace(",", " ").replace(".", ",")


def clean(s, lo=8, hi=220):
    s = " ".join(str(s or "").split())
    return s if lo <= len(s) <= hi and not BANNED.search(s) else None


def cost(usage):
    return (usage.get("in", 0) * PRICE_IN + usage.get("out", 0) * PRICE_OUT) / 1e6


def key_zones(card):
    """Meme choix que le site (core.js keyZones) : la zone au-dessus, celle ou est le prix, celle en dessous."""
    p, zs = card.get("price"), card.get("zones") or []
    if p is None:
        return zs[:2]
    above = sorted([z for z in zs if z["low"] > p], key=lambda z: z["low"])[:1]
    inside = [z for z in zs if z["low"] <= p <= z["high"]][:1]
    below = sorted([z for z in zs if z["high"] < p], key=lambda z: -z["high"])[:1]
    return (above + inside + below)[:2]


CCY = {"EURUSD": ("EUR", "USD"), "GBPUSD": ("GBP", "USD")}
FUND_OF = {"XAUUSD": "OR", "XAGUSD": None, "USOIL": "PETROLE", "BTCUSD": "BTC", "NAS100": "NASDAQ"}  # argent : pas de biais propre
BRIEF_VERSION = 2          # changer ce numero fait reecrire le briefing du jour (ex. apres un changement de strategie)


def day_news(cal, day):
    return [e for e in (cal or {}).get("events", []) if e.get("impact") == "high" and benin_day(e.get("timeMs", 0)) == day]


# ------------------------------------------------------------------ les 3 demandes (faits -> texte)
def brief_request(scan, cal, fon, day):
    cards = [c for c in scan.get("assets", []) if not c.get("error") and c.get("price") is not None]
    if not cards:
        return None
    biases = {b["id"]: b for b in (fon or {}).get("biases", [])}
    news = day_news(cal, day)
    blocks = []
    for c in cards:
        d = c.get("dec", 2)
        ccys = CCY.get(c["id"], ("USD",))
        ev = [f"{benin(e['timeMs']):%H:%M} {e['currency']} {e['event']}" for e in news if e.get("currency") in ccys]
        fb = biases.get(FUND_OF[c["id"]]) if c["id"] in FUND_OF else biases.get(ccys[0])
        niv = [f"{lv['label']} {fr(lv['p'], d)}" for lv in c.get("levels") or []]
        blocks.append(
            f"[{c['id']}] {c['name']} | prix {fr(c['price'], d)}\n"
            f"- niveaux de liquidité du jour (M15) : {' ; '.join(niv) or 'aucun'}\n"
            f"- annonces fortes du jour : {' ; '.join(ev) or 'aucune'}"
            + (f"\n- fondamental (règles) : {fb['name']} {fb['label']}" if fb else ""))
    ids = [c["id"] for c in cards]
    prompt = ("Briefing du jour pour chaque actif ci-dessous : 3 à 5 lignes courtes (une idée par ligne, 140 caractères "
              "au plus), dans cet ordre : les niveaux de liquidité du jour qu'un sweep pourrait prendre, les annonces dangereuses, "
              "ce que le scanner TJR attend avant une alerte (sweep d'un de ces niveaux, cassure de structure M15, FVG). "
              "Ne donne PAS l'état actuel du scanner : il change toutes les 15 min et s'affiche à part. Reprends les niveaux exacts.\n\n" + "\n\n".join(blocks))
    schema = {"type": "object", "additionalProperties": False, "required": ["assets"],
              "properties": {"assets": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False, "required": ["id", "lines"],
                  "properties": {"id": {"type": "string", "enum": ids}, "lines": {"type": "array", "items": {"type": "string"}}}}}}}

    def check(data):
        out = {}
        for a in data.get("assets", []):
            lines = [clean(x, 8, 160) for x in (a.get("lines") or [])][:5]
            if a.get("id") in ids and lines and all(lines) and len(lines) >= 2:
                out[a["id"]] = lines
        return out or None
    return prompt, schema, check, 3000


def fund_request(fon):
    biases = (fon or {}).get("biases", [])
    if not biases:
        return None
    zones = fon.get("zones", {})
    blocks = []
    for b in biases:
        z = zones.get(b["id"]) or {}
        figs = "; ".join(f"{k} {v.get('value')} % ({v.get('date', '')})" for k, v in
                         (("taux directeur", z.get("rate")), ("inflation", z.get("cpi")), ("chômage", z.get("unemp"))) if v)
        sig = ", ".join(f"{s['name']} {'+' if s['s'] > 0 else '-' if s['s'] < 0 else '='}" for s in b.get("signals", []))
        blocks.append(f"[{b['id']}] {b['name']} | biais (règles) : {b['label']}\n- signaux : {sig}\n"
                      + (f"- chiffres : {figs}\n" if figs else "") + f"- résumé des règles : {b.get('text', '')}")
    if fon.get("mood"):
        blocks.append(f"Sentiment de risque : {fon['mood'].get('text', '')}")
    ids = [b["id"] for b in biases]
    prompt = ("Pour chaque devise ou actif ci-dessous, explique le biais fondamental en 2 ou 3 phrases simples "
              "(300 caractères au plus) : ce qui pousse dans ce sens et ce qui pourrait le changer. Le biais reste "
              "celui des règles.\n\n" + "\n\n".join(blocks))
    schema = {"type": "object", "additionalProperties": False, "required": ["items"],
              "properties": {"items": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False, "required": ["id", "text"],
                  "properties": {"id": {"type": "string", "enum": ids}, "text": {"type": "string"}}}}}}
    labels = {b["id"]: b["label"] for b in biases}

    def check(data):
        out = {}
        for it in data.get("items", []):
            t = clean(it.get("text"), 40, 360)
            # le texte ne doit pas contredire le biais des regles
            other = {"haussier": "baissier", "baissier": "haussier"}.get(labels.get(it.get("id"), ""), None)
            if it.get("id") in ids and t and not (other and re.search(rf"\bbiais {other}\b", t, re.I)):
                out[it["id"]] = t
        return out or None
    return prompt, schema, check, 3000


def alert_request(alerts, cal):
    if not alerts:
        return None
    blocks = []
    for a in alerts:
        d = a.get("dec", 2)
        news = [f"{benin(e['timeMs']):%H:%M} {e['currency']} {e['event']}" for e in day_news(cal, benin_day(a["t"]))
                if e.get("currency") in CCY.get(a["asset"], ("USD",))]
        z, sw = a.get("zone") or {}, a.get("sweep") or {}
        blocks.append(
            f"[{a['id']}] {a['name']} | sens des règles : {'hausse' if a['dir'] == 'up' else 'baisse'} | " + (f"stratégie {a['strategy']}" if a.get("strategy") == "TJR" else f"score {a['score']}/5") + "\n"
            f"- liquidité prise : {sw.get('label', '?')} ({fr(sw.get('level'), d)})\n"
            f"- zone M15 : {z.get('label', '?')} {fr(z.get('low'), d)} – {fr(z.get('high'), d)}\n"
            f"- plan des règles : entrée {fr(a['entry'], d)}, stop {fr(a['sl'], d)}, objectif {fr(a['tp'], d)} "
            f"({a.get('tp_label', '')}), RR {a['rr']}\n- annonces fortes du jour : {' ; '.join(news) or 'aucune'}")
    ids = [a["id"] for a in alerts]
    prompt = ("Pour chaque alerte du scanner ci-dessous, écris exactement 3 lignes courtes (160 caractères au plus) :\n"
              "1) ce que les règles ont vu (prise de liquidité, cassure, retour en zone) ;\n"
              "2) ce qui annulerait le scénario (le niveau du stop) ;\n"
              "3) ce qu'il faut vérifier sur MT5 avant de décider soi-même (annonce, réaction en zone).\n\n" + "\n\n".join(blocks))
    schema = {"type": "object", "additionalProperties": False, "required": ["alerts"],
              "properties": {"alerts": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False, "required": ["id", "lines"],
                  "properties": {"id": {"type": "string", "enum": ids}, "lines": {"type": "array", "items": {"type": "string"}}}}}}}

    def check(data):
        out = {}
        for a in data.get("alerts", []):
            lines = [clean(x, 8, 180) for x in (a.get("lines") or [])]
            if a.get("id") in ids and len(lines) == 3 and all(lines):
                out[a["id"]] = lines
        return out or None
    return prompt, schema, check, 2000


# ------------------------------------------------------------------ appel
def ask(client, req):
    """-> (resultat verifie ou None, jetons {in, out}, erreur ou None). Ne leve jamais d'exception."""
    prompt, schema, check, max_tokens = req
    try:
        resp = client.messages.create(
            model=MODEL, max_tokens=max_tokens, system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt}])
    except Exception as exc:  # noqa: BLE001  (reseau, quota, cle refusee... : le site garde le texte des regles)
        return None, {"in": 0, "out": 0}, f"{type(exc).__name__} : {str(exc)[:160]}"
    u = getattr(resp, "usage", None)
    used = {"in": int(getattr(u, "input_tokens", 0) or 0), "out": int(getattr(u, "output_tokens", 0) or 0)}
    if getattr(resp, "stop_reason", None) == "refusal":
        return None, used, "refus du modèle"
    if getattr(resp, "stop_reason", None) == "max_tokens":
        return None, used, "réponse coupée (trop longue)"
    text = next((b.text for b in getattr(resp, "content", []) if getattr(b, "type", "") == "text"), "")
    try:
        out = check(json.loads(text))
    except (ValueError, AttributeError, TypeError):
        out = None
    return out, used, None if out else "réponse refusée par les garde-fous (format, longueur ou mot interdit)"


def make_client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None, None                                     # pas de cle : rien a signaler, textes des regles
    try:
        import anthropic  # noqa: PLC0415  (le scanner marche aussi sans le SDK)
    except ImportError:
        return None, "SDK anthropic absent"
    return anthropic.Anthropic(timeout=60.0, max_retries=2), None


# ------------------------------------------------------------------ mise a jour de textes.json
def update(previous, now_ms, scan, cal, fon, client=None):
    prev = previous if isinstance(previous, dict) and previous.get("schema") == SCHEMA_VERSION else {}
    month = benin(now_ms).strftime("%Y-%m")
    usage = prev.get("usage") if (prev.get("usage") or {}).get("month") == month else None
    usage = dict(usage or {"month": month, "calls": 0, "in": 0, "out": 0})
    today = benin_day(now_ms)
    doc = {"schema": SCHEMA_VERSION, "generatedAt": datetime.fromtimestamp(now_ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "model": MODEL, "budgetUsd": BUDGET_USD,
           "briefing": prev.get("briefing") or {}, "fondamental": prev.get("fondamental") or {},
           "alerts": {k: v for k, v in (prev.get("alerts") or {}).items() if k in {a["id"] for a in scan.get("alerts", [])}},
           "tries": {k: v for k, v in (prev.get("tries") or {}).items() if isinstance(v, dict) and v.get("day") == today},
           "errors": []}
    todo = []
    if (doc["briefing"].get("day") != today or doc["briefing"].get("v") != BRIEF_VERSION) and benin(now_ms).hour >= BRIEF_FROM_H:
        todo.append(("briefing", brief_request(scan, cal, fon, today)))
    if fon and fon.get("day") and doc["fondamental"].get("day") != fon["day"]:
        todo.append(("fondamental", fund_request(fon)))
    new_alerts = [a for a in scan.get("alerts", []) if a["id"] not in doc["alerts"] and benin_day(a["t"]) == today]
    if new_alerts:
        todo.append(("alerts", alert_request(new_alerts[:6], cal)))
    todo = [(k, r) for k, r in todo if r and (k == "alerts" or doc["tries"].get(k, {}).get("n", 0) < MAX_TRIES)]
    if todo and client is None:
        client, err = make_client()
        if err:
            doc["errors"].append(err)
    calls = 0
    for kind, req in todo:
        if client is None:
            break
        if calls >= MAX_CALLS:
            break
        if cost(usage) >= BUDGET_USD:
            doc["errors"].append(f"budget du mois atteint ({BUDGET_USD:.2f} $) : textes des règles jusqu'au mois prochain")
            break
        out, used, err = ask(client, req)
        calls += 1
        doc["tries"][kind] = {"day": today, "n": doc["tries"].get(kind, {}).get("n", 0) + 1}
        usage.update(calls=usage["calls"] + 1, **{"in": usage["in"] + used["in"], "out": usage["out"] + used["out"]})
        if err:
            doc["errors"].append(f"{kind} : {err}")
        if kind == "briefing" and out:
            doc["briefing"] = {"day": today, "v": BRIEF_VERSION, "at": doc["generatedAt"], "assets": out}
        elif kind == "fondamental" and out:
            doc["fondamental"] = {"day": fon["day"], "at": doc["generatedAt"], "items": out}
        elif kind == "alerts":
            # en cas d'echec, on note quand meme les alertes pour ne pas repayer a chaque passage
            for a in new_alerts[:6]:
                doc["alerts"][a["id"]] = (out or {}).get(a["id"]) or []
    usage["usd"] = round(cost(usage), 4)
    doc["usage"] = usage
    return doc
