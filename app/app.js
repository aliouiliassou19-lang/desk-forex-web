/* Desk Forex V2 : navigation (4 pages, barre en bas), horloge du Benin, outils partages. Aucun ordre. */
(function () {
  "use strict";
  const C = window.Core;
  const $ = (id) => document.getElementById(id);
  /** Construit un element sans innerHTML. */
  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? "" : v);
    }
    for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) n.append(k.nodeType ? k : String(k));
    return n;
  }
  const clear = (n) => { while (n.firstChild) n.removeChild(n.firstChild); return n; };
  const store = {
    get(k, d) { try { const v = localStorage.getItem("dfx2." + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("dfx2." + k, JSON.stringify(v)); } catch (e) { /* stockage indisponible */ } },
  };
  // donnees : branche « donnees » du depot (robot GitHub) ; en local, une copie dans app/donnees-locales/
  const LOCAL = /^(127\.0\.0\.1|localhost)$/.test(location.hostname);
  const DATA = LOCAL ? "donnees-locales/" : "https://raw.githubusercontent.com/aliouiliassou19-lang/desk-forex-web/donnees/";
  async function getJson(name) {
    const r = await fetch(DATA + name + "?t=" + Math.floor(Date.now() / 60000), { cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }
  // lecture partagee entre les pages (gardee 2 min) ; hors ligne : la derniere lecture reste utilisee
  const cache = {}, pending = {};
  async function data(name, maxAgeMs = 2 * 60000) {
    const c = cache[name];
    if (c && Date.now() - c.t < maxAgeMs) return c.v;
    if (pending[name]) return pending[name];
    pending[name] = getJson(name).then((v) => { cache[name] = { t: Date.now(), v }; return v; })
      .catch((e) => { if (c) return c.v; throw e; }).finally(() => { delete pending[name]; });
    return pending[name];
  }

  // ---------------------------------------------------------------- navigation
  const PAGES = ["aujourdhui", "scanner", "fondamental", "journal"];
  const hooks = {};
  function show(page) {
    if (!PAGES.includes(page)) page = "scanner";
    PAGES.forEach((p) => { $("page-" + p).hidden = p !== page; });
    document.querySelectorAll(".tabbar a").forEach((a) => { if (a.dataset.page === page) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    store.set("page", page);
    (hooks[page] || []).forEach((fn) => fn());
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", () => show(location.hash.slice(1)));

  // ---------------------------------------------------------------- horloge et session
  function tick() {
    const now = Date.now();
    $("clock").textContent = C.benin(now);
  }
  function setSession(label) {
    const p = $("sessionPill");
    p.textContent = label || "Hors session";
    p.className = "pill " + (label ? "up" : "off");
  }
  tick();
  setInterval(tick, 15000);

  window.Desk = { el, clear, store, getJson, data, onShow: (page, fn) => (hooks[page] = hooks[page] || []).push(fn), setSession, LOCAL };
  document.addEventListener("DOMContentLoaded", () => show(location.hash.slice(1) || store.get("page", "scanner")));

  // app installable : cache du squelette (sw.js)
  // facultatif (mode hors ligne). Le navigateur integre de l'app Claude refuse les service workers :
  // on ne tente pas l'enregistrement, pour ne pas laisser d'erreur « unknown error » dans la console.
  const NO_SW = /\bClaude\/\d/.test(navigator.userAgent);
  if ("serviceWorker" in navigator && !LOCAL && !NO_SW) navigator.serviceWorker.register("sw.js").catch(() => { /* facultatif */ });
})();
