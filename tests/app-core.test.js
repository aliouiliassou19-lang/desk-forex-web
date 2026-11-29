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
