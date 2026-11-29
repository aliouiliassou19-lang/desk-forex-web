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
  return { NBSP, price, benin, ago, statusOf, biasOf, readScanner, keyZones };
});
