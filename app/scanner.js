/* Desk Forex V2 : page Scanner. Une carte par actif : modele TJR en M15 (etapes, niveaux de liquidite), statut,
 * proposition chiffree (entree, SL, TP) et graphique M15 avec les zones (lightweight-charts, TradingView).
 * Les donnees viennent du robot GitHub (scanner.json, regles fixes, aucune IA). Aucun ordre. */
(function () {
  "use strict";
  const C = window.Core, D = window.Desk, G = window.DeskChart;
  if (!C || !D || !G) return;
  const { el, clear } = D;
  const $ = (id) => document.getElementById(id);
  let data = null, loadedAt = 0, filter = D.store.get("scanFilter", "all");
  const charts = new Map();                                   // id de l'actif -> graphique ouvert

  // ---------------------------------------------------------------- graphique (app/chart.js)
  const drawChart = (box, card) => G.draw(box, { bars: card.chart, dec: card.dec, zones: C.keyZones(card), levels: card.levels || [],
    trade: card.alert ? { entry: card.alert.entry, sl: card.alert.sl, tp: card.alert.tp } : null });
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
        el("div", { class: "asset-pills" }, card.bias ? el("span", { class: "pill " + bcls }, btxt) : null, el("span", { class: "pill " + scls }, stxt))),
      ...(card.bias ? [el("p", { class: "reason" }, card.bias.reason)] : []));
    if (card.criteria && card.criteria.length) {
      const dots = el("span", { class: "score-dots", "aria-hidden": "true" });
      const n = card.criteria.length;
      for (let i = 0; i < n; i++) dots.append(el("i", { class: i < card.score ? "on" : "" }));
      art.append(el("div", { class: "score" }, dots, el("b", {}, `${card.score}/${n}`), el("span", { class: "muted small" }, card.tjr ? "étapes TJR" : "confluence")),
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
    if (card.tjr) {
      const t = card.tjr, a = t.alert;
      art.append(el("p", { class: "small" }, el("b", {}, "TJR : "), a ? `ordre limite ${a.dir === "up" ? "à l'achat" : "à la vente"} · ${a.session}` : t.state));
      if (a) {
        art.append(trade({ alert: a, dec: card.dec }),
          el("p", { class: "src" }, `Ordre valable jusqu'à ${C.benin(a.expires)} · sortie forcée à ${C.benin(a.exitBy)} (heure du Bénin).`));
      }
      art.append(el("p", { class: "src" }, t.stats));
    }
    if (card.stale && card.time) art.append(el("p", { class: "src" }, `Dernière bougie ${C.ago(card.time, now)} (marché fermé ?).`));
    art.append(el("p", { class: "src" }, "Source : " + card.source));
    const box = el("div", { class: "chart", hidden: true, role: "img", "aria-label": `Graphique M15 de ${card.name} avec les zones` });
    const legend = G.legend(el, !!card.alert);
    legend.hidden = true;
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
    try { const d = C.readScanner(await D.data("scanner.json")); if (d) data = d; } catch (e) { /* on garde la derniere lecture */ }
    render();
  }
  document.querySelectorAll("#page-scanner .chip").forEach((b) => b.addEventListener("click", () => { filter = b.dataset.f; D.store.set("scanFilter", filter); render(); }));
  D.onShow("scanner", () => { if (Date.now() - loadedAt > 2 * 60000) load(); });
  setInterval(() => { if (!$("page-scanner").hidden && !document.hidden) load(); }, 3 * 60000);
  window.DeskScanner = { get: () => data, load };
  load();
})();
