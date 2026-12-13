/* Desk Forex V2 : page Aujourd'hui. Journee a risque, annonces fortes du jour (compte a rebours),
 * alertes du scanner du jour (avec leur capture) et briefing de 5 lignes au plus par actif.
 * Briefing par regles a partir du scanner ; l'IA l'expliquera en phase 4. Aucun ordre, aucun conseil. */
(function () {
  "use strict";
  const C = window.Core, D = window.Desk, G = window.DeskChart;
  if (!C || !D || !G) return;
  const { el, clear } = D;
  const $ = (id) => document.getElementById(id);
  let scan = null, cal = null, txt = null, loadedAt = 0;
  const charts = new Map();

  function renderRisk(now) {
    const box = clear($("riskBox"));
    if (!cal) { box.className = "risk off"; box.append(el("p", {}, "Calendrier indisponible pour le moment.")); return; }
    const r = C.riskDay(cal.events, now);
    box.className = "risk " + (r.risk ? "on" : "calm");
    box.append(el("div", { class: "risk-title" }, el("b", {}, r.risk ? "Journée à risque" : "Journée calme"),
      r.next ? el("span", { class: "risk-count mono" }, C.countdown(r.next.timeMs, now)) : null),
      el("p", {}, r.risk
        ? `${r.events.length} annonce${r.events.length > 1 ? "s" : ""} forte${r.events.length > 1 ? "s" : ""} aujourd'hui sur le dollar, l'euro ou la livre : ce sont les devises de tous tes actifs. Pas de nouveau trade 30 min avant et après.`
        : "Aucune annonce forte aujourd'hui sur le dollar, l'euro ou la livre."));
  }

  function renderNews(now) {
    const box = clear($("todayNews"));
    if (!cal) { box.append(el("p", { class: "empty" }, "Calendrier indisponible.")); return; }
    const ev = C.todayEvents(cal.events, now).filter((e) => e.impact === "high");
    if (!ev.length) { box.append(el("p", { class: "empty" }, "Aucune annonce forte aujourd'hui.")); return; }
    ev.forEach((e) => {
      const cd = C.countdown(e.timeMs, now);
      box.append(el("div", { class: "news-row" + (cd === "passée" ? " past" : cd === "en cours" ? " live" : "") },
        el("span", { class: "news-time mono" }, C.benin(e.timeMs)),
        el("span", { class: "ccy" }, e.currency),
        el("span", { class: "news-name" }, e.event,
          e.forecast || e.previous ? el("small", {}, ` prév. ${e.forecast || "–"} · préc. ${e.previous || "–"}`) : null),
        el("span", { class: "news-count" }, cd)));
    });
  }

  function alertCard(a) {
    const f = (v) => C.price(v, a.dec);
    const up = a.dir === "up";
    const art = el("article", { class: "card alert-card" },
      el("div", { class: "asset-head" },
        el("div", {}, el("div", { class: "asset-name" }, a.name), el("small", { class: "muted" }, `${C.benin(a.t)} · ${a.session || ""}`)),
        el("div", { class: "asset-pills" }, el("span", { class: "pill " + (up ? "up" : "down") }, up ? "▲ À l'achat" : "▼ À la vente"),
          el("span", { class: "pill ok" }, a.strategy === "TJR" ? "TJR" : `${a.score}/5`))),
      el("div", { class: "trade" },
        el("div", {}, el("small", {}, "Entrée"), el("b", {}, f(a.entry))),
        el("div", { class: "sl" }, el("small", {}, "SL"), el("b", {}, f(a.sl))),
        el("div", { class: "tp" }, el("small", {}, "TP"), el("b", {}, f(a.tp))),
        el("div", {}, el("small", {}, "RR"), el("b", {}, String(a.rr).replace(".", ",")))),
      el("ul", { class: "crit" }, (a.criteria || []).map((c) => el("li", { class: "ok" }, c))),
      txt && txt.alerts[a.id] ? el("div", { class: "ai-box" }, el("ol", { class: "brief" }, txt.alerts[a.id].map((l) => el("li", {}, l))),
        el("small", { class: "ai-tag" }, `Explication rédigée par ${C.modelName(txt.model)} à partir des règles`)) : null,
      a.strategy === "TJR" ? el("p", { class: "small" }, el("b", {}, "Ordre limite"),
        ` à l'entrée, valable jusqu'à ${C.benin(a.expires)} · sortie forcée à ${C.benin(a.exitBy)} (heure du Bénin).`) : null,
      a.stats ? el("p", { class: "blocked" }, a.stats) : null,
      el("p", { class: "src" }, "Ce que les règles ont détecté, pas un ordre : vérifie sur ton graphique MT5."));
    const box = el("div", { class: "chart", hidden: true, role: "img", "aria-label": `Capture de l'alerte ${a.name}` });
    const leg = G.legend(el, true); leg.hidden = true;
    const btn = el("button", { class: "chart-btn", type: "button", "aria-expanded": "false" }, "Voir la capture");
    btn.addEventListener("click", () => {
      const open = box.hidden;
      box.hidden = !open; leg.hidden = !open;
      btn.textContent = open ? "Masquer la capture" : "Voir la capture";
      btn.setAttribute("aria-expanded", String(open));
      const old = charts.get(a.id);
      if (old) { try { old.remove(); } catch (e) { /* */ } charts.delete(a.id); }
      if (open) {
        clear(box);
        const c = G.draw(box, { bars: a.chart || [], dec: a.dec, zones: a.zone ? [a.zone] : [],
          levels: a.sweep ? [{ p: a.sweep.level, label: a.sweep.label }] : [], trade: { entry: a.entry, sl: a.sl, tp: a.tp } });
        if (c) charts.set(a.id, c);
      }
    });
    art.append(btn, box, leg);
    return art;
  }

  function renderAlerts() {
    const box = clear($("todayAlerts"));
    charts.forEach((c) => { try { c.remove(); } catch (e) { /* */ } }); charts.clear();
    if (!scan) { box.append(el("div", { class: "card empty" }, "Scanner indisponible pour le moment.")); return; }
    const today = C.dayKey(Date.now());
    const list = scan.alerts.filter((a) => Number.isFinite(a.t) && C.dayKey(a.t) === today);      // seulement celles du jour
    if (!list.length) {
      box.append(el("div", { class: "card empty" }, "Aucune alerte aujourd'hui pour l'instant. Le scanner passe toutes les 15 min, de 8 h à 22 h, du lundi au vendredi."));
      return;
    }
    list.forEach((a) => box.append(alertCard(a)));
  }

  function renderBrief(now) {
    const box = clear($("todayBrief"));
    if (!scan) return;
    scan.cards.filter((c) => !c.error).forEach((card) => {
      const [bcls, btxt] = C.biasOf(card.bias);
      const biasPill = card.bias ? el("span", { class: "pill " + bcls }, btxt) : el("span", { class: "pill off" }, "TJR M15");
      const ai = txt && txt.briefing.day === C.dayKey(now) ? txt.briefing.assets[card.id] : null;
      box.append(el("article", { class: "card brief-card" },
        el("div", { class: "asset-head" }, el("div", {}, el("div", { class: "asset-name" }, card.name), el("div", { class: "brief-price mono" }, C.price(card.price, card.dec))),
          biasPill),
        ai ? el("ol", { class: "brief" }, ai.map((l) => el("li", {}, l)),
          C.briefLines(card, [], now).filter((l) => l.k === "status").map((l) => el("li", { class: "status" }, l.text)))
          : el("ol", { class: "brief" }, C.briefLines(card, cal ? cal.events : [], now).map((l) =>
            el("li", { class: l.k + (l.danger ? " danger" : "") }, l.text))),
        ai ? el("small", { class: "ai-tag" }, `Rédigé par ${C.modelName(txt.model)} à partir des règles`) : null));
    });
  }

  function render() {
    const now = Date.now();
    $("todayDate").textContent = C.dayLabel(now).replace(/^./, (c) => c.toUpperCase());
    renderRisk(now); renderNews(now); renderAlerts(); renderBrief(now);
  }
  async function load() {
    loadedAt = Date.now();
    const [s, c, t] = await Promise.allSettled([D.data("scanner.json"), D.data("calendrier.json", 10 * 60000), D.data("textes.json")]);
    if (t.status === "fulfilled") txt = C.readTextes(t.value) || txt;
    if (s.status === "fulfilled") scan = C.readScanner(s.value) || scan;
    if (c.status === "fulfilled") cal = C.readCalendar(c.value);
    render();
  }
  D.onShow("aujourdhui", () => { if (Date.now() - loadedAt > 2 * 60000) load(); else render(); });
  setInterval(() => { if (!$("page-aujourdhui").hidden && !document.hidden) { const n = Date.now(); renderRisk(n); renderNews(n); } }, 30000);
  setInterval(() => { if (!$("page-aujourdhui").hidden && !document.hidden) load(); }, 3 * 60000);
  load();
})();
