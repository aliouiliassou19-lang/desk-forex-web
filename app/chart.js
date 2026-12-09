/* Desk Forex V2 : graphique M15 partage (cartes du Scanner, captures des alertes).
 * TradingView Lightweight Charts 4.2.0 (Apache 2.0), enregistre dans app/vendor. Heure du Benin sur l'axe. */
(function () {
  "use strict";
  const C = window.Core, LWC = window.LightweightCharts;
  const COLORS = { up: "#22C55E", down: "#EF4444", zone: "#4C8DFF", level: "#93A3BE", entry: "#4C8DFF" };
  /**
   * box : element ; o : {bars: [[t_sec, o, h, l, c], ...], dec, zones: [{low, high, label}], levels: [{p, label}],
   *                      trade: {entry, sl, tp} | null}
   * -> graphique (a fermer avec .remove()) ou null
   */
  function draw(box, o) {
    if (!LWC || !o.bars || !o.bars.length) {
      const p = document.createElement("p"); p.className = "empty"; p.textContent = "Graphique indisponible."; box.append(p);
      return null;
    }
    const dec = o.dec == null ? 2 : o.dec;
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
    s.setData(o.bars.map(([t, op, h, l, c]) => ({ time: t + 3600, open: op, high: h, low: l, close: c })));   // heure du Benin
    const line = (price, color, title, style) => s.createPriceLine({ price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: !!title, title: title || "" });
    (o.zones || []).forEach((z) => { line(z.high, COLORS.zone, z.label, 2); line(z.low, COLORS.zone, "", 2); });
    (o.levels || []).forEach((lv) => line(lv.p, COLORS.level, lv.label, 3));
    if (o.trade) {
      line(o.trade.entry, COLORS.entry, "Entrée", 0);
      line(o.trade.sl, COLORS.down, "SL", 0);
      line(o.trade.tp, COLORS.up, "TP", 0);
    }
    chart.timeScale().fitContent();
    return chart;
  }
  /** Legende sous le graphique, avec la mention TradingView demandee par la licence. */
  function legend(el, withTrade) {
    return el("div", { class: "chart-legend" },
      el("span", {}, el("i", { class: "lg-zone" }), "zones"), el("span", {}, el("i", { class: "lg-level" }), "liquidité"),
      withTrade ? el("span", {}, el("i", { class: "lg-trade" }), "entrée, SL, TP") : null,
      el("span", {}, "M15, heure du Bénin · graphique ",
        el("a", { href: "https://www.tradingview.com/", target: "_blank", rel: "noopener noreferrer" }, "TradingView Lightweight Charts™")));
  }
  window.DeskChart = { draw, legend };
})();
