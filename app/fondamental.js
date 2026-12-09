/* Desk Forex V2 : page Fondamental. Biais par devise et par actif (regles simples, une mise a jour par jour,
 * date et sources affichees) et calendrier economique de la semaine (USD, EUR, GBP). Aucun conseil. */
(function () {
  "use strict";
  const C = window.Core, D = window.Desk;
  if (!C || !D) return;
  const { el, clear } = D;
  const $ = (id) => document.getElementById(id);
  let fon = null, cal = null, txt = null, loadedAt = 0;
  let ccy = D.store.get("calCcy", "all"), imp = D.store.get("calImp", "all");
  const pct = (p) => (p && Number.isFinite(p.value) ? `${C.price(p.value, 2).replace(/,?0+$/, "").replace(/,$/, "")} %` : "–");
  const monthOf = (p) => (p && p.date ? p.date.slice(0, 7).split("-").reverse().join("/") : "");
  const dateOf = (p) => (p && p.date ? (p.date.length >= 10 ? p.date.slice(0, 10).split("-").reverse().join("/") : monthOf(p)) : "");

  const aiText = (b) => (txt && fon && txt.fondamental.day === fon.day ? txt.fondamental.items[b.id] : null);
  function biasCard(b, zone) {
    const [cls] = C.biasOf({ dir: b.dir });
    const art = el("article", { class: "card bias-card" },
      el("div", { class: "asset-head" }, el("span", { class: "asset-name" }, b.name),
        el("span", { class: "pill " + cls }, b.label.charAt(0).toUpperCase() + b.label.slice(1))),
      el("p", { class: "bias-text" }, aiText(b) || b.text));
    if (aiText(b)) art.append(el("small", { class: "ai-tag" }, `Rédigé par ${C.modelName(txt.model)} à partir des chiffres et du biais des règles`));
    if (zone) {
      art.append(el("div", { class: "figs" },
        el("div", {}, el("small", {}, "Taux directeur"), el("b", {}, pct(zone.rate)), el("small", {}, dateOf(zone.rate))),
        el("div", {}, el("small", {}, "Inflation"), el("b", {}, pct(zone.cpi)), el("small", {}, monthOf(zone.cpi))),
        el("div", {}, el("small", {}, "Chômage"), el("b", {}, pct(zone.unemp)), el("small", {}, monthOf(zone.unemp)))));
    }
    art.append(el("div", { class: "signals" }, b.signals.map((s) =>
      el("span", { class: "sig " + (s.s > 0 ? "up" : s.s < 0 ? "down" : "flat") }, `${s.s > 0 ? "▲" : s.s < 0 ? "▼" : "◆"} ${s.name}`))));
    return art;
  }

  function renderBiases() {
    const head = clear($("fonHead")), cur = clear($("fonCcy")), ass = clear($("fonAssets")), src = clear($("fonSources"));
    if (!fon) { head.append(el("p", { class: "empty" }, "Fondamental indisponible pour le moment.")); return; }
    head.append(el("p", { class: "muted small" }, `Mis à jour ${C.dayLabel(fon.generatedMs)} à ${C.benin(fon.generatedMs)} (heure du Bénin), une fois par jour. `,
      el("b", {}, "Biais calculés par règles simples"), " à partir des chiffres officiels : ce n'est ni une prévision ni un conseil."));
    if (fon.mood) head.append(el("p", { class: "mood" }, el("b", {}, "Sentiment de risque : "), fon.mood.text || fon.mood.label));
    fon.currencies.forEach((b) => cur.append(biasCard(b, fon.zones[b.id])));
    fon.assets.forEach((b) => ass.append(biasCard(b, null)));
    src.append(el("span", {}, "Sources : "));
    fon.sources.forEach((s, i) => src.append(i ? " · " : "", el("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.name)));
    if (fon.errors.length) src.append(el("p", { class: "src" }, `${fon.errors.length} source(s) indisponible(s) à la dernière lecture : les dernières valeurs connues sont affichées avec leur date.`));
  }

  function renderCalendar() {
    const box = clear($("calList"));
    document.querySelectorAll("#calCcy .chip").forEach((b) => b.classList.toggle("active", b.dataset.v === ccy));
    document.querySelectorAll("#calImp .chip").forEach((b) => b.classList.toggle("active", b.dataset.v === imp));
    if (!cal) { box.append(el("p", { class: "empty" }, "Calendrier indisponible pour le moment.")); return; }
    const now = Date.now();
    const ev = cal.events.filter((e) => (ccy === "all" || e.currency === ccy) && (imp === "all" || e.impact === imp));
    $("calAge").textContent = cal.fetchedMs ? `ForexFactory, lu ${C.ago(cal.fetchedMs, now)} · semaine en cours` : "";
    if (!ev.length) { box.append(el("p", { class: "empty" }, "Aucune annonce avec ces filtres cette semaine.")); return; }
    let day = null;
    ev.forEach((e) => {
      const k = C.dayKey(e.timeMs);
      if (k !== day) {
        day = k;
        box.append(el("h3", { class: "cal-day" }, C.dayLabel(e.timeMs).replace(/^./, (c) => c.toUpperCase()) + (k === C.dayKey(now) ? " · aujourd'hui" : "")));
      }
      box.append(el("div", { class: "news-row" + (e.timeMs < now - 30 * 60000 ? " past" : "") },
        el("span", { class: "news-time mono" }, C.benin(e.timeMs)),
        el("span", { class: "ccy" }, e.currency),
        el("span", { class: "news-name" }, e.event, e.forecast || e.previous ? el("small", {}, ` prév. ${e.forecast || "–"} · préc. ${e.previous || "–"}`) : null),
        el("span", { class: "pill " + (e.impact === "high" ? "down" : "warn") }, e.impact === "high" ? "Fort" : "Moyen")));
    });
  }

  function render() { renderBiases(); renderCalendar(); }
  async function load() {
    loadedAt = Date.now();
    const [f, c, t] = await Promise.allSettled([D.data("fondamental.json", 30 * 60000), D.data("calendrier.json", 10 * 60000), D.data("textes.json")]);
    if (t.status === "fulfilled") txt = C.readTextes(t.value) || txt;
    if (f.status === "fulfilled") fon = C.readFondamental(f.value) || fon;
    if (c.status === "fulfilled") cal = C.readCalendar(c.value);
    render();
  }
  document.querySelectorAll("#calCcy .chip").forEach((b) => b.addEventListener("click", () => { ccy = b.dataset.v; D.store.set("calCcy", ccy); renderCalendar(); }));
  document.querySelectorAll("#calImp .chip").forEach((b) => b.addEventListener("click", () => { imp = b.dataset.v; D.store.set("calImp", imp); renderCalendar(); }));
  D.onShow("fondamental", () => { if (Date.now() - loadedAt > 10 * 60000) load(); });
  load();
})();
