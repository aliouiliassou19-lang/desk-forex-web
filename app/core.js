/* Desk Forex V2 : fonctions pures (testees avec node --test). Affichage en francais, heure du Benin (UTC+1). */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api; else root.Core = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const NBSP = " ";
  /** 1.09366 -> "1,09366" ; 59078.06 -> "59 078,1" (dec decimales). */
  function price(v, dec) {
    if (v === null || v === undefined || !Number.isFinite(+v)) return "–";
    return new Intl.NumberFormat("fr-FR", { minimumFractionDigits: dec, maximumFractionDigits: dec }).format(+v).replace(/\s/g, NBSP);
  }
  const p2 = (n) => String(n).padStart(2, "0");
  /** Heure du Benin "14:30" (avec date : "30/11 14:30"). */
  function benin(ms, withDate) {
    if (!Number.isFinite(ms)) return "–";
    const d = new Date(ms + 3600000);
    const hm = `${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`;
    return withDate ? `${p2(d.getUTCDate())}/${p2(d.getUTCMonth() + 1)} ${hm}` : hm;
  }
  /** "il y a 5 min", "il y a 2 h", "il y a 3 j". */
  function ago(ms, now) {
    const m = Math.max(0, Math.floor((now - ms) / 60000));
    if (m < 1) return "à l'instant";
    if (m < 60) return `il y a ${m} min`;
    if (m < 48 * 60) return `il y a ${Math.round(m / 60)} h`;
    return `il y a ${Math.round(m / 1440)} j`;
  }
  const STATUS = { valide: ["ok", "Setup valide"], approche: ["warn", "En approche"], rien: ["off", "Rien"] };
  const BIAS = { up: ["up", "▲ Haussier"], down: ["down", "▼ Baissier"] };
  const statusOf = (s) => STATUS[s] || STATUS.rien;
  const biasOf = (b) => (b && BIAS[b.dir]) || ["off", "◆ Neutre"];

  /** Lecture prudente de scanner.json -> {generatedMs, session, cards, alerts} ou null. */
  function readScanner(doc) {
    if (!doc || typeof doc !== "object" || !Array.isArray(doc.assets)) return null;
    const generatedMs = Date.parse(doc.generatedAt);
    if (!Number.isFinite(generatedMs)) return null;
    const cards = doc.assets.filter((c) => c && typeof c.id === "string" && typeof c.name === "string").map((c) => ({
      ...c, dec: Number.isInteger(c.dec) ? c.dec : 2, status: STATUS[c.status] ? c.status : "rien",
      score: Number.isFinite(c.score) ? Math.max(0, Math.min(5, c.score)) : 0,
      chart: Array.isArray(c.chart) ? c.chart.filter((b) => Array.isArray(b) && b.length === 5 && b.every(Number.isFinite)) : [],
    }));
    const order = { valide: 0, approche: 1, rien: 2 };
    cards.sort((a, b) => (a.error ? 1 : 0) - (b.error ? 1 : 0) || order[a.status] - order[b.status] || b.score - a.score);
    return { generatedMs, session: doc.session || null, cards, alerts: Array.isArray(doc.alerts) ? doc.alerts : [] };
  }
  /** Les 2 zones les plus proches du prix (une au-dessus, une en dessous si possible). */
  function keyZones(card) {
    const p = card.price, zs = Array.isArray(card.zones) ? card.zones : [];
    if (!Number.isFinite(p)) return zs.slice(0, 2);
    const above = zs.filter((z) => z.low > p).sort((a, b) => a.low - b.low)[0];
    const below = zs.filter((z) => z.high < p).sort((a, b) => b.high - a.high)[0];
    const inside = zs.find((z) => z.low <= p && p <= z.high);
    return [above, inside, below].filter(Boolean).slice(0, 2);
  }
  // ---------------------------------------------------------------- calendrier, journee a risque, briefing
  const ASSET_CCY = { EURUSD: ["EUR", "USD"], GBPUSD: ["GBP", "USD"] };      // les autres actifs : USD
  const ccyOf = (id) => ASSET_CCY[id] || ["USD"];
  const dayKey = (ms) => new Date(ms + 3600000).toISOString().slice(0, 10);   // jour du Benin
  const DAYS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"];
  function dayLabel(ms) {
    const d = new Date(ms + 3600000);
    return `${DAYS[d.getUTCDay()]} ${p2(d.getUTCDate())}/${p2(d.getUTCMonth() + 1)}`;
  }
  /** calendrier.json -> {fetchedMs, ok, events triees} (lecture prudente). */
  function readCalendar(doc) {
    const ev = (doc && Array.isArray(doc.events) ? doc.events : []).filter((e) => e && Number.isFinite(e.timeMs) &&
      ["USD", "EUR", "GBP"].includes(e.currency) && ["high", "medium"].includes(e.impact) && typeof e.event === "string")
      .sort((a, b) => a.timeMs - b.timeMs);
    return { fetchedMs: Number.isFinite(doc && doc.fetchedMs) ? doc.fetchedMs : null, ok: !!(doc && doc.ok), events: ev };
  }
  const todayEvents = (events, now) => events.filter((e) => dayKey(e.timeMs) === dayKey(now));
  /** Journee a risque : au moins une annonce forte aujourd'hui sur USD, EUR ou GBP (devises de tous tes actifs). */
  function riskDay(events, now) {
    const strong = todayEvents(events, now).filter((e) => e.impact === "high");
    return { risk: strong.length > 0, events: strong, next: strong.find((e) => e.timeMs > now - 30 * 60000) || null };
  }
  /** "dans 2 h 05", "dans 12 min", "en cours" (30 min apres), "passée". */
  function countdown(t, now) {
    const m = Math.round((t - now) / 60000);
    if (m < -30) return "passée";
    if (m <= 0) return "en cours";
    if (m < 60) return `dans ${m} min`;
    return `dans ${Math.floor(m / 60)} h ${p2(m % 60)}`;
  }
  /** Briefing d'un actif en 5 lignes au plus : biais + raison, 2 niveaux cles, annonce dangereuse du jour, statut du setup. */
  function briefLines(card, events, now) {
    const lines = [];
    const [, btxt] = biasOf(card.bias);
    lines.push({ k: "bias", text: `${btxt.replace(/^\S+\s/, "")} en H4${card.bias && card.bias.reason ? " : " + card.bias.reason.replace(/^\S+ \S+ en H4 : /, "") : ""}` });
    keyZones(card).forEach((z) => lines.push({ k: "level", text: `${z.label} : ${price(z.low, card.dec)} – ${price(z.high, card.dec)}` }));
    const ccy = ccyOf(card.id);
    const danger = todayEvents(events, now).filter((e) => e.impact === "high" && ccy.includes(e.currency));
    lines.push(danger.length
      ? { k: "news", danger: true, text: `Annonce dangereuse : ${danger.map((e) => `${benin(e.timeMs)} ${e.currency} ${e.event}`).join(" · ")}` }
      : { k: "news", text: "Aucune annonce forte aujourd'hui pour cet actif." });
    const [, stxt] = statusOf(card.status);
    lines.push({ k: "status", text: `Scanner : ${stxt.toLowerCase()} (${card.score || 0}/5)` });
    return lines.slice(0, 5);
  }
  /** fondamental.json -> {generatedMs, day, currencies, assets, mood, sources, method} ou null. */
  function readFondamental(doc) {
    if (!doc || !Array.isArray(doc.biases)) return null;
    const ok = (b) => b && typeof b.id === "string" && typeof b.name === "string";
    const all = doc.biases.filter(ok).map((b) => ({ ...b, score: Number.isFinite(b.score) ? b.score : 0, signals: Array.isArray(b.signals) ? b.signals : [] }));
    return { generatedMs: Date.parse(doc.generatedAt), day: doc.day, currencies: all.filter((b) => ["USD", "EUR", "GBP"].includes(b.id)),
      assets: all.filter((b) => !["USD", "EUR", "GBP"].includes(b.id)), mood: doc.mood || null, zones: doc.zones || {},
      sources: Array.isArray(doc.sources) ? doc.sources : [], method: doc.method || "", errors: Array.isArray(doc.errors) ? doc.errors : [] };
  }

  return { NBSP, price, benin, ago, statusOf, biasOf, readScanner, keyZones,
    ccyOf, dayKey, dayLabel, readCalendar, todayEvents, riskDay, countdown, briefLines, readFondamental };
});
