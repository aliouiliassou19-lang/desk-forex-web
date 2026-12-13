// Tests des fonctions d'affichage de l'app V2 (app/core.js).
const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../app/core.js");

test("prix, heure du Benin, anciennete", () => {
  assert.equal(C.price(1.09366, 5), "1,09366");
  assert.equal(C.price(59078.06, 1), "59" + C.NBSP + "078,1");
  assert.equal(C.price(null, 2), "–");
  const t = Date.parse("2026-11-30T13:30:00Z");
  assert.equal(C.benin(t), "14:30");
  assert.equal(C.benin(t, true), "30/11 14:30");
  assert.equal(C.ago(t - 30000, t), "à l'instant");
  assert.equal(C.ago(t - 5 * 60000, t), "il y a 5 min");
  assert.equal(C.ago(t - 3 * 3600000, t), "il y a 3 h");
  assert.equal(C.ago(t - 4 * 86400000, t), "il y a 4 j");
});

test("lecture de scanner.json : tri, valeurs bornees, fichier abime", () => {
  const doc = { generatedAt: "2026-11-30T11:15:00Z", session: "Londres", alerts: [{ id: "a" }], assets: [
    { id: "EURUSD", name: "EUR/USD", status: "rien", score: 1, dec: 5, chart: [[1, 1, 1, 1, 1], [2, "x", 1, 1, 1]] },
    { id: "XAGUSD", name: "Argent", error: "HTTP 503" },
    { id: "BTCUSD", name: "BTC/USD", status: "valide", score: 9 },
    { id: "GBPUSD", name: "GBP/USD", status: "bizarre", score: 2 },
    { name: "sans id" },
  ] };
  const s = C.readScanner(doc);
  assert.deepEqual(s.cards.map((c) => c.id), ["BTCUSD", "GBPUSD", "EURUSD", "XAGUSD"]);   // valide d'abord, erreurs a la fin
  assert.equal(s.cards[0].score, 5);
  assert.equal(s.cards[1].status, "rien");
  assert.equal(s.cards[2].chart.length, 1);
  assert.equal(s.session, "Londres");
  assert.equal(C.readScanner(null), null);
  assert.equal(C.readScanner({ generatedAt: "x", assets: [] }), null);
});

test("statuts, biais et zones cles", () => {
  assert.deepEqual(C.statusOf("valide"), ["ok", "Setup valide"]);
  assert.deepEqual(C.statusOf("??"), ["off", "Rien"]);
  assert.deepEqual(C.biasOf({ dir: "down" }), ["down", "▼ Baissier"]);
  assert.deepEqual(C.biasOf({ dir: null }), ["off", "◆ Neutre"]);
  const card = { price: 100, zones: [{ label: "A", low: 103, high: 104 }, { label: "B", low: 101, high: 102 }, { label: "C", low: 95, high: 96 }, { label: "D", low: 97, high: 98 }] };
  assert.deepEqual(C.keyZones(card).map((z) => z.label), ["B", "D"]);                    // la plus proche au-dessus et en dessous
  assert.deepEqual(C.keyZones({ price: 100, zones: [{ label: "In", low: 99, high: 101 }] }).map((z) => z.label), ["In"]);
});

test("calendrier, journee a risque, compte a rebours", () => {
  const T = Date.parse("2026-12-08T09:00:00Z");
  const cal = C.readCalendar({ fetchedMs: T, ok: true, events: [
    { timeMs: Date.parse("2026-12-08T13:30:00Z"), currency: "USD", event: "Core PCE", impact: "high" },
    { timeMs: Date.parse("2026-12-08T09:00:00Z"), currency: "EUR", event: "PMI", impact: "medium" },
    { timeMs: Date.parse("2026-12-09T07:00:00Z"), currency: "GBP", event: "CPI", impact: "high" },
    { timeMs: Date.parse("2026-12-08T10:00:00Z"), currency: "JPY", event: "X", impact: "high" },
    { timeMs: "x", currency: "USD", event: "Y", impact: "high" } ] });
  assert.deepEqual(cal.events.map((e) => e.event), ["PMI", "Core PCE", "CPI"]);
  assert.equal(C.todayEvents(cal.events, T).length, 2);
  const r = C.riskDay(cal.events, T);
  assert.equal(r.risk, true);
  assert.equal(r.next.event, "Core PCE");
  assert.equal(C.riskDay(cal.events, Date.parse("2026-12-10T09:00:00Z")).risk, false);
  assert.equal(C.countdown(T + 125 * 60000, T), "dans 2 h 05");
  assert.equal(C.countdown(T + 12 * 60000, T), "dans 12 min");
  assert.equal(C.countdown(T - 10 * 60000, T), "en cours");
  assert.equal(C.countdown(T - 40 * 60000, T), "passée");
  assert.equal(C.dayLabel(Date.parse("2026-12-08T23:30:00Z")), "mercredi 09/12");       // 0 h 30 au Benin
  assert.deepEqual(C.ccyOf("GBPUSD"), ["GBP", "USD"]);
  assert.deepEqual(C.ccyOf("XAUUSD"), ["USD"]);
});

test("briefing d'un actif en 5 lignes au plus", () => {
  const T = Date.parse("2026-12-08T09:00:00Z");
  const events = [{ timeMs: Date.parse("2026-12-08T13:30:00Z"), currency: "USD", event: "Core PCE", impact: "high" },
    { timeMs: Date.parse("2026-12-08T10:00:00Z"), currency: "GBP", event: "BoE", impact: "high" }];
  const card = { id: "EURUSD", dec: 5, price: 1.1, status: "approche", score: 3, bias: { dir: "up", reason: "BOS haussier en H4 : clôture au-delà du dernier sommet (1,09500)" },
    zones: [{ label: "Résistance H1", low: 1.105, high: 1.106 }, { label: "Support H4", low: 1.09, high: 1.092 }] };
  const L = C.briefLines(card, events, T);
  assert.ok(L.length <= 5);
  assert.match(L[0].text, /^Haussier en H4 : clôture au-delà du dernier sommet/);
  assert.equal(L.filter((l) => l.k === "level").length, 2);
  const news = L.find((l) => l.k === "news");
  assert.equal(news.danger, true);
  assert.match(news.text, /14:30 USD Core PCE/);
  assert.doesNotMatch(news.text, /BoE/);                       // annonce GBP : pas pour l'EUR/USD
  assert.equal(L[L.length - 1].text, "Scanner : en approche (3/5)");
  const calm = C.briefLines({ ...card, id: "XAUUSD", bias: null, zones: [] }, [], T);
  assert.match(calm[0].text, /^Neutre en H4/);
  assert.match(calm[1].text, /Aucune annonce forte/);
});

test("briefing d'une carte TJR (M15) : niveaux du jour et etat du setup, sans biais H4", () => {
  const T = Date.parse("2026-12-08T09:00:00Z");
  const card = { id: "XAUUSD", dec: 2, price: 3770.5, status: "approche", score: 1, bias: null, zones: [],
    levels: [{ p: 3754.8, label: "Bas Asie" }, { p: 3790, label: "Haut Asie" }],
    tjr: { state: "sweep du bas du range d'Asie (Londres), en attente de la cassure de structure" } };
  const L = C.briefLines(card, [], T);
  assert.ok(!L.some((l) => l.k === "bias"));
  assert.match(L.find((l) => l.k === "level").text, /^Liquidité du jour : Bas Asie 3\u00a0754,80 · Haut Asie 3\u00a0790,00$|^Liquidité du jour : Bas Asie/);
  assert.equal(L[L.length - 1].text, "TJR (M15) : sweep du bas du range d'Asie (Londres), en attente de la cassure de structure");
});

test("lecture de fondamental.json", () => {
  const f = C.readFondamental({ generatedAt: "2026-12-08T09:00:00Z", day: "2026-12-08", method: "règles simples",
    biases: [{ id: "USD", name: "Dollar", label: "haussier", dir: "up", score: 2, signals: [], text: "t" }, { id: "OR", name: "Or", label: "neutre", score: "x" }, { nom: "?" }],
    mood: { label: "neutre" }, sources: [{ name: "BLS", url: "https://api.bls.gov" }], errors: [] });
  assert.deepEqual(f.currencies.map((b) => b.id), ["USD"]);
  assert.deepEqual(f.assets.map((b) => [b.id, b.score]), [["OR", 0]]);
  assert.equal(f.sources.length, 1);
  assert.equal(C.readFondamental({}), null);
});

test("journal : statistiques, hors plan, a completer", () => {
  const t = (o) => Object.assign({ profit: 0, commission: 0, swap: 0, r_multiple: null, setup: null, plan_ok: null, tag: null, symbol: "EURUSDm", session: "Londres" }, o);
  const list = [
    t({ profit: 30, r_multiple: 2, setup: "Retour sur zone", plan_ok: true, tag: "Aucune erreur" }),
    t({ profit: -15, commission: 1, r_multiple: -1, setup: "Retour sur zone", plan_ok: true, tag: "Aucune erreur" }),
    t({ profit: -40, r_multiple: -1, setup: "Cassure", plan_ok: false, tag: "FOMO", symbol: "XAUUSDm", session: "New York" }),
    t({ profit: 10, r_multiple: null }),
  ];
  const s = C.journalStats(list);
  assert.equal(s.all.n, 4);
  assert.equal(s.all.nR, 3);
  assert.equal(s.all.winRate, 0.5);
  assert.ok(Math.abs(s.all.expR - 0) < 1e-9);                  // (2 - 1 - 1) / 3
  assert.equal(s.all.pnl, -16);                                 // 30 - 16 - 40 + 10
  const zone = s.bySetup.find((g) => g.key === "Retour sur zone");
  assert.deepEqual([zone.n, zone.expR, zone.winRate], [2, 0.5, 0.5]);
  assert.equal(s.bySetup.find((g) => g.key === "Non renseigné").n, 1);
  assert.deepEqual(s.byAsset.map((g) => g.key).sort(), ["EURUSD", "XAUUSD"]);
  assert.deepEqual([s.offPlan.n, s.offPlan.totalR, s.offPlan.pnl], [1, -1, -40]);
  assert.equal(s.inPlan.expR, 0.5);
  assert.equal(s.todo, 1);
  assert.equal(C.journalStats([]).all.winRate, null);
});

test("connexion : lien e-mail et jeton", () => {
  const payload = Buffer.from(JSON.stringify({ sub: "abc-123", email: "ali@example.com" })).toString("base64").replace(/=+$/, "");
  const jwt = `x.${payload}.y`;
  const s = C.parseAuthHash(`#access_token=${jwt}&expires_in=3600&refresh_token=r1&token_type=bearer&type=magiclink`);
  assert.equal(s.refresh_token, "r1");
  assert.ok(s.expires_at > Date.now() / 1000);
  assert.equal(C.parseAuthHash("#journal"), null);
  assert.equal(C.jwtPayload(s.access_token).sub, "abc-123");
  assert.equal(C.jwtPayload("pas-un-jeton"), null);
  assert.equal(C.maskEmail("ali@example.com"), "a•••@e•••.com");
  assert.ok(C.SETUPS.length >= 4 && C.TAGS.includes("FOMO"));
});

test("textes IA : lecture prudente", () => {
  assert.equal(C.readTextes(null), null);
  assert.equal(C.readTextes({ schema: 2 }), null);
  const t = C.readTextes({ schema: 1, model: "claude-haiku-5-5",
    briefing: { day: "2026-12-09", assets: { XAUUSD: ["Ligne 1", "", 42, "x".repeat(300), "L2", "L3", "L4", "L5", "L6"], EURUSD: [] } },
    fondamental: { day: "2026-12-09", items: { USD: "Texte du dollar.", OR: 5 } },
    alerts: { "A-1": ["a", "b", "c", "d"], "A-2": "pas une liste" } });
  assert.deepEqual(t.briefing.assets.XAUUSD, ["Ligne 1", "L2", "L3", "L4", "L5"]);
  assert.equal(t.briefing.assets.EURUSD, undefined);
  assert.deepEqual(t.fondamental.items, { USD: "Texte du dollar." });
  assert.deepEqual(t.alerts, { "A-1": ["a", "b", "c"] });
  assert.equal(C.modelName(t.model), "Claude Haiku");
});
