"""Desk Forex : modele TJR (sweep de liquidite + cassure de structure + FVG), regles FIGEES le 2026-12-13.

Meme logique que le backtest (C:\\Users\\HP\\.agents\\tjr\\tjr_bt.py, configuration « base »), reecrite sans
bibliotheque. Aucune bougie future n'est lue. Heures en UTC (Cotonou = UTC+1).

Resultat du backtest (MT5 Exness, 08/2021 -> 12/2026, frais compris) : 262 trades, 31 % gagnants,
-0,09 R par trade, PF 0,81. NON VALIDEE sur aucun marche : ajoutee au scanner a la demande de l'utilisateur,
pour la demo uniquement.

Achat (la vente est le miroir exact) :
 1. Niveaux : plus bas de la veille (PDL), bas du range d'Asie 00:00-07:00, bas du range de Londres 07:00-12:00
    (ce dernier pour New York seulement).
 2. Sweep entre 07:00 et 10:00 (Londres) ou 12:30 et 15:30 (New York) : meche sous un niveau pas encore touche
    aujourd'hui, cloture au-dessus.
 3. Cassure (MSS) dans les 8 bougies : cloture au-dessus du dernier plus haut M15 confirme (2 bougies de chaque cote)
    avant le sweep. Annule si le prix passe sous l'extreme du sweep.
 4. FVG haussier forme apres le sweep, taille >= 0,1 ATR14 ; le plus recent. Ordre limite au bord haut, valable
    8 bougies ; annule si le TP est touche avant, ou si l'extreme du sweep est depasse.
 5. SL = extreme du sweep - 0,1 ATR14 ; TP = 2R ; break-even a +1R ; sortie forcee a 17:00 UTC (18 h Cotonou).
 6. Une seule tentative par marche et par session.
"""
from __future__ import annotations

M15, DAY = 15 * 60000, 86400000
N_SW = 2
MAX_ATTENTE = 8
SORTIE_MIN = 17 * 60
RR = 2.0
NOM = "TJR"

# stats du backtest complet (developpement + hors echantillon), par marche du scanner
STATS = {
    "EURUSD": (43, 28, -0.06, 0.86), "GBPUSD": (43, 35, 0.05, 1.10), "XAUUSD": (35, 31, -0.21, 0.58),
    "XAGUSD": (26, 38, -0.09, 0.83), "USOIL": (39, 23, -0.26, 0.51), "BTCUSD": (40, 35, 0.03, 1.12),
    "NAS100": (36, 31, -0.11, 0.76),
}
GLOBAL = (262, 31, -0.09, 0.81)


def stats_txt(asset_id):
    n, w, e, pf = STATS.get(asset_id, GLOBAL)
    f = lambda v: f"{v:+.2f}".replace(".", ",")  # noqa: E731
    return (f"Backtest 2021-2026 sur ce marché : {n} trades, {w} % gagnants, {f(e)} R par trade, PF {pf:.2f}".replace(".", ",")
            + ". Stratégie NON validée (démo uniquement).")


def _session(mn):
    if 7 * 60 <= mn < 10 * 60:
        return "Londres"
    if 12 * 60 + 30 <= mn < 15 * 60 + 30:
        return "New York"
    return None


def _prepare(bars, crypto):
    n = len(bars)
    o = [b["o"] for b in bars]; h = [b["h"] for b in bars]; l = [b["l"] for b in bars]; c = [b["c"] for b in bars]
    jour = [b["t"] // DAY for b in bars]
    minute = [(b["t"] % DAY) // 60000 for b in bars]
    atr, prev = [], None
    for i in range(n):
        tr = h[i] - l[i] if i == 0 else max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        prev = tr if prev is None else prev + (tr - prev) / 14            # Wilder 14
        atr.append(prev)
    # plus haut / plus bas par jour, et ranges d'Asie et de Londres
    dh, dl, ah, al, lh, ll = {}, {}, {}, {}, {}, {}
    for i in range(n):
        d, mn = jour[i], minute[i]
        dh[d] = max(dh.get(d, h[i]), h[i]); dl[d] = min(dl.get(d, l[i]), l[i])
        if mn < 7 * 60:
            ah[d] = max(ah.get(d, h[i]), h[i]); al[d] = min(al.get(d, l[i]), l[i])
        elif mn < 12 * 60:
            lh[d] = max(lh.get(d, h[i]), h[i]); ll[d] = min(ll.get(d, l[i]), l[i])
    jours = sorted(d for d in dh if crypto or (d + 3) % 7 != 6)          # le dimanche soir n'est pas une journee
    veille, k = {}, -1
    for d in sorted(dh):
        while k + 1 < len(jours) and jours[k + 1] < d:
            k += 1
        veille[d] = jours[k] if k >= 0 else None
    # swings connus N_SW bougies apres
    last_sh, last_sl, cur_h, cur_l = [], [], None, None
    for i in range(n):
        p = i - N_SW
        if p >= N_SW:
            if h[p] > max(h[p - N_SW:p]) and h[p] > max(h[p + 1:p + N_SW + 1]):
                cur_h = h[p]
            if l[p] < min(l[p - N_SW:p]) and l[p] < min(l[p + 1:p + N_SW + 1]):
                cur_l = l[p]
        last_sh.append(cur_h); last_sl.append(cur_l)
    return dict(n=n, o=o, h=h, l=l, c=c, jour=jour, minute=minute, atr=atr, dh=dh, dl=dl, ah=ah, al=al, lh=lh, ll=ll,
                veille=veille, last_sh=last_sh, last_sl=last_sl)


def _levels(D, i):
    d, mn = D["jour"][i], D["minute"][i]
    v = D["veille"].get(d)
    niv_h = [("PDH", D["dh"].get(v) if v is not None else None)]
    niv_l = [("PDL", D["dl"].get(v) if v is not None else None)]
    if mn >= 7 * 60:
        niv_h.append(("AsieH", D["ah"].get(d))); niv_l.append(("AsieL", D["al"].get(d)))
    if mn >= 12 * 60:
        niv_h.append(("LonH", D["lh"].get(d))); niv_l.append(("LonL", D["ll"].get(d)))
    return niv_h, niv_l


COURTS = {"PDH": "Haut veille", "PDL": "Bas veille", "AsieH": "Haut Asie", "AsieL": "Bas Asie",
          "LonH": "Haut Londres", "LonL": "Bas Londres"}
ETAPES = ("Sweep d'un niveau de liquidité", "Cassure de structure (M15)", "FVG laissé par le mouvement",
          "Ordre limite placé sur le FVG")


def niveaux(closed, crypto=False):
    """Niveaux de liquidite connus a la derniere bougie cloturee (pour le graphique et le briefing)."""
    D = _prepare(closed, crypto)
    niv_h, niv_l = _levels(D, len(closed) - 1)
    return [{"p": v, "label": COURTS[nm]} for nm, v in niv_h + niv_l if v is not None]


NOMS = {"PDH": "plus haut de la veille", "PDL": "plus bas de la veille", "AsieH": "haut du range d'Asie",
        "AsieL": "bas du range d'Asie", "LonH": "haut du range de Londres", "LonL": "bas du range de Londres"}


def simulate(bars, crypto=False, spread=None):
    """Rejoue les regles sur les bougies CLOTUREES. -> (liste des ordres places, etat final).
    spread : liste (meme longueur) du spread de chaque bougie, en prix ; None = prix moyens (scanner)."""
    D = _prepare(bars, crypto)
    n, o, h, l, c, atr = D["n"], D["o"], D["h"], D["l"], D["c"], D["atr"]
    sp = spread or [0.0] * n
    ordres, etat, jour_courant, pris, sess_faite = [], None, None, {}, set()
    for i in range(1, n):
        mn, jr = D["minute"][i], D["jour"][i]
        if jr != jour_courant:
            etat, jour_courant, pris = None, jr, {}
        if etat is not None and etat["k"] == "pos":
            P, d = etat, etat["d"]
            if mn >= SORTIE_MIN:
                P["ordre"]["etat"] = "sortie 18 h"; etat = None
            else:
                lo_, hi_ = (l[i], h[i]) if d == 1 else (l[i] + sp[i], h[i] + sp[i])
                if (d == 1 and lo_ <= P["sl"]) or (d == -1 and hi_ >= P["sl"]):
                    P["ordre"]["etat"] = "break-even" if P["be"] else "stop touché"; etat = None
                elif ((d == 1 and hi_ >= P["tp"]) or (d == -1 and lo_ <= P["tp"])) and i > P["i"]:
                    P["ordre"]["etat"] = "objectif atteint"; etat = None
                elif not P["be"] and ((hi_ >= P["e"] + P["risk"]) if d == 1 else (lo_ <= P["e"] - P["risk"])):
                    P["be"], P["sl"] = True, P["e"]
        if etat is not None and etat["k"] == "ordre":
            R, d = etat, etat["d"]
            if i > R["exp"] or mn >= SORTIE_MIN:
                R["ordre"]["etat"] = "expiré"; etat = None
            elif (l[i] + sp[i] <= R["e"]) if d == 1 else (h[i] >= R["e"]):
                e = min(R["e"], o[i] + sp[i]) if d == 1 else max(R["e"], o[i])
                R["ordre"].update(etat="rempli", i_rempli=i)
                if (d == 1 and l[i] <= R["sl"]) or (d == -1 and h[i] + sp[i] >= R["sl"]):
                    R["ordre"]["etat"] = "stop touché"; etat = None
                else:
                    etat = {"k": "pos", "d": d, "i": i, "e": e, "sl": R["sl"], "tp": R["tp"], "risk": d * (e - R["sl"]),
                            "be": False, "ordre": R["ordre"]}
            elif (d == 1 and h[i] >= R["tp"]) or (d == -1 and l[i] + sp[i] <= R["tp"]):
                R["ordre"]["etat"] = "annulé (objectif atteint sans nous)"; etat = None
            elif (d == 1 and l[i] < R["ext"]) or (d == -1 and h[i] > R["ext"]):
                R["ordre"]["etat"] = "annulé (extrême du sweep dépassé)"; etat = None
        niv_h, niv_l = _levels(D, i)
        sess = _session(mn)
        if etat is not None and etat["k"] == "sweep":
            S, d = etat, etat["d"]
            if (d == 1 and l[i] < S["ext"]) or (d == -1 and h[i] > S["ext"]) or i > S["s"] + MAX_ATTENTE:
                etat = None
            elif (d == 1 and c[i] > S["ref"]) or (d == -1 and c[i] < S["ref"]):
                etat, mss, fvg = None, i, None
                for k in range(mss, S["s"] + 1, -1):
                    if d == 1 and l[k] > h[k - 2] and k - 2 >= S["s"] and l[k] - h[k - 2] >= 0.1 * atr[mss]:
                        fvg = (h[k - 2], l[k]); break
                    if d == -1 and h[k] < l[k - 2] and k - 2 >= S["s"] and l[k - 2] - h[k] >= 0.1 * atr[mss]:
                        fvg = (h[k], l[k - 2]); break
                if fvg is not None and (S["session"], jr) not in sess_faite:
                    e = fvg[1] if d == 1 else fvg[0]
                    sl = S["ext"] - d * 0.1 * atr[mss]
                    risk = d * (e - sl)
                    if risk > 0:
                        od = {"i": mss, "t": bars[mss]["t"], "dir": "up" if d == 1 else "down", "entry": e, "sl": sl,
                              "tp": e + d * RR * risk, "fvg": fvg, "ext": S["ext"], "level": S["level"],
                              "level_name": S["level_name"], "session": S["session"], "sweep_t": bars[S["s"]]["t"],
                              "exp_i": mss + MAX_ATTENTE, "etat": "en attente"}
                        ordres.append(od)
                        etat = {"k": "ordre", "d": d, "e": e, "sl": sl, "tp": od["tp"], "ext": S["ext"],
                                "exp": mss + MAX_ATTENTE, "ordre": od}
                        sess_faite.add((S["session"], jr))
        if (etat is None or etat["k"] == "sweep") and sess is not None and (sess, jr) not in sess_faite:
            bas = [(nm, v) for nm, v in niv_l if v is not None and not pris.get(nm) and l[i] < v and c[i] > v]
            hauts = [(nm, v) for nm, v in niv_h if v is not None and not pris.get(nm) and h[i] > v and c[i] < v]
            if bas and not hauts and D["last_sh"][i] is not None:
                etat = {"k": "sweep", "d": 1, "s": i, "ext": l[i], "ref": D["last_sh"][i], "session": sess,
                        "level": bas[0][1], "level_name": bas[0][0]}
            elif hauts and not bas and D["last_sl"][i] is not None:
                etat = {"k": "sweep", "d": -1, "s": i, "ext": h[i], "ref": D["last_sl"][i], "session": sess,
                        "level": hauts[0][1], "level_name": hauts[0][0]}
        for nm, v in niv_h:
            if v is not None and h[i] > v:
                pris[nm] = True
        for nm, v in niv_l:
            if v is not None and l[i] < v:
                pris[nm] = True
    return ordres, etat


def live(bars, now_ms, asset_id="", crypto=False, jours=6):
    """Evalue les dernieres bougies CLOTUREES. -> {"state": texte, "alert": dict|None}.
    Alerte = ordre limite place par les regles et encore en attente a la derniere bougie cloturee."""
    closed = [b for b in bars if b["t"] + M15 <= now_ms]
    closed = [b for b in closed if b["t"] >= closed[-1]["t"] - jours * DAY] if closed else []
    if len(closed) < 200:
        return {"state": "historique insuffisant", "alert": None, "stage": 0,
                "steps": [{"label": e, "ok": False} for e in ETAPES], "levels": []}
    ordres, etat = simulate(closed, crypto)
    last = len(closed) - 1
    if etat is None:
        state = "en attente d'un sweep (Londres 8 h-11 h, New York 13 h 30-16 h 30, heure du Bénin)"
    elif etat["k"] == "sweep":
        state = f"sweep du {NOMS[etat['level_name']]} ({etat['session']}), en attente de la cassure de structure"
    elif etat["k"] == "ordre":
        state = "ordre limite en attente sur le FVG"
    else:
        state = "trade théorique en cours"
    stage = 0 if etat is None else (1 if etat["k"] == "sweep" else 4)
    extra = {"stage": stage, "steps": [{"label": e, "ok": k < stage} for k, e in enumerate(ETAPES)],
             "levels": niveaux(closed, crypto)}
    od = ordres[-1] if ordres else None
    if not od or od["etat"] != "en attente" or not (etat and etat["k"] == "ordre") or last > od["exp_i"]:
        return {"state": state, "alert": None, **extra}
    up = od["dir"] == "up"
    jour0 = od["t"] - od["t"] % DAY
    expire = min(closed[od["i"]]["t"] + (MAX_ATTENTE + 1) * M15, jour0 + SORTIE_MIN * 60000)
    alert = {"dir": od["dir"], "entry": od["entry"], "sl": od["sl"], "tp": od["tp"], "rr": RR,
             "tp_label": "RR fixe 2", "kz": od["session"], "setup_t": od["t"], "expires": expire,
             "exit_by": jour0 + SORTIE_MIN * 60000, "level": od["level"], "zone": {"low": od["fvg"][0], "high": od["fvg"][1]},
             "order": "limite",
             "reasons": [f"Sweep du {NOMS[od['level_name']]} (mèche {'sous le' if up else 'au-dessus du'} niveau, clôture revenue)",
                         f"Cassure de structure {'haussière' if up else 'baissière'} en moins de 2 h",
                         f"FVG laissé par le mouvement : ordre limite au bord {'haut' if up else 'bas'} du FVG",
                         "SL derrière la mèche du sweep, TP à 2R, break-even à +1R, sortie forcée à 18 h (Bénin)"],
             "stats": stats_txt(asset_id)}
    return {"state": state, "alert": alert, **extra}
