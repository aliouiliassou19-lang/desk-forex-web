/* Desk Forex V2 : page Journal. Connexion par lien e-mail (Supabase), trades MT5 envoyes par le script du PC,
 * 3 champs a remplir (setup, plan respecte, erreur/emotion), capture facultative, statistiques.
 * Les trades sont prives : la base n'en montre qu'au compte connecte (regles RLS). Aucun ordre n'est passe. */
(function () {
  "use strict";
  const C = window.Core, D = window.Desk;
  if (!C || !D) return;
  const { el, clear } = D;
  const $ = (id) => document.getElementById(id);
  // adresse du projet et cle PUBLIQUE (« publishable ») : faites pour etre dans un site ; elles ne donnent
  // acces a aucun trade sans connexion (verifie : lecture refusee sans compte).
  const SB = "https://rnyjqppmzvrtyteonzlu.supabase.co";
  const ANON = "sb_publishable_ZznR0EDuxH7gOKQ3hUfilw_8WKJOTtA";
  const PAGE = 30;
  let session = D.store.get("sb", null), trades = null, shown = PAGE, flash = "", busy = false, loadedAt = 0;
  const thumbs = {};                                       // id du trade -> adresse locale de la capture (blob:)

  // ---------------------------------------------------------------- retour du lien e-mail (#access_token=...)
  (function readLink() {
    const h = location.hash || "";
    const s = C.parseAuthHash(h);
    if (s) { session = s; D.store.set("sb", s); flash = "Connecté."; }
    else if (/error_description=/.test(h)) {
      const q = new URLSearchParams(h.slice(1));
      flash = /expired|invalid/i.test(q.get("error_code") || q.get("error_description") || "")
        ? "Ce lien a expiré ou a déjà servi : demande-en un nouveau." : "Connexion refusée : " + (q.get("error_description") || "").slice(0, 120);
    } else return;
    history.replaceState(null, "", location.pathname + location.search + "#journal");
  })();

  // ---------------------------------------------------------------- appels Supabase (sans bibliotheque)
  async function call(path, opts = {}, auth = true) {
    const headers = Object.assign({ apikey: ANON }, opts.headers || {});
    if (auth) headers.Authorization = "Bearer " + (await token());
    const r = await fetch(SB + path, Object.assign({}, opts, { headers, credentials: "omit", referrerPolicy: "no-referrer", cache: "no-store" }));
    if (r.status === 401 && auth) { logout(true); throw new Error("Session expirée : reconnecte-toi."); }
    if (!r.ok) {
      let msg = "HTTP " + r.status;
      try { const j = await r.json(); msg = j.msg || j.message || j.error_description || j.error || msg; } catch (e) { /* corps vide */ }
      throw new Error(String(msg).slice(0, 160));
    }
    return r;
  }
  async function token() {
    if (!session) throw new Error("Non connecté.");
    if (session.expires_at - 60 > Date.now() / 1000) return session.access_token;
    const r = await fetch(SB + "/auth/v1/token?grant_type=refresh_token", { method: "POST", credentials: "omit",
      headers: { apikey: ANON, "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: session.refresh_token }) });
    if (!r.ok) { logout(true); throw new Error("Session expirée : reconnecte-toi."); }
    const j = await r.json();
    session = { access_token: j.access_token, refresh_token: j.refresh_token, expires_at: Math.floor(Date.now() / 1000) + (j.expires_in || 3600) };
    D.store.set("sb", session);
    return session.access_token;
  }
  function logout(silent) {
    if (session && !silent) fetch(SB + "/auth/v1/logout", { method: "POST", credentials: "omit",
      headers: { apikey: ANON, Authorization: "Bearer " + session.access_token } }).catch(() => {});
    session = null; trades = null; D.store.set("sb", null);
    Object.values(thumbs).forEach((u) => URL.revokeObjectURL(u));
    Object.keys(thumbs).forEach((k) => delete thumbs[k]);
    if (!silent) flash = "Déconnecté.";
    render();
  }
  const me = () => (session && C.jwtPayload(session.access_token)) || {};

  async function sendLink(email) {
    await call("/auth/v1/otp?redirect_to=" + encodeURIComponent(location.origin + location.pathname), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, create_user: false }) }, false);
  }
  async function loginPassword(email, password) {
    const r = await call("/auth/v1/token?grant_type=password", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }) }, false);
    const j = await r.json();
    session = { access_token: j.access_token, refresh_token: j.refresh_token, expires_at: Math.floor(Date.now() / 1000) + (j.expires_in || 3600) };
    D.store.set("sb", session);
  }
  async function loadTrades() {
    const r = await call("/rest/v1/trades?select=*&order=close_time.desc&limit=2000");
    trades = await r.json();
    loadedAt = Date.now();
  }
  async function patch(t, fields) {
    await call("/rest/v1/trades?id=eq." + encodeURIComponent(t.id), { method: "PATCH",
      headers: { "Content-Type": "application/json", Prefer: "return=minimal" },
      body: JSON.stringify(Object.assign({}, fields, { updated_at: new Date().toISOString() })) });
    Object.assign(t, fields);
  }

  // ---------------------------------------------------------------- capture d'ecran (privee, 2 Mo maximum)
  async function shrink(file) {
    try {
      const img = await createImageBitmap(file);
      const k = Math.min(1, 1600 / Math.max(img.width, img.height));
      const cv = document.createElement("canvas");
      cv.width = Math.round(img.width * k); cv.height = Math.round(img.height * k);
      cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height);
      const blob = await new Promise((ok) => cv.toBlob(ok, "image/jpeg", 0.82));
      if (blob) return blob;
    } catch (e) { /* format non lisible ici : on garde le fichier tel quel */ }
    return file;
  }
  async function upload(t, file) {
    const blob = await shrink(file);
    if (!/^image\/(jpeg|png|webp)$/.test(blob.type)) throw new Error("Image refusée : JPEG, PNG ou WebP seulement.");
    if (blob.size > 2 * 1024 * 1024) throw new Error("Image trop lourde (2 Mo au maximum).");
    const path = `${me().sub}/${t.id}-${Date.now()}.${blob.type.split("/")[1].replace("jpeg", "jpg")}`;
    await call("/storage/v1/object/captures/" + path, { method: "POST", headers: { "Content-Type": blob.type }, body: blob });
    const old = t.screenshot_path;
    await patch(t, { screenshot_path: path });
    if (old) call("/storage/v1/object/captures/" + old, { method: "DELETE" }).catch(() => {});
    if (thumbs[t.id]) { URL.revokeObjectURL(thumbs[t.id]); delete thumbs[t.id]; }
  }
  async function thumb(t) {
    if (!thumbs[t.id]) {
      const r = await call("/storage/v1/object/authenticated/captures/" + t.screenshot_path);
      thumbs[t.id] = URL.createObjectURL(await r.blob());
    }
    return thumbs[t.id];
  }

  // ---------------------------------------------------------------- affichage
  const ms = (iso) => Date.parse(iso);
  const sym = (s) => String(s || "").replace(/m$/, "");
  const rTxt = (r) => (r === null || r === undefined ? "– R" : `${+r > 0 ? "+" : ""}${C.price(r, 2)} R`);
  const pctTxt = (x) => (x === null ? "–" : `${Math.round(x * 100)} %`);
  const money = (v) => `${v > 0 ? "+" : ""}${C.price(v, 2)}`;
  const tone = (v) => (v === null || v === undefined || +v === 0 ? "" : +v > 0 ? "up" : "down");
  const durTxt = (m) => (m === null || m === undefined ? "" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`);
  const incomplete = (t) => !t.setup || t.plan_ok === null || t.plan_ok === undefined || !t.tag;

  function note(box, text, cls) { box.append(el("p", { class: "jr-note " + (cls || "") , role: "status" }, text)); }

  function loginView(box) {
    const email = el("input", { type: "email", id: "jrEmail", autocomplete: "email", required: true, placeholder: "ton e-mail", "aria-label": "E-mail" });
    const pwd = el("input", { type: "password", id: "jrPwd", autocomplete: "current-password", placeholder: "mot de passe", "aria-label": "Mot de passe", hidden: true });
    const msg = el("p", { class: "jr-note", role: "status" }, flash);
    const go = el("button", { type: "submit", class: "btn primary" }, "Recevoir le lien de connexion");
    const toggle = el("button", { type: "button", class: "linkish", onclick: () => {
      pwd.hidden = !pwd.hidden; go.textContent = pwd.hidden ? "Recevoir le lien de connexion" : "Se connecter";
      toggle.textContent = pwd.hidden ? "Utiliser plutôt mon mot de passe" : "Utiliser plutôt le lien par e-mail";
    } }, "Utiliser plutôt mon mot de passe");
    const form = el("form", { class: "card jr-login", onsubmit: async (e) => {
      e.preventDefault();
      if (busy) return;
      busy = true; go.disabled = true; msg.className = "jr-note";
      try {
        if (pwd.hidden) {
          await sendLink(email.value.trim());
          msg.textContent = "Lien envoyé : ouvre l'e-mail de Supabase sur cet appareil et touche le lien (il expire au bout d'une heure).";
        } else {
          await loginPassword(email.value.trim(), pwd.value);
          pwd.value = ""; flash = "Connecté."; busy = false; return refresh();
        }
      } catch (err) {
        msg.className = "jr-note bad";
        msg.textContent = /rate|seconds|limit/i.test(err.message) ? "Trop de demandes : attends quelques minutes avant de redemander un lien."
          : /signups not allowed|not found|Invalid login/i.test(err.message) ? "E-mail ou mot de passe inconnu pour ce journal." : "Échec : " + err.message;
      } finally { busy = false; go.disabled = false; }
    } },
    el("h2", { class: "sec first" }, "Connexion"),
    el("p", { class: "muted small" }, "Ton journal est privé : on n'y voit que tes trades, et seulement une fois connecté. Le lien est envoyé à l'e-mail du compte créé dans Supabase."),
    email, pwd, go, toggle, msg);
    box.append(form);
  }

  function kpi(label, value, cls, sub) {
    return el("div", { class: "kpi" }, el("small", {}, label), el("b", { class: cls || "" }, value), sub ? el("small", {}, sub) : null);
  }
  function table(title, rows) {
    if (!rows.length) return null;
    return el("div", { class: "card jr-table" }, el("h3", {}, title),
      el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, ""), el("th", {}, "Trades"), el("th", {}, "Réussite"), el("th", {}, "Espérance"))),
        el("tbody", {}, rows.map((g) => el("tr", {}, el("th", { scope: "row" }, g.key), el("td", {}, g.n), el("td", {}, pctTxt(g.winRate)),
          el("td", { class: tone(g.expR) }, g.expR === null ? "–" : rTxt(Math.round(g.expR * 100) / 100)))))));
  }

  function statsView(box) {
    const s = C.journalStats(trades);
    box.append(el("div", { class: "kpis" },
      kpi("Trades", String(s.all.n), "", s.todo ? `${s.todo} à compléter` : "tout est rempli"),
      kpi("Réussite", pctTxt(s.all.winRate), ""),
      kpi("Espérance", s.all.expR === null ? "–" : rTxt(Math.round(s.all.expR * 100) / 100), tone(s.all.expR), `sur ${s.all.nR} trade(s) avec stop`),
      kpi("Résultat net", money(s.all.pnl), tone(s.all.pnl), "frais et swap inclus")));
    const off = s.offPlan, inn = s.inPlan;
    box.append(el("div", { class: "card jr-off" }, el("h3", {}, "Coût des trades hors plan"),
      off.n ? el("p", {}, el("b", { class: tone(off.pnl) }, `${money(off.pnl)} · ${rTxt(Math.round(off.totalR * 100) / 100)}`),
        ` sur ${off.n} trade(s) hors plan` + (inn.n ? `. Dans le plan : espérance ${inn.expR === null ? "–" : rTxt(Math.round(inn.expR * 100) / 100)} sur ${inn.n} trade(s).` : "."))
        : el("p", { class: "muted" }, "Aucun trade marqué « hors plan » pour l'instant. Réponds à « Plan respecté ? » sur chaque trade pour voir ce chiffre.")));
    box.append(el("div", { class: "cards" }, table("Par setup", s.bySetup), table("Par actif", s.byAsset), table("Par session", s.bySession)));
  }

  function select(label, options, value, onChange) {
    const sel = el("select", { "aria-label": label, onchange: (e) => onChange(e.target.value || null) },
      el("option", { value: "" }, label + "…"), options.map((o) => el("option", { value: o, selected: o === value }, o)));
    return sel;
  }

  function tradeCard(t) {
    const status = el("span", { class: "jr-save muted small", role: "status" });
    const save = async (fields) => {
      status.textContent = "Enregistrement…"; status.className = "jr-save muted small";
      try { await patch(t, fields); status.textContent = "Enregistré ✓"; art.classList.toggle("todo", incomplete(t)); renderStats(); }
      catch (e) { status.textContent = "Échec : " + e.message; status.className = "jr-save bad small"; }
    };
    const yes = el("button", { type: "button", class: "chip" + (t.plan_ok === true ? " active" : ""), "aria-pressed": String(t.plan_ok === true) }, "Oui");
    const no = el("button", { type: "button", class: "chip" + (t.plan_ok === false ? " active" : ""), "aria-pressed": String(t.plan_ok === false) }, "Non");
    const setPlan = (v) => { yes.classList.toggle("active", v === true); no.classList.toggle("active", v === false);
      yes.setAttribute("aria-pressed", String(v === true)); no.setAttribute("aria-pressed", String(v === false)); save({ plan_ok: v }); };
    yes.addEventListener("click", () => setPlan(t.plan_ok === true ? null : true));
    no.addEventListener("click", () => setPlan(t.plan_ok === false ? null : false));

    const shot = el("div", { class: "jr-shot" });
    const fileIn = el("input", { type: "file", accept: "image/jpeg,image/png,image/webp", hidden: true, onchange: async (e) => {
      const f = e.target.files && e.target.files[0];
      e.target.value = "";
      if (!f) return;
      status.textContent = "Envoi de la capture…";
      try { await upload(t, f); status.textContent = "Capture enregistrée ✓"; drawShot(true); }
      catch (err) { status.textContent = "Échec : " + err.message; status.className = "jr-save bad small"; }
    } });
    function drawShot(open) {
      clear(shot);
      shot.append(fileIn, el("button", { type: "button", class: "linkish", onclick: () => fileIn.click() }, t.screenshot_path ? "Remplacer la capture" : "Ajouter une capture"));
      if (!t.screenshot_path) return;
      const view = el("button", { type: "button", class: "linkish" }, "Voir la capture");
      const sep = document.createTextNode(" · ");
      shot.append(sep, view);
      const show = async () => {
        view.remove(); sep.remove();
        try { shot.append(el("img", { src: await thumb(t), alt: `Capture du trade ${sym(t.symbol)}`, class: "jr-img", loading: "lazy" })); }
        catch (e) { shot.append(el("span", { class: "bad small" }, "Capture illisible : " + e.message)); }
      };
      view.addEventListener("click", show);
      if (open) show();
    }
    drawShot(false);

    const art = el("article", { class: "card jr-trade" + (incomplete(t) ? " todo" : "") },
      el("div", { class: "asset-head" },
        el("div", {}, el("span", { class: "asset-name" }, sym(t.symbol)), " ",
          el("span", { class: "pill " + (t.side === "buy" ? "up" : "down") }, t.side === "buy" ? "Achat" : "Vente"),
          el("div", { class: "muted small" }, `${C.dayLabel(ms(t.close_time))} · ${C.benin(ms(t.open_time))} → ${C.benin(ms(t.close_time))} · ${durTxt(t.duration_min)} · ${t.session || ""}`)),
        el("div", { class: "jr-res" }, el("b", { class: tone(t.r_multiple ?? C.net(t)) }, rTxt(t.r_multiple)),
          el("small", { class: tone(C.net(t)) }, money(Math.round(C.net(t) * 100) / 100)))),
      el("div", { class: "jr-fields" },
        el("label", {}, el("small", {}, "Setup"), select("Choisir", C.SETUPS, t.setup, (v) => save({ setup: v }))),
        el("div", {}, el("small", {}, "Plan respecté ?"), el("div", { class: "jr-yn" }, yes, no)),
        el("label", {}, el("small", {}, "Erreur ou émotion"), select("Choisir", C.TAGS, t.tag, (v) => save({ tag: v })))),
      el("div", { class: "jr-foot" }, shot, status));
    return art;
  }

  function renderStats() { const b = $("jrStats"); if (b && trades) { clear(b); statsView(b); } }

  function render() {
    const box = clear($("journalBox"));
    if (!session) { loginView(box); flash = ""; return; }
    const who = el("div", { class: "jr-who" }, el("span", { class: "muted small" }, "Connecté : " + C.maskEmail(me().email)),
      el("button", { type: "button", class: "linkish", onclick: () => logout(false) }, "Se déconnecter"));
    box.append(who);
    if (flash) { note(box, flash); flash = ""; }
    if (!trades) { box.append(el("p", { class: "empty" }, "Chargement de tes trades…")); return; }
    if (!trades.length) {
      box.append(el("div", { class: "card" }, el("p", {}, "Aucun trade pour l'instant."),
        el("p", { class: "muted small" }, "Les trades fermés dans MT5 arrivent seuls toutes les 15 minutes quand ton PC est allumé avec MT5 ouvert (tâche « Desk Forex - journal MT5 »).")));
      return;
    }
    box.append(el("h2", { class: "sec" }, "Statistiques"), el("div", { id: "jrStats" }));
    renderStats();
    box.append(el("div", { class: "page-head" }, el("h2", { class: "sec" }, "Mes trades"),
      el("span", { class: "muted small" }, `mis à jour ${C.ago(loadedAt, Date.now())}`)));
    const list = el("div", { class: "cards" });
    trades.slice(0, shown).forEach((t) => list.append(tradeCard(t)));
    box.append(list);
    if (trades.length > shown) box.append(el("button", { type: "button", class: "btn more", onclick: () => { shown += PAGE; render(); } }, `Voir ${Math.min(PAGE, trades.length - shown)} de plus`));
    box.append(el("p", { class: "muted small" }, "Le résultat en R se calcule avec le premier stop connu. Sans stop, le trade compte dans la réussite et le résultat, pas dans l'espérance."));
  }

  async function refresh() {
    render();
    if (!session) return;
    try { await loadTrades(); }
    catch (e) { if (session) flash = "Lecture impossible : " + e.message; }
    render();
  }

  D.onShow("journal", () => { if (!trades || Date.now() - loadedAt > 5 * 60000) refresh(); else render(); });
})();
