"""Desk Forex V2 : fondamental du jour (une mise a jour par jour), par REGLES SIMPLES (l'IA viendra en phase 4).

Chiffres officiels, sans cle :
- Etats-Unis : taux effectif des Fed Funds (Fed de New York), inflation et chomage (BLS).
- Zone euro  : taux de depot (BCE), inflation (Eurostat, nouvelle serie COICOP 2018), chomage (BCE).
- Royaume-Uni : taux directeur (Banque d'Angleterre), inflation et chomage (OCDE).
- Sentiment de risque : VIX ; tendances de l'or, du petrole, du BTC et du Nasdaq (Yahoo Finance, contrats a terme).
Chaque source est lue a part : si l'une echoue, sa derniere valeur connue est gardee (avec sa date).

Biais = somme de signaux simples (+1 / 0 / -1), explique en 2-3 phrases. Ce n'est ni une prevision ni un conseil.
"""
from __future__ import annotations

import csv
import io
import json
import urllib.request
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
UA = {"User-Agent": "Mozilla/5.0 (desk-forex-v2-fondamental)", "Accept": "application/json, text/csv, */*"}
SOURCES = {
    "fed": ("Fed de New York (taux effectif)", "https://markets.newyorkfed.org/api/rates/unsecured/effr/last/90.json"),
    "bls": ("BLS (inflation et chômage US)", "https://api.bls.gov/publicAPI/v1/timeseries/data/"),
    "bce": ("BCE (taux de dépôt)", "https://data-api.ecb.europa.eu/service/data/FM/B.U2.EUR.4F.KR.DFR.LEV?lastNObservations=6&format=jsondata"),
    "ea_cpi": ("Eurostat (inflation zone euro)", "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?geo=EA&coicop18=TOTAL&unit=RCH_A&lastTimePeriod=4"),
    "ea_un": ("BCE (chômage zone euro)", "https://data-api.ecb.europa.eu/service/data/LFSI/M.I9.S.UNEHRT.TOTAL0.15_74.T?lastNObservations=4&format=jsondata"),
    "boe": ("Banque d'Angleterre (taux directeur)", None),
    "uk_cpi": ("OCDE (inflation Royaume-Uni)", "https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0/GBR.M.N.CPI.PA._T.N.GY?lastNObservations=4&format=jsondata"),
    "uk_un": ("OCDE (chômage Royaume-Uni)", "https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M,1.0/GBR..._Z.Y._T.Y_GE15..M?lastNObservations=4&format=jsondata"),
    "marche": ("Yahoo Finance (VIX et tendances)", "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=6mo"),
}
TREND_SYMBOLS = {"VIX": "%5EVIX", "OR": "GC%3DF", "PETROLE": "CL%3DF", "BTC": "BTC-USD", "NASDAQ": "NQ%3DF"}


def http_get(url, data=None, timeout=40):
    req = urllib.request.Request(url, data=data, headers={**UA, **({"Content-Type": "application/json"} if data else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:            # noqa: S310 (adresses fixes en https)
        return r.read(5_000_000)


# ------------------------------------------------------------------ lecture des sources (fonctions pures + lecteurs)
def pt(date, value):
    return {"date": date, "value": round(float(value), 3)}


def parse_fed(raw):
    rates = json.loads(raw)["refRates"]
    rates = sorted(rates, key=lambda r: r["effectiveDate"])
    last = rates[-1]
    return {"rate": pt(last["effectiveDate"], last["percentRate"]), "rate_before": pt(rates[0]["effectiveDate"], rates[0]["percentRate"]),
            "target": f"{last.get('targetRateFrom')} – {last.get('targetRateTo')} %"}


def parse_bls(raw):
    series = {s["seriesID"]: s["data"] for s in json.loads(raw)["Results"]["series"]}
    def key(d):
        return (int(d["year"]), int(d["period"][1:]))
    num = lambda d: d["value"].replace(".", "", 1).isdigit()  # noqa: E731  (mois manquant : « - »)
    cpi = sorted((d for d in series["CUUR0000SA0"] if d["period"].startswith("M") and d["period"] != "M13" and num(d)), key=key)
    idx = {key(d): float(d["value"]) for d in cpi}
    def yoy(i):
        y, m = key(cpi[i])
        return round(100 * (idx[(y, m)] / idx[(y - 1, m)] - 1), 2) if (y - 1, m) in idx else None
    name = lambda d: f"{d['year']}-{int(d['period'][1:]):02d}"  # noqa: E731
    un = sorted((d for d in series["LNS14000000"] if d["period"].startswith("M") and num(d)), key=key)
    ys = [(name(cpi[i]), yoy(i)) for i in range(len(cpi)) if yoy(i) is not None]          # mois sans chiffre un an avant : ignores
    return {"cpi": pt(*ys[-1]), "cpi_before": pt(*ys[-4]) if len(ys) >= 4 else None,
            "unemp": pt(name(un[-1]), un[-1]["value"]), "unemp_before": pt(name(un[-4]), un[-4]["value"])}


def parse_sdmx_ecb(raw):
    d = json.loads(raw)
    obs = d["structure"]["dimensions"]["observation"][0]["values"]
    s = list(d["dataSets"][0]["series"].values())[0]["observations"]
    return [pt(obs[int(k)]["id"], v[0]) for k, v in sorted(s.items(), key=lambda kv: int(kv[0]))]


def parse_sdmx_oecd(raw):
    d = json.loads(raw)
    st = d["data"]["structures"][0] if "structures" in d["data"] else d["data"]["structure"]
    obs = st["dimensions"]["observation"][0]["values"]
    s = list(d["data"]["dataSets"][0]["series"].values())[0]["observations"]
    return sorted((pt(obs[int(k)]["id"], v[0]) for k, v in s.items()), key=lambda p: p["date"])


def parse_eurostat(raw):
    d = json.loads(raw)
    inv = {str(i): k for k, i in d["dimension"]["time"]["category"]["index"].items()}
    return sorted((pt(inv[k], v) for k, v in d["value"].items()), key=lambda p: p["date"])


def parse_boe(raw):
    rows = [r for r in csv.reader(io.StringIO(raw.decode("utf-8", "replace"))) if len(r) >= 2 and r[0][:2].isdigit()]
    pts = [pt(datetime.strptime(r[0].strip(), "%d %b %Y").strftime("%Y-%m-%d"), r[1]) for r in rows]
    return pts


def parse_yahoo_daily(raw):
    r = json.loads(raw)["chart"]["result"][0]
    closes = [c for c in r["indicators"]["quote"][0]["close"] if c is not None]
    return closes


def trend_of(closes, n=50):
    if len(closes) < n:
        return None
    sma = sum(closes[-n:]) / n
    return {"last": round(closes[-1], 2), "sma50": round(sma, 2), "dir": "up" if closes[-1] > sma else "down",
            "change_20j_pct": round(100 * (closes[-1] / closes[-21] - 1), 1) if len(closes) > 21 else None}


def fetch_all(now_ms, get=http_get):
    """Lit chaque source ; -> (donnees, erreurs). Une source en echec est simplement absente."""
    data, errors = {}, []
    def attempt(name, fn):
        try:
            data[name] = fn()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{SOURCES.get(name, (name,))[0]} : {str(e)[:100] or type(e).__name__}")
    attempt("fed", lambda: parse_fed(get(SOURCES["fed"][1])))
    attempt("bls", lambda: parse_bls(get(SOURCES["bls"][1], data=json.dumps({"seriesid": ["CUUR0000SA0", "LNS14000000"]}).encode())))
    attempt("bce", lambda: parse_sdmx_ecb(get(SOURCES["bce"][1])))
    attempt("ea_cpi", lambda: parse_eurostat(get(SOURCES["ea_cpi"][1])))
    attempt("ea_un", lambda: parse_sdmx_ecb(get(SOURCES["ea_un"][1])))
    if "ea_un" not in data:                                           # secours : Eurostat
        attempt("ea_un", lambda: parse_eurostat(get("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/une_rt_m"
                                                    "?geo=EA20&s_adj=SA&age=TOTAL&sex=T&unit=PC_ACT&lastTimePeriod=4")))
        if "ea_un" in data:
            errors[:] = [e for e in errors if not e.startswith(SOURCES["ea_un"][0])]
    since = (datetime.fromtimestamp(now_ms / 1000, UTC) - timedelta(days=120)).strftime("%d/%b/%Y")
    boe_url = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=" + since
               + "&Dateto=now&SeriesCodes=IUDBEDR&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
    attempt("boe", lambda: parse_boe(get(boe_url)))
    attempt("uk_cpi", lambda: parse_sdmx_oecd(get(SOURCES["uk_cpi"][1])))
    attempt("uk_un", lambda: parse_sdmx_oecd(get(SOURCES["uk_un"][1])))
    for k, sym in TREND_SYMBOLS.items():
        attempt("t_" + k, lambda sym=sym: trend_of(parse_yahoo_daily(get(SOURCES["marche"][1].format(sym=sym)))))
    return data, errors


# ------------------------------------------------------------------ zones (USD, EUR, GBP)
def recent_change(points, now_ms, days=180):
    """Taux precedent seulement si le dernier changement date de moins de `days` jours (sinon : stable)."""
    if not points or len(points) < 2:
        return None
    try:
        last = datetime.fromisoformat(points[-1]["date"][:10]).replace(tzinfo=UTC)
    except ValueError:
        return None
    return points[-2] if (now_ms / 1000 - last.timestamp()) <= days * 86400 else None


def zones_from(data, now_ms=None):
    """Regroupe les chiffres par devise : taux, variation sur ~3 mois, inflation, chomage (dernier et ~3 mois avant)."""
    z = {}
    if "fed" in data or "bls" in data:
        f, b = data.get("fed", {}), data.get("bls", {})
        z["USD"] = {"rate": f.get("rate"), "rate_before": f.get("rate_before"), "cpi": b.get("cpi"), "cpi_before": b.get("cpi_before"),
                    "unemp": b.get("unemp"), "unemp_before": b.get("unemp_before"), "bank": "la Fed"}
    if any(k in data for k in ("bce", "ea_cpi", "ea_un")):
        r, c, u = data.get("bce") or [], data.get("ea_cpi") or [], data.get("ea_un") or []
        z["EUR"] = {"rate": r[-1] if r else None, "rate_before": recent_change(r, now_ms) if now_ms else (r[-2] if len(r) > 1 else None),
                    "cpi": c[-1] if c else None, "cpi_before": c[0] if len(c) > 1 else None,
                    "unemp": u[-1] if u else None, "unemp_before": u[0] if len(u) > 1 else None, "bank": "la BCE"}
    if any(k in data for k in ("boe", "uk_cpi", "uk_un")):
        r, c, u = data.get("boe") or [], data.get("uk_cpi") or [], data.get("uk_un") or []
        z["GBP"] = {"rate": r[-1] if r else None, "rate_before": r[0] if len(r) > 1 else None,
                    "cpi": c[-1] if c else None, "cpi_before": c[0] if len(c) > 1 else None,
                    "unemp": u[-1] if u else None, "unemp_before": u[0] if len(u) > 1 else None, "bank": "la Banque d'Angleterre"}
    return z


def merge_previous(z, prev_zones):
    """Garde la derniere valeur connue d'un chiffre manquant (avec sa date d'origine)."""
    for cur, prev in (prev_zones or {}).items():
        if not isinstance(prev, dict):
            continue
        z.setdefault(cur, {})
        for k, v in prev.items():
            if z[cur].get(k) in (None, {}) and v is not None:
                z[cur][k] = v
    return z


# ------------------------------------------------------------------ biais par regles
fr = lambda x, d=1: f"{x:.{d}f}".replace(".", ",")  # noqa: E731
LABEL = lambda s: ("haussier", "up") if s >= 2 else ("baissier", "down") if s <= -2 else ("neutre", None)  # noqa: E731


def v(p):
    return p.get("value") if isinstance(p, dict) else None


def currency_bias(cur, z, real_avg):
    sig, txt = [], []
    rate, rb, cpi, cb, un, ub = (v(z.get(k)) for k in ("rate", "rate_before", "cpi", "cpi_before", "unemp", "unemp_before"))
    bank = z.get("bank", "la banque centrale")
    if rate is not None and rb is not None and abs(rate - rb) >= 0.1:
        s = 1 if rate > rb else -1
        sig.append(("Banque centrale", s)); txt.append(f"{bank[0].upper()}{bank[1:]} a {'monté' if s > 0 else 'baissé'} ses taux récemment ({fr(rb, 2)} → {fr(rate, 2)} %).")
    elif rate is not None:
        sig.append(("Banque centrale", 0)); txt.append(f"Taux directeur stable à {fr(rate, 2)} %.")
    if cpi is not None:
        s = 1 if cpi > 2.5 else -1 if cpi < 1.8 else 0
        sig.append(("Inflation", s))
        txt.append(f"Inflation à {fr(cpi)} % : " + ("au-dessus de l'objectif de 2 %, peu de place pour baisser les taux." if s > 0
                    else "sous l'objectif de 2 %, des baisses de taux sont possibles." if s < 0 else "proche de l'objectif de 2 %."))
    if un is not None and ub is not None:
        d = un - ub
        s = -1 if d >= 0.2 else 1 if d <= -0.2 else 0
        sig.append(("Emploi", s))
        txt.append(f"Chômage à {fr(un)} % " + ("en hausse : l'économie ralentit." if s < 0 else "en baisse : l'économie tient bien." if s > 0 else "stable."))
    if rate is not None and cpi is not None and real_avg is not None:
        real = rate - cpi
        s = 1 if real > real_avg + 0.5 else -1 if real < real_avg - 0.5 else 0
        sig.append(("Taux réel", s))
    score = sum(s for _, s in sig)
    label, d = LABEL(score)
    return {"id": cur, "name": {"USD": "Dollar (USD)", "EUR": "Euro (EUR)", "GBP": "Livre (GBP)"}[cur], "label": label, "dir": d,
            "score": score, "signals": [{"name": n, "s": s} for n, s in sig], "text": " ".join(txt[:3])}


def risk_mood(t):
    vix = (t or {}).get("VIX")
    if not vix:
        return {"label": "inconnu", "s": 0, "text": "Sentiment de risque indisponible."}
    lv = vix["last"]
    if lv < 16:
        return {"label": "appétit pour le risque", "s": 1, "vix": lv, "text": f"VIX bas ({fr(lv)}) : les marchés sont calmes et prennent du risque."}
    if lv > 22:
        return {"label": "peur", "s": -1, "vix": lv, "text": f"VIX élevé ({fr(lv)}) : les marchés sont nerveux, ils cherchent la sécurité."}
    return {"label": "neutre", "s": 0, "vix": lv, "text": f"VIX moyen ({fr(lv)}) : sentiment de risque neutre."}


def asset_bias(aid, name, trend, mood, usd, us_real, fed_dir, kind):
    sig, txt = [], []
    if trend:
        s = 1 if trend["dir"] == "up" else -1
        sig.append(("Tendance", s)); txt.append(f"Prix {'au-dessus' if s > 0 else 'en dessous'} de sa moyenne des 50 derniers jours.")
    if kind == "or":
        if usd:
            s = -1 if usd["dir"] == "up" else 1 if usd["dir"] == "down" else 0
            sig.append(("Dollar", s))
            if s:
                txt.append("Dollar " + ("fort : souvent un frein pour l'or." if s < 0 else "faible : souvent un soutien pour l'or."))
        if us_real is not None:
            s = -1 if us_real > 1.5 else 1 if us_real < 0.5 else 0
            sig.append(("Taux réel US", s))
            if s:
                txt.append(f"Taux réel américain {'élevé' if s < 0 else 'bas'} ({fr(us_real)} %) : {'moins' if s < 0 else 'plus'} d'intérêt pour l'or.")
        if mood.get("s") == -1:
            sig.append(("Peur", 1)); txt.append("Marchés nerveux : l'or sert souvent de refuge.")
    else:
        sig.append(("Sentiment", mood.get("s", 0)))
        if mood.get("s"):
            txt.append("Marchés " + ("calmes : favorable aux actifs risqués." if mood["s"] > 0 else "nerveux : défavorable aux actifs risqués."))
        if kind in ("btc", "nasdaq") and fed_dir:
            s = 1 if fed_dir == "down" else -1
            sig.append(("Fed", s)); txt.append(f"La Fed {'baisse' if s > 0 else 'monte'} ses taux : {'favorable' if s > 0 else 'défavorable'} à cet actif.")
        if kind == "petrole" and usd and usd["dir"]:
            s = -1 if usd["dir"] == "up" else 1
            sig.append(("Dollar", s)); txt.append("Dollar " + ("fort : le pétrole coûte plus cher hors des États-Unis, souvent un frein." if s < 0 else "faible : souvent un soutien pour le pétrole."))
    score = sum(s for _, s in sig)
    label, d = LABEL(score)
    return {"id": aid, "name": name, "label": label, "dir": d, "score": score, "signals": [{"name": n, "s": s} for n, s in sig],
            "text": " ".join(txt[:3]) or "Pas assez de données."}


def biases(zones, trends):
    real = {c: v(z.get("rate")) - v(z.get("cpi")) for c, z in zones.items() if v(z.get("rate")) is not None and v(z.get("cpi")) is not None}
    real_avg = sum(real.values()) / len(real) if real else None
    cur = [currency_bias(c, zones[c], real_avg) for c in ("USD", "EUR", "GBP") if c in zones]
    usd = next((b for b in cur if b["id"] == "USD"), None)
    mood = risk_mood(trends)
    uz = zones.get("USD", {})
    fed_dir = None
    if v(uz.get("rate")) is not None and v(uz.get("rate_before")) is not None and abs(v(uz["rate"]) - v(uz["rate_before"])) >= 0.1:
        fed_dir = "up" if v(uz["rate"]) > v(uz["rate_before"]) else "down"
    us_real = real.get("USD")
    assets = [asset_bias("OR", "Or", trends.get("OR"), mood, usd, us_real, fed_dir, "or"),
              asset_bias("PETROLE", "Pétrole WTI", trends.get("PETROLE"), mood, usd, us_real, fed_dir, "petrole"),
              asset_bias("BTC", "Bitcoin", trends.get("BTC"), mood, usd, us_real, fed_dir, "btc"),
              asset_bias("NASDAQ", "Nasdaq 100", trends.get("NASDAQ"), mood, usd, us_real, fed_dir, "nasdaq")]
    return cur + assets, mood


# ------------------------------------------------------------------ mise a jour du jour
def benin_day(ms):
    return datetime.fromtimestamp(ms / 1000 + 3600, UTC).strftime("%Y-%m-%d")


def update(previous, now_ms, get=http_get):
    """Une fois par jour (heure du Benin) ; sinon renvoie le precedent tel quel."""
    prev = previous if isinstance(previous, dict) and previous.get("day") else None
    if prev and prev.get("day") == benin_day(now_ms):
        try:
            age = now_ms - int(datetime.fromisoformat(prev["generatedAt"].replace("Z", "+00:00")).timestamp() * 1000)
        except (KeyError, ValueError):
            age = 10 ** 12
        if not prev.get("errors") or age < 3 * 3600 * 1000:            # une source en echec : nouvel essai au plus toutes les 3 h
            return prev
    data, errors = fetch_all(now_ms, get)
    zones = merge_previous(zones_from(data, now_ms), (prev or {}).get("zones"))
    trends = {k[2:]: v for k, v in data.items() if k.startswith("t_") and v}
    for k, t in ((prev or {}).get("trends") or {}).items():
        trends.setdefault(k, t)
    items, mood = biases(zones, trends)
    used = [{"name": SOURCES[k][0], "url": (SOURCES[k][1] or "https://www.bankofengland.co.uk/boeapps/database/").split("?")[0]}
            for k in ("fed", "bls", "bce", "ea_cpi", "ea_un", "boe", "uk_cpi", "uk_un", "marche")]
    return {"generatedAt": datetime.fromtimestamp(now_ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "day": benin_day(now_ms),
            "method": "règles simples (biais = somme de signaux), pas une prévision", "zones": zones, "trends": trends,
            "mood": mood, "biases": items, "sources": used, "errors": errors}
