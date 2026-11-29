/* Desk Forex V2 : page Scanner. Une carte par actif : biais H4, zones cles, statut du setup, score,
 * proposition chiffree (entree, SL, TP) et graphique M15 avec les zones (lightweight-charts, TradingView).
 * Les donnees viennent du robot GitHub (scanner.json, regles fixes, aucune IA). Aucun ordre. */
(function () {
  "use strict";
  const C = window.Core, D = window.Desk, LWC = window.LightweightCharts;
  if (!C || !D) return;
  const { el, clear } = D;
  const $ = (id) => document.getElementById(id);
  let data = null, loadedAt = 0, filter = D.store.get("scanFilter", "all");
  const charts = new Map();                                   // id de l'actif -> graphique ouvert

  // ---------------------------------------------------------------- graphique
  const COLORS = { up: "#22C55E", down: "#EF4444", zone: "#4C8DFF", level: "#93A3BE", entry: "#4C8DFF" };
  function drawChart(box, card) {
    if (!LWC || !card.chart.length) { box.append(el("p", { class: "empty" }, "Graphique indisponible.")); return null; }
    const dec = card.dec;
    const chart = LWC.createChart(box, {
      autoSize: true,
      // logo remplace par la mention TradingView sous le graphique (le logo injecte un style bloque par la CSP du site)
      layout: { background: { type: "solid", color: "#0E1524" }, textColor: "#93A3BE", fontSize: 11, attributionLogo: false },
      localization: { locale: "fr-FR", priceFormatter: (p) => C.price(p, dec) },
      grid: { vertLines: { color: "#18223A" }, horzLines: { color: "#18223A" } },
      rightPriceScale: { borderColor: "#1F2A40" },
      timeScale: { borderColor: "#1F2A40", timeVisible: true, secondsVisible: false },
      crosshair: { mode: 0 },
    });
    const s = chart.addCandlestickSeries({
      upColor: COLORS.up, downColor: COLORS.down, wickUpColor: COLORS.up, wickDownColor: COLORS.down, borderVisible: false,
      priceFormat: { type: "price", precision: dec, minMove: 1 / 10 ** dec },
    });
    // heure du Benin sur l'axe (UTC + 1 h)
    s.setData(card.chart.map(([t, o, h, l, c]) => ({ time: t + 3600, open: o, high: h, low: l, close: c })));
    const line = (price, color, title, style) => s.createPriceLine({ price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: !!title, title: title || "" });
    C.keyZones(card).forEach((z) => {
      line(z.high, COLORS.zone, z.label, 2);
      line(z.low, COLORS.zone, "", 2);
    });
    (card.levels || []).forEach((lv) => line(lv.p, COLORS.level, lv.label, 3));
    if (card.alert) {
      line(card.alert.entry, COLORS.entry, "Entrée", 0);
      line(card.alert.sl, COLORS.down, "SL", 0);
      line(card.alert.tp, COLORS.up, "TP", 0);
    }
    chart.timeScale().fitContent();
    return chart;
  }
  function closeChart(id) {
    const c = charts.get(id);
    if (c) { try { c.remove(); } catch (e) { /* deja ferme */ } charts.delete(id); }
  }

  // ---------------------------------------------------------------- carte
  function trade(card) {
    const a = card.alert, f = (v) => C.price(v, card.dec);
    return el("div", { class: "trade", role: "group", "aria-label": "Proposition chiffrée des règles" },
      el("div", {}, el("small", {}, "Entrée"), el("b", {}, f(a.entry))),
      el("div", { class: "sl" }, el("small", {}, "SL"), el("b", {}, f(a.sl))),
      el("div", { class: "tp" }, el("small", {}, "TP"), el("b", {}, f(a.tp))),
      el("div", {}, el("small", {}, "RR"), el("b", {}, String(a.rr).replace(".", ","))));
  }
  function cardEl(card, now) {
    const [scls, stxt] = C.statusOf(card.status), [bcls, btxt] = C.biasOf(card.bias);
    if (card.error) {
      return el("article", { class: "card asset" },
        el("div", { class: "asset-head" }, el("span", { class: "asset-name" }, card.name), el("span", { class: "pill off" }, "Indisponible")),
        el("p", { class: "reason" }, "Données indisponibles : " + card.error), el("p", { class: "src" }, "Source : " + card.source));
    }
    const art = el("article", { class: "card asset " + card.status, "data-status": card.status });
    art.append(
      el("div", { class: "asset-head" },
        el("div", {}, el("div", { class: "asset-name" }, card.name), el("div", { class: "asset-price mono" }, C.price(card.price, card.dec))),
        el("div", { class: "asset-pills" }, el("span", { class: "pill " + bcls }, btxt), el("span", { class: "pill " + scls }, stxt))),
      el("p", { class: "reason" }, card.bias ? card.bias.reason : ""));
    if (card.criteria && card.criteria.length) {
      const dots = el("span", { class: "score-dots", "aria-hidden": "true" });
      for (let i = 0; i < 5; i++) dots.append(el("i", { class: i < card.score ? "on" : "" }));
      art.append(el("div", { class: "score" }, dots, el("b", {}, `${card.score}/5`), el("span", { class: "muted small" }, "confluence")),
        el("ul", { class: "crit" }, card.criteria.map((c) => el("li", { class: c.ok ? "ok" : "" }, c.label))));
    }
    const kz = C.keyZones(card);
    if (kz.length) {
      art.append(el("div", { class: "zones" }, kz.map((z) => el("div", {}, el("span", {}, z.label),
        el("span", {}, `${C.price(z.low, card.dec)} – ${C.price(z.high, card.dec)}`)))));
    }
    if (card.alert) {
      art.append(el("p", { class: "small" }, el("b", {}, `Alerte ${card.alert.dir === "up" ? "à l'achat" : "à la vente"} · ${card.alert.session}`),
        " : ce que les règles ont détecté, pas un ordre."), trade(card));
    } else if (card.blocked) {
      art.append(el("p", { class: "blocked" }, "Setup détecté, mais pas d'alerte : " + card.blocked + "."));
    }
    if (card.stale && card.time) art.append(el("p", { class: "src" }, `Dernière bougie ${C.ago(card.time, now)} (marché fermé ?).`));
    art.append(el("p", { class: "src" }, "Source : " + card.source));
    const box = el("div", { class: "chart", hidden: true, role: "img", "aria-label": `Graphique M15 de ${card.name} avec les zones` });
    const legend = el("div", { class: "chart-legend", hidden: true },
      el("span", {}, el("i", { class: "lg-zone" }), "zones"), el("span", {}, el("i", { class: "lg-level" }), "liquidité"),
      card.alert ? el("span", {}, el("i", { class: "lg-trade" }), "entrée, SL, TP") : null,
      el("span", {}, "M15, heure du Bénin · graphique ",
        el("a", { href: "https://www.tradingview.com/", target: "_blank", rel: "noopener noreferrer" }, "TradingView Lightweight Charts™")));
    const btn = el("button", { class: "chart-btn", type: "button", "aria-expanded": "false" }, "Voir le graphique");
    btn.addEventListener("click", () => {
      const open = box.hidden;
      box.hidden = !open; legend.hidden = !open;
      btn.textContent = open ? "Masquer le graphique" : "Voir le graphique";
      btn.setAttribute("aria-expanded", String(open));
      if (open) { clear(box); const c = drawChart(box, card); if (c) charts.set(card.id, c); } else closeChart(card.id);
    });
    art.append(btn, box, legend);
    return art;
  }

  // ---------------------------------------------------------------- page
  function render() {
    const list = $("scanList"), now = Date.now();
    charts.forEach((_, id) => closeChart(id));
    clear(list);
    document.querySelectorAll("#page-scanner .chip").forEach((b) => b.classList.toggle("active", b.dataset.f === filter));
    if (!data) { list.append(el("div", { class: "card empty" }, loadedAt ? "Scanner indisponible pour le moment (hors ligne ?)." : "Chargement du scanner…")); return; }
    $("scanAge").textContent = `Mis à jour ${C.ago(data.generatedMs, now)} (${C.benin(data.generatedMs, true)})`;
    D.setSession(data.session);
    const shown = data.cards.filter((c) => filter === "all" || c.status === filter);
    if (!shown.length) { list.append(el("div", { class: "card empty" }, filter === "valide" ? "Aucun setup valide en ce moment." : "Aucun actif en approche en ce moment.")); return; }
    shown.forEach((c) => list.append(cardEl(c, now)));
  }
  async function load() {
    loadedAt = Date.now();
    try { const d = C.readScanner(await D.getJson("scanner.json")); if (d) data = d; } catch (e) { /* on garde la derniere lecture */ }
    render();
  }
  document.querySelectorAll("#page-scanner .chip").forEach((b) => b.addEventListener("click", () => { filter = b.dataset.f; D.store.set("scanFilter", filter); render(); }));
  D.onShow("scanner", () => { if (Date.now() - loadedAt > 2 * 60000) load(); });
  setInterval(() => { if (!$("page-scanner").hidden && !document.hidden) load(); }, 3 * 60000);
  window.DeskScanner = { get: () => data, load };
  load();
})();
