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
    if (card.bias || !card.tjr) lines.push({ k: "bias", text: `${btxt.replace(/^\S+\s/, "")} en H4${card.bias && card.bias.reason ? " : " + card.bias.reason.replace(/^\S+ \S+ en H4 : /, "") : ""}` });
    keyZones(card).forEach((z) => lines.push({ k: "level", text: `${z.label} : ${price(z.low, card.dec)} – ${price(z.high, card.dec)}` }));
    if (card.tjr && Array.isArray(card.levels) && card.levels.length) {
      lines.push({ k: "level", text: "Liquidité du jour : " + card.levels.map((lv) => `${lv.label} ${price(lv.p, card.dec)}`).join(" · ") });
    }
    const ccy = ccyOf(card.id);
    const danger = todayEvents(events, now).filter((e) => e.impact === "high" && ccy.includes(e.currency));
    lines.push(danger.length
      ? { k: "news", danger: true, text: `Annonce dangereuse : ${danger.map((e) => `${benin(e.timeMs)} ${e.currency} ${e.event}`).join(" · ")}` }
      : { k: "news", text: "Aucune annonce forte aujourd'hui pour cet actif." });
    const [, stxt] = statusOf(card.status);
    lines.push({ k: "status", text: card.tjr ? `TJR (M15) : ${card.tjr.state}` : `Scanner : ${stxt.toLowerCase()} (${card.score || 0}/5)` });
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

  /** textes.json (phase 4, textes IA) -> textes verifies, ou null. Le site garde le texte des regles si un texte manque. */
  function readTextes(doc) {
    if (!doc || doc.schema !== 1) return null;
    const str = (s, max) => (typeof s === "string" && s.trim() && s.length <= max ? s.trim() : null);
    const lines = (l, max, n) => (Array.isArray(l) ? l.map((s) => str(s, max)).filter(Boolean).slice(0, n) : []);
    const map = (o, fn) => Object.fromEntries(Object.entries(o && typeof o === "object" ? o : {}).map(([k, v]) => [k, fn(v)]).filter(([, v]) => v && v.length));
    const b = doc.briefing || {}, f = doc.fondamental || {};
    return { model: typeof doc.model === "string" ? doc.model : "IA",
      briefing: { day: b.day || null, assets: map(b.assets, (l) => lines(l, 200, 5)) },
      fondamental: { day: f.day || null, items: map(f.items, (t) => str(t, 400)) },
      alerts: map(doc.alerts, (l) => lines(l, 220, 3)) };
  }
  const modelName = (m) => (/haiku/i.test(m || "") ? "Claude Haiku" : "IA");

  // ---------------------------------------------------------------- journal (Supabase)
  const SETUPS = ["Prise de liquidité + CHoCH", "Retour sur zone", "Cassure", "Range", "Autre"];
  const TAGS = ["Aucune erreur", "Entrée trop tôt", "Entrée en retard", "Stop déplacé", "Sortie trop tôt", "FOMO",
    "Vengeance après une perte", "Peur", "Taille trop grosse", "Sans setup"];
  const net = (t) => (+t.profit || 0) - (+t.commission || 0) + (+t.swap || 0);
  /** Un groupe de trades -> {n, nR, winRate, expR, totalR, pnl}. Les trades sans stop ne comptent pas dans les R. */
  function group(list) {
    const rs = list.map((t) => t.r_multiple).filter((r) => r !== null && r !== undefined && Number.isFinite(+r)).map(Number);
    const wins = list.filter((t) => net(t) > 0).length;
    return { n: list.length, nR: rs.length, winRate: list.length ? wins / list.length : null,
      expR: rs.length ? rs.reduce((a, b) => a + b, 0) / rs.length : null, totalR: rs.reduce((a, b) => a + b, 0),
      pnl: Math.round(list.reduce((a, t) => a + net(t), 0) * 100) / 100 };
  }
  function by(list, keyFn) {
    const m = new Map();
    list.forEach((t) => { const k = keyFn(t) || "Non renseigné"; if (!m.has(k)) m.set(k, []); m.get(k).push(t); });
    return [...m.entries()].map(([key, l]) => ({ key, ...group(l) })).sort((a, b) => b.n - a.n);
  }
  /** Statistiques du journal : global, par setup, actif, session, et cout des trades hors plan. */
  function journalStats(trades) {
    const list = (trades || []).filter((t) => t && Number.isFinite(+t.profit));
    const off = list.filter((t) => t.plan_ok === false), inPlan = list.filter((t) => t.plan_ok === true);
    return { all: group(list), bySetup: by(list, (t) => t.setup), byAsset: by(list, (t) => String(t.symbol || "").replace(/m$/, "")),
      bySession: by(list, (t) => t.session), offPlan: group(off), inPlan: group(inPlan),
      todo: list.filter((t) => !t.setup || t.plan_ok === null || t.plan_ok === undefined || !t.tag).length };
  }
  /** Lien de connexion Supabase : #access_token=...&refresh_token=...&expires_in=... -> session ou null. */
  function parseAuthHash(hash) {
    const h = String(hash || "").replace(/^#/, "");
    if (!/access_token=/.test(h)) return null;
    const q = new URLSearchParams(h);
    const at = q.get("access_token"), rt = q.get("refresh_token"), exp = +q.get("expires_in") || 3600;
    return at && rt ? { access_token: at, refresh_token: rt, expires_at: Math.floor(Date.now() / 1000) + exp } : null;
  }
  /** Contenu d'un jeton JWT (sans verifier la signature : seulement pour lire l'id et l'e-mail affiches). */
  function jwtPayload(token) {
    try {
      const b = String(token).split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
      const s = typeof atob === "function" ? atob(b + "===".slice((b.length + 3) % 4)) : Buffer.from(b, "base64").toString("binary");
      return JSON.parse(decodeURIComponent(escape(s)));
    } catch (e) { return null; }
  }
  const maskEmail = (e) => String(e || "").replace(/^(.)[^@]*(@.).*(\..*)$/, "$1•••$2•••$3");

  return { NBSP, price, benin, ago, statusOf, biasOf, readScanner, keyZones,
    SETUPS, TAGS, net, journalStats, parseAuthHash, jwtPayload, maskEmail,
    ccyOf, dayKey, dayLabel, readCalendar, todayEvents, riskDay, countdown, briefLines, readFondamental, readTextes, modelName };
});
