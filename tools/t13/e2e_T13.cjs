#!/usr/bin/env node
// e2e_T13.cjs - T13 end-to-end run of the Rocket Designer (UI_SPEC 5.9, 5.21; UX-RD1-3, RD6-8, UX-NW1, DES-08-10, QA-04,
// CERT-07; verify_T13 Q1, P1, S1, R1, K1, U1). Playwright over CDP into the installed app's WebView2 window on the laptop
// (source "webview2"), or a local Chrome against the development sidecar in the cloud (source "chrome-cloud", which
// verify_T13 never counts). The rockets are our own (the starter rocket, tools/t13/big_rocket.json).
//
// Usage
//   node e2e_T13.cjs --cdp 9333 --out results/T13 --source webview2
//   node e2e_T13.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Writes <out>/ui/e2e.json and >= 8 screenshots. Exit 0 when the run finished (verify_T13 judges), 2 when it could not run.
"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");

const args = {};
for (let i = 2; i < process.argv.length; i++) {
  const a = process.argv[i];
  if (a.startsWith("--")) {
    const next = process.argv[i + 1];
    if (next === undefined || next.startsWith("--")) args[a.slice(2)] = true;
    else { args[a.slice(2)] = next; i++; }
  }
}
const OUT = path.resolve(args.out || "results/T13");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
const BIG = JSON.parse(fs.readFileSync(path.join(__dirname, "big_rocket.json"), "utf8")).design;
// deliberate refusals this run makes (a locked part, a part where it cannot sit): the sidecar answers 422
const EXPECTED = /422 \(Unprocessable/;

function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean);
  for (const t of tries) {
    try { const m = require(t); if (m.chromium) return m; } catch (_) { /* next */ }
  }
  throw new Error(`playwright-core not found (tried ${tries.join(", ")}); set PLAYWRIGHT_CORE`);
}

async function getPage(pw) {
  const { chromium } = pw;
  if (args.cdp) {
    const endpoint = `http://127.0.0.1:${args.cdp}`;
    let browser = null;
    for (let k = 0; k < 60 && !browser; k++) {
      try { browser = await chromium.connectOverCDP(endpoint, { timeout: 5000 }); } catch (_) { await sleep(1000); }
    }
    if (!browser) throw new Error(`no CDP endpoint at ${endpoint}`);
    for (let k = 0; k < 120; k++) {
      for (const ctx of browser.contexts()) {
        for (const p of ctx.pages()) {
          const u = p.url();
          if (/^http:\/\/127\.0\.0\.1:\d+\//.test(u) && !u.includes("/auth")) return { page: p, close: async () => { /* leave the app running */ } };
        }
      }
      await sleep(500);
    }
    throw new Error("the app window never reached the sidecar page");
  }
  const browser = await chromium.launch({ executablePath: args.chrome, headless: true,
    args: ["--no-sandbox", "--disable-background-networking", "--disable-component-update", "--no-first-run"] });
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  await page.goto(args.url);
  return { page, close: () => browser.close() };
}

async function run(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), screenshots: [], coverage: {}, perf: {}, notes: [] };
  const cov = (id, name, ok, detail) => {
    (R.coverage[id] = R.coverage[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) });
    if (!ok) log(`  FAILED ${id}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300));
  };
  // every in-page call has a watchdog: a blocked page or a lost answer fails the step by name instead of hanging the run
  const ev = (fn, arg, ms = 30000) => {
    let t;
    return Promise.race([page.evaluate(fn, arg).finally(() => clearTimeout(t)),
      new Promise((_, rej) => { t = setTimeout(() => rej(new Error(`page call timed out after ${ms} ms: ${String(fn).replace(/\s+/g, " ").slice(0, 120)}`)), ms); })]);
  };
  let consoleErrors = [];
  const allErrors = [];
  page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); allErrors.push(m.text()); } });
  page.on("pageerror", (e) => { consoleErrors.push(`pageerror: ${e.message}`); allErrors.push(`pageerror: ${e.message}`); });
  const requests = [];
  page.on("request", (r) => requests.push(r.url()));
  const cdp = await page.context().newCDPSession(page);
  const size = async (w, h) => { await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false }); await sleep(400); };
  await size(W, H);
  const api = (method, p, body) => ev(async ([m, pp, b]) => {
    const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, p, body]);
  const nav = async (id) => {
    const ms = await ev(async (id) => {
      const t0 = performance.now();
      const shown = new Promise((r) => addEventListener("rs:pageshown", (e) => r(e.detail && e.detail.ms), { once: true }));
      location.hash = `#/${id}`;
      const m = await Promise.race([shown, new Promise((r) => setTimeout(() => r(null), 4000))]);
      return m == null ? performance.now() - t0 : m;
    }, id);
    await sleep(250);
    return ms;
  };
  const waitFor = async (fn, arg, ms = 30000, step = 100) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { const v = await ev(fn, arg); if (v) return v; await sleep(step); }
    return null;
  };
  const settle = async (ms = 600) => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(ms); };
  const setTheme = async (theme) => { await ev((t) => window.__rs.prefs.set({ theme: t }), theme); await sleep(500); };
  const shot = async (name, theme, w = W, h = H) => {
    await ev(() => { const a = document.activeElement; if (a && a.blur && !a.closest(".modal")) a.blur(); });
    await settle(700);
    const file = `T13_designer_${name}_${theme}_${w}x${h}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    R.screenshots.push({ page: "designer", name, theme, file, w, h, dpr: 1, console_errors: consoleErrors.filter((e) => !EXPECTED.test(e)), overflow_x: overflow });
    consoleErrors = [];
  };
  const D = (fn, arg) => ev(fn, arg);
  const designOf = async () => (await api("GET", "/v1/design/state")).body;
  const flat = (d) => { const out = []; const w = (c, p) => { out.push({ ...c, parent: p }); for (const k of c.children || []) w(k, c.id); }; if (d) w(d.rocket, null); return out; };
  const idle = async () => { const t0 = Date.now(); await waitFor(() => window.__designer && !window.__designer.S.busyEdits && !window.__designer.S.inflight && !window.__designer.S.pending, null, 20000, 50); if (Date.now() - t0 > 15000) log("  idle waited", Date.now() - t0, "ms", JSON.stringify(await ev(() => ({ b: window.__designer.S.busyEdits, i: !!window.__designer.S.inflight, p: !!window.__designer.S.pending })))); await settle(300); };
  const strip = () => ev(() => Object.fromEntries([...document.querySelectorAll("#rd-strip .rd-strip-value")].map((e) => [e.id.replace("rd-strip-", ""), { text: e.textContent, raw: e.dataset.raw }])));

  // ---------------------------------------------------------------- start: app ready, Full mode, a new project
  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(3500);                                               // the idle prefetch of page code (main.js) has run
  await api("POST", "/v1/project/new", { name: "T13 e2e" });
  await api("POST", "/v1/project/settings", { mode: "full" });
  await ev(() => window.__rs.project.refresh());
  await setTheme("dark");

  // ---------------------------------------------------------------- S1 page switch (UX-PF1): first visit, then later visits
  await nav("home");
  const first = await nav("designer");
  const later = [];
  for (let k = 0; k < 4; k++) { await nav("aero"); later.push(await nav("designer")); }
  R.perf.page_switch = { first_ms: first, later_ms: later };
  log(`page switch to the Designer: first ${first.toFixed(1)} ms, later ${Math.max(...later).toFixed(1)} ms`);

  // ---------------------------------------------------------------- K1 keyboard only: a 4-component rocket from a new project
  await waitFor(() => !!document.querySelector("#rd-empty:not([hidden]) button"), null, 15000);
  await ev(() => {
    window.__k1 = 0;
    const count = (e) => { if (e.isTrusted) window.__k1++; };
    for (const t of ["pointerdown", "pointerup", "pointermove", "mousedown", "mouseup", "mousemove", "wheel", "dragstart", "drop"]) addEventListener(t, count, true);
    window.__k1off = () => { for (const t of ["pointerdown", "pointerup", "pointermove", "mousedown", "mouseup", "mousemove", "wheel", "dragstart", "drop"]) removeEventListener(t, count, true); };
    document.body.focus();
  });
  const tabTo = async (pred, arg = null, max = 160) => {
    for (let k = 0; k < max; k++) {
      await page.keyboard.press("Tab");
      if (await ev(pred, arg)) return true;
    }
    return false;
  };
  let kOk = true;
  kOk = kOk && await tabTo(() => document.activeElement && /Start an empty rocket/.test(document.activeElement.textContent));
  await page.keyboard.press("Enter");
  await waitFor(() => window.__designer && window.__designer.S.design, null, 15000);
  await idle();
  for (const key of ["nose_cone", "body_tube", "trapezoid_fins", "parachute"]) {
    const found = await tabTo((k) => document.activeElement && document.activeElement.id === `rd-add-${k}`, key);
    kOk = kOk && found;
    await page.keyboard.press("Enter");
    await idle();
  }
  const kd = await designOf();
  const kf = flat(kd.design);
  const tube = kf.find((c) => c.type === "body_tube");
  const kstrip = await strip();
  R.keyboard = { pointer_events: await ev(() => { window.__k1off(); return window.__k1; }), types: kf.map((c) => c.type),
    inside_body_tube: tube ? kf.filter((c) => c.parent === tube.id).map((c) => c.type) : [],
    numbers_shown: !!(kstrip.mass && /\d/.test(kstrip.mass.text) && kstrip.margin && /\d/.test(kstrip.margin.text)), reached_all_buttons: kOk };
  log(`keyboard only: ${R.keyboard.types.join(", ")}; pointer events ${R.keyboard.pointer_events}`);

  // ---------------------------------------------------------------- UX-NW1 wizard, CERT-07 Simple path
  await page.click("#topbar button[aria-label='New project (wizard)']");
  await waitFor(() => document.querySelectorAll(".nw-card").length === 6, null, 8000);
  const wz = await ev(() => [...document.querySelectorAll(".nw-card")].map((c) => ({ id: c.id, disabled: c.getAttribute("aria-disabled") === "true", text: c.textContent })));
  cov("UX-NW1", "the wizard has the six UI_SPEC choices", wz.length === 6 && ["simple", "solid", "hybrid", "liquid", "ork", "example"].every((k) => wz.some((c) => c.id === `nw-${k}`)), wz.map((c) => c.id));
  cov("UX-NW1", "unavailable modules are disabled with the reason (liquid T26-T27; hybrid available from T20)",
    wz.filter((c) => c.disabled).map((c) => c.id).sort().join() === "nw-liquid" && wz.filter((c) => c.disabled).every((c) => /Not available yet: arrives in/.test(c.text)));
  await shot("wizard", "dark");
  await page.click("#nw-simple");
  await page.click(".modal .btn.danger, .modal .btn.primary").catch(() => {});      // discard the unsaved keyboard rocket if asked
  await waitFor(() => location.hash === "#/designer" && window.__designer.S.design && window.__designer.S.mounts.length && document.querySelector("#rd-choose-motor.rd-next"), null, 15000);
  await idle();
  if (process.env.T13_DEBUG) { await page.screenshot({ path: "/tmp/dbg_simple.png" }); log("DEBUG errs", JSON.stringify(allErrors).slice(0, 800)); log("DEBUG S", JSON.stringify(await ev(() => ({ rev: window.__designer.S.revision, design: !!window.__designer.S.design, mounts: window.__designer.S.mounts.length, hash: location.hash, proj: window.__rs.project.project.status.revision, next: window.__rsNext, modal: !!document.querySelector(".modal") })))); }
  const simple = await ev(() => ({ mode: window.__rs.project.project.status.mode, solidShown: !!document.querySelector('#sidebar .nav-item[data-page="solid"]'),
    next: !!document.querySelector("#rd-choose-motor.rd-next"), banner: (document.querySelector("#rd-banner") || {}).textContent || "" }));
  cov("CERT-07", "Simple path: the wizard's first card opens Simple mode on the Designer with a starter rocket", simple.mode === "simple" && !simple.solidShown, simple);
  cov("UX-NW1", "it lands on a page with the next step highlighted (choose a motor)", simple.next && /Next step/.test(simple.banner), simple);
  const none = await ev(() => [...document.querySelectorAll('.page:not([hidden]) .empty, .page:not([hidden]) .empty-actions')].filter((e) => e.getClientRects().length && /no rocket yet|Import a design file/.test(e.textContent)).length);
  cov("UX-NW1", "beside the drawn rocket the page does not say that the project has none", none === 0, none);
  await shot("simple_next_step", "dark");
  await page.click("#rd-choose-motor");
  await waitFor(() => document.querySelectorAll("#rd-motor-list [data-key]").length > 0, null, 10000);
  const fits = await ev(() => ({ fit: document.getElementById("rd-motor-fit").checked, count: document.getElementById("rd-motor-count").textContent,
    dias: [...document.querySelectorAll("#rd-motor-list [data-key]")].map((b) => b.textContent.split("·").pop().trim()) }));
  cov("CERT-07", "the motor chooser lists motors that fit the mount first (38 mm)", fits.fit && fits.dias.length > 0 && fits.dias.every((t) => t === "38 mm") && /\d/.test(fits.count), fits);
  await page.fill("#rd-motor-search", "GEN-H");             // the laptop's library holds ~2,000 motors: search, as a user does
  await waitFor(() => !!document.querySelector('#rd-motor-list [data-key="generic:generic-h"]'), null, 10000);
  await page.click('#rd-motor-list [data-key="generic:generic-h"]');
  await waitFor(() => window.__designer.S.live && window.__designer.S.live.apogee && /\d/.test(document.getElementById("rd-strip-apogee").textContent), null, 15000);
  await idle();
  const st1 = await strip();
  cov("CERT-07", "a library motor in the mount: lift-off margin and apogee shown", /\d/.test(st1.apogee.text) && /cal/.test(st1.margin.text) && /H \d+/.test(st1.motor.text), st1);
  await api("POST", "/v1/project/settings", { mode: "full" });
  await ev(() => window.__rs.project.refresh());
  await idle();

  // ---------------------------------------------------------------- UX-RD3 / DES-08 / DES-09 view, markers, bar
  const V = await ev(() => { const v = window.__designer.view.V; return { scale: v.scale, items: v.paths.length, len: v.scene.length_m, back: v.back }; });
  const lv = await ev(() => window.__designer.S.live);
  cov("DES-08", "side view to scale: the scene length is the rocket length", Math.abs(V.len - lv.length_m) < 1e-9 && V.items >= 5, { V, len: lv.length_m });
  const blank = await ev(() => { const c = document.getElementById("rd-canvas"); const g = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; const s = new Set(); for (let i = 0; i < g.length; i += 4 * 97) s.add(g[i] * 65536 + g[i + 1] * 256 + g[i + 2]); return s.size; });
  cov("UX-RD3", "the view draws the rocket, rulers and markers (many colours on the canvas)", blank > 6, blank);
  cov("DES-09", "CG and CP markers from the live numbers", Number.isFinite(lv.cg_x_m) && Number.isFinite(lv.cp_x_m) && lv.cp_x_m > lv.cg_x_m, { cg: lv.cg_x_m, cp: lv.cp_x_m });
  const bar = await ev(() => ({ status: document.getElementById("rd-stab-value").dataset.status, text: document.getElementById("rd-stab-value").textContent }));
  cov("DES-09", "stability bar in calibers and % of length, coloured against the guideline", ["green", "amber", "red"].includes(bar.status) && /cal/.test(bar.text) && /% of length/.test(bar.text), bar);
  const flatNow = flat((await designOf()).design);
  const finsId = flatNow.find((c) => c.type === "trapezoid_fins").id;
  const tubeId = flatNow.find((c) => c.type === "body_tube").id;
  const at = await ev((id) => { const it = window.__designer.view.V.sideById.get(id); const s = it.shapes[0].poly; const xm = (Math.min(...s.map((p) => p[0])) + Math.max(...s.map((p) => p[0]))) / 2; const [x, y] = window.__designer.view.toScreen(xm, 0.004); const r = document.getElementById("rd-canvas").getBoundingClientRect(); return [r.left + x, r.top + y]; }, tubeId);
  await page.mouse.move(at[0], at[1]);
  await sleep(250);
  if (process.env.T13_DEBUG) log("DEBUG", JSON.stringify(await ev(([x, y, id]) => { const el = document.elementFromPoint(x, y); const r = document.getElementById("rd-canvas").getBoundingClientRect(); const h = window.__designer.view.hit(x - r.left, y - r.top); return { el: el && (el.id || el.className), hit: h && h.id, id, has: window.__designer.view.V.sideById.has(id), hash: location.hash, hidden: document.querySelector('[data-page-id=designer]').hidden }; }, [at[0], at[1], tubeId])));
  const hov = await ev(() => { const e = document.querySelector(".rd-hover"); return e && !e.hidden ? e.textContent : ""; });
  cov("UX-RD3", "hover shows the part's name and mass", /Body tube/.test(hov) && /(g|kg|lb|oz)\b/.test(hov), hov);
  await page.mouse.click(at[0], at[1]);
  await idle();
  cov("UX-RD3", "click a part in the view selects it (tree and editor follow)", (await ev(() => window.__designer.S.sel.join())) === tubeId
    && (await ev(() => document.querySelector(`#rd-ti-${CSS.escape(window.__designer.S.sel[0])}`).getAttribute("aria-selected"))) === "true");
  const s0 = await ev(() => window.__designer.view.V.scale);
  await page.mouse.wheel(0, -300);
  await sleep(200);
  cov("UX-RD3", "wheel zooms at the pointer", (await ev(() => window.__designer.view.V.scale)) > s0 * 1.2);
  await page.click("#rd-fit");
  await page.fill("#rd-dial", "90").catch(() => {});
  await ev(() => { const d = document.getElementById("rd-dial"); d.value = "45"; d.dispatchEvent(new Event("input")); });
  cov("UX-RD3", "the dial rotates the view about the axis", Math.abs((await ev(() => window.__designer.view.V.phi)) - Math.PI / 4) < 1e-9);
  await ev(() => { const d = document.getElementById("rd-dial"); d.value = "0"; d.dispatchEvent(new Event("input")); });
  await page.click("#rd-viewseg [data-value=back]");
  await settle();
  cov("DES-08", "back view", await ev(() => window.__designer.view.V.back && window.__designer.view.V.paths.length > 0));
  await shot("back_view", "dark");
  await page.click("#rd-viewseg [data-value=side]");
  await settle();
  const rulers = await ev(() => window.__designer.S.unit.symbol);
  cov("UX-RD3", "rulers in the current length unit", /mm|in|cm|m/.test(rulers), rulers);

  // ---------------------------------------------------------------- UX-RD1 tree
  await page.click(`#rd-ti-${finsId} > .rd-row`);
  await page.click(`#rd-ti-${tubeId} > .rd-row`, { modifiers: ["Control"] });
  const multi = await ev(() => window.__designer.S.sel.slice());
  cov("UX-RD1", "multi-select with Ctrl+click", multi.length === 2 && multi.includes(finsId) && multi.includes(tubeId), multi);
  const shared = await ev(() => [...document.querySelectorAll("#rd-editor .field-label")].map((e) => e.textContent));
  cov("UX-RD1", "a multi-selection edits the fields its parts share", shared.length > 0 && !shared.some((t) => /Number of fins|Root chord/.test(t)), shared.slice(0, 8));
  await page.click(`#rd-ti-${finsId} > .rd-row`, { button: "right" });
  await waitFor(() => document.querySelectorAll(".menu-item").length > 5, null, 4000);
  const menuItems = await ev(() => [...document.querySelectorAll(".menu-item")].map((b) => b.textContent));
  cov("UX-RD1", "right-click menu: add child, duplicate, delete, copy/paste, save as preset", ["Add child", "Duplicate", "Delete", "Copy", "Paste", "Save as preset"].every((w) => menuItems.some((t) => t.startsWith(w))), menuItems);
  await page.keyboard.press("Escape");
  const chute = flatNow.find((c) => c.type === "parachute").id;
  const mount = flatNow.find((c) => c.type === "inner_tube").id;
  await page.dragAndDrop(`#rd-ti-${chute} > .rd-row`, `#rd-ti-${mount} > .rd-row`);
  await idle();
  const afterDrag = flat((await designOf()).design);
  cov("UX-RD1", "drag a part onto another to move it between parents", (afterDrag.find((c) => c.id === chute) || {}).parent === mount, (afterDrag.find((c) => c.id === chute) || {}).parent);
  await ev(() => window.__rs.project.undo ? window.__rs.project.undo() : null);
  await idle();
  await page.click(`#rd-ti-${finsId} .rd-rowbtn[aria-label^="Hide"]`);
  await idle();
  cov("UX-RD1", "eye icon hides the part in the views", await ev((id) => window.__designer.view.V.sideById.get(id).hidden === true, finsId));
  await page.click(`#rd-ti-${finsId} .rd-rowbtn[aria-label^="Show"]`);
  await page.click(`#rd-ti-${tubeId} .rd-rowbtn[aria-label^="Lock"]`);
  await idle();
  const refused = await api("POST", "/v1/design/edit", { command: { op: "set", ids: [tubeId], path: "length_m", value: 0.5 } });
  cov("UX-RD1", "lock icon: a locked part refuses edits and says how to fix it", refused.status === 422 && refused.body.code === "LOCKED" && /unlock/.test(refused.body.fix), refused.body);
  await page.click(`#rd-ti-${tubeId} .rd-rowbtn[aria-label^="Unlock"]`);
  await idle();
  await page.click(`#rd-ti-${chute} > .rd-row`);
  await page.keyboard.press("Alt+ArrowUp");
  await idle();
  const re = flat((await designOf()).design).filter((c) => c.parent === tubeId).map((c) => c.id);
  cov("UX-RD1", "the tree follows the WAI-ARIA tree pattern (roles, levels, keyboard reorder)", await ev(() => {
    const t = document.querySelector("[role=tree]"); const it = t.querySelectorAll("[role=treeitem][aria-level]"); return t.getAttribute("aria-multiselectable") === "true" && it.length > 4 && !!t.querySelector("[role=group]");
  }) && re.indexOf(chute) < re.length - 1, re);

  // ---------------------------------------------------------------- UX-RD2 palette
  await page.click(`#rd-ti-${(await designOf()).design.rocket.id} > .rd-row`);
  await idle();
  await waitFor(() => { const b = document.getElementById("rd-add-parachute"); return b && b.getAttribute("aria-disabled") === "true"; }, null, 4000);
  const dis = await ev(() => { const b = document.getElementById("rd-add-parachute"); return { dis: b.getAttribute("aria-disabled"), label: b.getAttribute("aria-label") }; });
  cov("UX-RD2", "a disabled button explains why (parachute with the rocket selected)", dis.dis === "true" && /select/.test(dis.label), dis);
  await page.click(`#rd-ti-${tubeId} > .rd-row`);
  await idle();
  const n0 = flat((await designOf()).design).length;
  await page.click("#rd-add-bulkhead");
  await idle();
  cov("UX-RD2", "an enabled button adds the part to the selection", flat((await designOf()).design).length === n0 + 1);
  const groups = await ev(() => [...document.querySelectorAll(".rd-pgroup-label")].map((e) => e.textContent));
  cov("UX-RD2", "the palette groups Body, Internal, Fins, Recovery, Other", groups.join() === "Body,Internal,Fins,Recovery,Other", groups);
  await page.keyboard.press("Control+z");
  await idle();

  // ---------------------------------------------------------------- UX-RD6 editor
  await page.click(`#rd-ti-${tubeId} > .rd-row`);
  await idle();
  const tabs = await ev(() => [...document.querySelectorAll(".rd-ed-tab")].map((t) => t.textContent));
  cov("UX-RD6", "editor tabs: Shape, Material & finish, Mass & CG, Appearance, Comment", tabs.join() === "Shape,Material & finish,Mass & CG,Appearance,Comment", tabs);
  const nums = await ev(() => [...document.querySelectorAll(".rd-ed-num .v")].map((e) => e.textContent));
  cov("UX-RD6", "live numbers at the top: mass, length, CG", nums.length === 3 && nums.every((t) => /\d/.test(t)), nums);
  await page.fill("#rd-f-length_m", "800 mm");
  await page.press("#rd-f-length_m", "Enter");
  await idle();
  const len = flat((await designOf()).design).find((c) => c.id === tubeId).length_m;
  cov("UX-RD6", "typing a length with its unit sets the exact SI value", len === 0.8, len);
  await page.click("#rd-ed-t1");
  await page.click("#rd-mat-pick");
  await waitFor(() => document.querySelectorAll(".popover .menu-item, [role=dialog] .menu-item").length > 0, null, 5000);
  await page.fill("input[aria-label='Search materials']", "Birch");
  await sleep(500);
  await page.click("[role=listbox] .menu-item >> nth=0");
  await idle();
  const mat = flat((await designOf()).design).find((c) => c.id === tubeId).material;
  cov("UX-RD6", "Material tab: a material from the list, with its source", /Birch/.test(mat.name) && mat.source.length > 10, mat);
  await page.click("#rd-ed-t2");
  await page.click("#rd-ov-mass_kg");
  await idle();
  cov("UX-RD6", "Mass & CG tab: the override toggle sets a mass override", flat((await designOf()).design).find((c) => c.id === tubeId).overrides.mass_kg > 0);
  await page.click("#rd-ed-t3");
  await ev(() => { const c = document.getElementById("rd-colour"); c.value = "#3366cc"; c.dispatchEvent(new Event("change")); });
  await idle();
  cov("UX-RD6", "Appearance tab: colour", flat((await designOf()).design).find((c) => c.id === tubeId).appearance.color === "#3366cc");
  await page.click("#rd-ed-t4");
  await page.fill("#rd-comment", "T13 e2e comment");
  await page.press("#rd-comment", "Tab");
  await idle();
  cov("UX-RD6", "Comment tab", flat((await designOf()).design).find((c) => c.id === tubeId).comment === "T13 e2e comment");
  await page.click("#rd-ed-t0");

  // ---------------------------------------------------------------- Q1 QA-04: mass edits (override, typed)
  await page.click("#rd-ed-t2");
  await ev(() => { window.__designer.S.perf.samples = []; });
  const mass0s = await strip();
  const mass0 = mass0s.margin.raw;
  for (let k = 0; k < 12; k++) {
    await page.fill("#rd-ov-mass_kg-v", `${300 + 15 * k} g`);
    await page.press("#rd-ov-mass_kg-v", "Enter");
    await idle();
  }
  const ms = await ev(() => window.__designer.S.perf.samples.filter((s) => s.measure === "mass").map((s) => s.ms));
  const shownM = await strip();
  const refM = (await api("POST", "/v1/design/live", { seq: 900000, nocache: true })).body;
  const rel = (a, b) => (b === 0 ? Math.abs(a) : Math.abs(a - b) / Math.abs(b));
  const massRun = { latencies_ms: ms, margin_changed: shownM.margin.raw !== mass0, apogee_changed: shownM.apogee.raw !== mass0s.apogee.raw,
    margin_rel_err: rel(+shownM.margin.raw, refM.margin_cal), apogee_rel_err: rel(+shownM.apogee.raw, refM.apogee.apogee_m) };
  await page.click("#rd-ov-mass_kg");                 // override off again
  await idle();
  await page.click("#rd-ed-t0");

  // ---------------------------------------------------------------- Q1 QA-04: fin drag in the view (the handle at the fin tip)
  await page.click(`#rd-ti-${finsId} > .rd-row`);
  await idle();
  await page.click("#rd-fit");
  await settle();
  const hd = await ev(() => { const h = window.__designer.view.handle(); const r = document.getElementById("rd-canvas").getBoundingClientRect(); return h ? [r.left + h.screen[0], r.top + h.screen[1]] : null; });
  const before = await strip();
  await ev(() => { window.__designer.S.perf.samples = []; });
  let dragUndo0 = (await api("GET", "/v1/project/status")).body.undo;
  if (hd) {
    await page.mouse.move(hd[0], hd[1]);
    await page.mouse.down();
    for (let k = 1; k <= 40; k++) { await page.mouse.move(hd[0] + k * 0.6, hd[1] - k * 1.2); await sleep(16); }
    await page.mouse.up();
  }
  await idle();
  await sleep(300);
  const dl = await ev(() => window.__designer.S.perf.samples.filter((s) => s.measure === "drag").map((s) => s.ms));
  const after = await strip();
  const refD = (await api("POST", "/v1/design/live", { seq: 900001, nocache: true })).body;
  const dragUndo = (await api("GET", "/v1/project/status")).body.undo - dragUndo0;
  const finRun = { latencies_ms: dl, margin_changed: after.margin.raw !== before.margin.raw, apogee_changed: after.apogee.raw !== before.apogee.raw,
    margin_rel_err: rel(+after.margin.raw, refD.margin_cal), apogee_rel_err: rel(+after.apogee.raw, refD.apogee.apogee_m), undo_steps: dragUndo };
  R.perf.live = { fin_drag: finRun, mass_edit: massRun, engine_ms_worst: refD.engine_ms_worst };
  log(`QA-04 fin drag: ${dl.length} steps, worst ${dl.length ? Math.max(...dl).toFixed(1) : "-"} ms; mass edit ${ms.length} edits, worst ${ms.length ? Math.max(...ms).toFixed(1) : "-"} ms; drag = ${dragUndo} undo step(s)`);
  cov("DES-09", "dragging a fin changes margin and apogee on screen; the drag is one undo step", finRun.margin_changed && finRun.apogee_changed && dragUndo === 1, { dragUndo });
  await shot("fin_selected", "dark");
  await setTheme("light");
  await shot("fin_selected", "light");
  await setTheme("dark");

  // ---------------------------------------------------------------- UX-RD7 strip
  const st = await strip();
  const keys = ["length", "diameter", "mass", "mass0", "cg", "cp", "margin", "apogee", "motor", "warnings"];
  cov("UX-RD7", "the strip shows length, diameter, mass with and without motor, CG, CP, margin, apogee, motor, warnings", keys.every((k) => st[k] && st[k].text.trim() && st[k].text !== "—"), st);

  // ---------------------------------------------------------------- UX-RD8 freeform fin editor
  await page.click(`#rd-ti-${finsId} > .rd-row`);
  await idle();
  await page.click("#rd-to-freeform");
  await idle();
  const ff = flat((await designOf()).design).find((c) => c.type === "freeform_fins");
  cov("UX-RD8", "convert to freeform fins (one undo step)", !!ff && ff.points.length === 4);
  await page.click(`#rd-ti-${ff.id} > .rd-row`);
  await idle();
  await waitFor(() => !!document.getElementById("rd-fin"), null, 5000);
  const fc = await ev(() => { const r = document.querySelector("#rd-fin-canvas canvas").getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; });
  const pt1 = await ev(() => { const p = window.__designer.S.compById.get(window.__designer.S.sel[0]).points[1]; return p; });
  // drag the second point: find it on the canvas by scanning the drawn points is fragile; use the table first
  await page.fill("#rd-fin-table tbody tr:nth-child(2) td:nth-child(3) input", String(+(pt1[1] * 1000 + 10).toFixed(3)));
  await page.press("#rd-fin-table tbody tr:nth-child(2) td:nth-child(3) input", "Enter");
  await idle();
  const pts2 = flat((await designOf()).design).find((c) => c.id === ff.id).points;
  cov("UX-RD8", "point table: typing a value moves the point", Math.abs(pts2[1][1] - (pt1[1] + 0.01)) < 1e-9, pts2[1]);
  const ptsBefore = JSON.stringify(pts2);
  const p2 = await ev(() => document.getElementById("rd-fin").screenOf(2));
  await page.mouse.move(p2[0], p2[1]);
  await page.mouse.down();
  await page.mouse.move(p2[0] + 12, p2[1] - 10, { steps: 4 });
  await page.mouse.up();
  await idle();
  const ptsDrag = flat((await designOf()).design).find((c) => c.id === ff.id).points;
  const snapped = ptsDrag[2].every((v) => Math.abs(v / 0.005 - Math.round(v / 0.005)) < 1e-6);
  cov("UX-RD8", "draggable points on a grid (snap on)", JSON.stringify(ptsDrag) !== ptsBefore && snapped, ptsDrag[2]);
  log("RD8: point drag done; CSV import next");
  // files go to the page's own file inputs (the same change handler, sidecar parse and commit as after the OS dialog):
  // in headless Chrome, Playwright's file-chooser interception left later browser calls hanging (ADR-013 decision 18)
  const feed = (sel, name, type, b64) => ev(([sel, name, type, b64]) => {
    const inp = document.querySelector(sel);
    const bin = atob(b64); const u = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    const dt = new DataTransfer(); dt.items.add(new File([u], name, { type }));
    inp.files = dt.files; inp.dispatchEvent(new Event("change")); return true;
  }, [sel, name, type, b64]);
  const csv = path.join(os.tmpdir(), "t13_fin.csv");
  fs.writeFileSync(csv, "x_mm,y_mm\n0,0\n30,60\n80,60\n110,0\n");
  await feed("#rd-fin input[accept='.csv,.txt,.svg']", "t13_fin.csv", "text/csv", fs.readFileSync(csv).toString("base64"));
  await sleep(800);
  await idle();
  log("RD8: CSV imported");
  const pts3 = flat((await designOf()).design).find((c) => c.id === ff.id).points;
  log("RD8: CSV read back");
  cov("UX-RD8", "import CSV", JSON.stringify(pts3) === JSON.stringify([[0, 0], [0.03, 0.06], [0.08, 0.06], [0.11, 0]]), pts3);
  const svg = path.join(os.tmpdir(), "t13_fin.svg");
  fs.writeFileSync(svg, '<svg xmlns="http://www.w3.org/2000/svg"><polygon points="0,50 20,0 70,0 90,50"/></svg>');
  log("RD8: SVG feed");
  await feed("#rd-fin input[accept='.csv,.txt,.svg']", "t13_fin.svg", "image/svg+xml", fs.readFileSync(svg).toString("base64"));
  log("RD8: SVG fed");
  await sleep(800);
  await idle();
  log("RD8: SVG idle");
  const pts4 = flat((await designOf()).design).find((c) => c.id === ff.id).points;
  cov("UX-RD8", "import SVG", pts4.length === 4 && Math.abs(pts4[3][0] - 0.09) < 1e-12 && Math.abs(pts4[1][1] - 0.05) < 1e-12, pts4);
  log("RD8: scale");
  await page.fill("#rd-fin-scale", "120 mm");
  await page.press("#rd-fin-scale", "Enter");
  await idle();
  const pts5 = flat((await designOf()).design).find((c) => c.id === ff.id).points;
  cov("UX-RD8", "scale to fit a root chord", Math.abs(Math.max(...pts5.map((p) => p[0])) - 0.12) < 1e-9, pts5);
  const png = path.join(os.tmpdir(), "t13_fin.png");
  fs.writeFileSync(png, Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64"));
  log("RD8: image");
  await feed("#rd-fin input[accept='image/png,image/jpeg']", "t13_fin.png", "image/png", fs.readFileSync(png).toString("base64"));
  await sleep(500);
  const imgToast = await waitFor(() => { const t = [...document.querySelectorAll(".toast")].map((e) => e.textContent); return t.length ? t : null; }, null, 4000);
  cov("UX-RD8", "an image to trace over (placed under the outline in the window, never sent)",
    !!imgToast && imgToast.some((t) => /Image placed under the outline/.test(t)) && !imgToast.some((t) => /could not be read/.test(t)), imgToast);
  log("RD8: shot");
  await shot("freeform_fin_editor", "dark");
  log("RD8: done");

  // ---------------------------------------------------------------- DES-10 quick mode
  await page.click("#rd-level [data-value=quick]");
  await idle();
  const q = await ev(() => ({ margin: document.getElementById("rd-strip-margin").textContent, live: window.__designer.S.live }));
  cov("DES-10", "quick mode: stability n/a, apogee from mass + diameter + Cd", /n\/a/.test(q.margin) && q.live.mode === "quick" && q.live.apogee && q.live.apogee.apogee_m > 0, { m: q.margin, mode: q.live.mode });
  await page.fill("#rd-q-mass", "1.5 kg");
  await page.press("#rd-q-mass", "Enter");
  await idle();
  const q2 = await ev(() => window.__designer.S.live.apogee.apogee_m);
  cov("DES-10", "quick mass changes the apogee", q2 < q.live.apogee.apogee_m, { before: q.live.apogee.apogee_m, after: q2 });
  await shot("quick_mode", "dark");
  await page.click("#rd-level [data-value=full]");
  await idle();

  // ---------------------------------------------------------------- R1 undo/redo 100 steps through the page, byte for byte
  await api("POST", "/v1/project/new", { name: "T13 undo" });
  await ev(() => window.__rs.project.refresh());
  await idle();
  await api("POST", "/v1/design/new", { kind: "starter" });
  const s0m = (await designOf()).mounts[0];
  await api("POST", "/v1/design/motor", { mount_id: s0m.id, key: "generic:generic-h" });
  await ev(() => window.__rs.project.refresh());
  await ev(() => window.__designer.load());
  await idle();
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t13-undo-"));
  const save = async (n) => { const p = path.join(tmp, `${n}.rocketstudio`); const r = await api("POST", "/v1/project/save", { path: p }); return r.status === 200 ? fs.readFileSync(p) : null; };
  const A = await save("A");
  // open the saved file: the undo history starts empty (PLAN 8.12 keeps 100 steps; the two set-up edits must not use them)
  await api("POST", "/v1/project/open", { path: path.join(tmp, "A.rocketstudio") });
  await ev(() => window.__rs.project.refresh());
  await ev(() => window.__designer.load());
  await idle();
  await ev(() => { window.__undo0 = window.__rs.project.project.status.undo; });
  const kinds = [];
  // 100 undo steps: a generated edit the sidecar refuses (a locked part) makes no step, so edits go on until 100 exist
  for (let i = 0; i < 140 && (await ev(() => window.__rs.project.project.status.undo - window.__undo0)) < 100; i++) {
    const k = await ev(async (i) => {
      const Dz = window.__designer;
      const all = []; const w = (c, p) => { all.push({ c, p }); for (const x of c.children || []) w(x, c.id); }; w(Dz.S.design.rocket, null);
      const by = (t) => all.filter((e) => e.c.type === t).map((e) => e.c.id);
      const tube = by("body_tube")[0];
      const kinds = ["add", "set", "drag", "move", "reorder", "duplicate", "paste", "hide", "lock", "quick", "delete"];
      const kind = kinds[i % kinds.length];
      const masses = by("mass_component");
      if (kind === "add") await Dz.command({ op: "add", type: "mass_component", parent: tube, fields: { mass_kg: 0.005 + i * 0.001 } });
      else if (kind === "set") await Dz.command({ op: "set", ids: [tube], path: "length_m", value: 0.9 + i * 0.001 });
      else if (kind === "drag") {
        const fin = by("trapezoid_fins")[0];
        for (let j = 0; j < 20; j++) Dz.command({ op: "set", ids: [fin], path: "span_m", value: 0.08 + j * 0.0005 + i * 1e-5 }, { coalesce: `undo-drag-${i}`, light: true });
      }
      else if (kind === "move") await (masses.length ? Dz.command({ op: "move", ids: [masses[masses.length - 1]], parent: i % 2 ? by("inner_tube")[0] : tube }) : Dz.command({ op: "set", ids: [tube], path: "name", value: `Tube ${i}` }));
      else if (kind === "reorder") await Dz.command({ op: "reorder", id: by("parachute")[0], delta: i % 2 ? -1 : 1 });
      else if (kind === "duplicate") await (masses.length ? Dz.command({ op: "duplicate", ids: [masses[0]] }) : Dz.command({ op: "add", type: "bulkhead", parent: tube }));
      else if (kind === "paste") { const r = await fetch("/v1/design/copy", { method: "POST", body: JSON.stringify({ ids: [by("parachute")[0]] }) }).then((x) => x.json()); await Dz.command({ op: "paste", items: r.items, parent: tube }); }
      else if (kind === "hide") await Dz.command({ op: "hide", ids: [by("nose_cone")[0]], value: i % 2 === 0 });
      else if (kind === "lock") await Dz.command({ op: "lock", ids: [by("nose_cone")[0]], value: i % 2 === 0 });
      else if (kind === "quick") await Dz.command({ op: "quick", fields: { enabled: i % 2 === 0, mass_kg: 0.5 + i * 0.01 } });
      else await (masses.length ? Dz.command({ op: "delete", ids: [masses[masses.length - 1]] }) : Dz.command({ op: "set", ids: [tube], path: "name", value: `Tube ${i}` }));
      return kind;
    }, i);
    kinds.push(k);
    await idle();
    await ev(() => window.__rs.project.refresh());
  }
  const steps = (await api("GET", "/v1/project/status")).body.undo - (await ev(() => window.__undo0));
  const B = await save("B");
  await ev(() => { document.activeElement && document.activeElement.blur(); document.body.focus(); });
  for (let i = 0; i < 100; i++) {
    const before = await ev(() => window.__rs.project.project.status.undo);
    await page.keyboard.press("Control+z");
    await waitFor((n) => window.__rs.project.project.status.undo === n - 1, before, 5000, 20);
  }
  await idle();
  const C = await save("C");
  for (let i = 0; i < 100; i++) { await page.keyboard.press("Control+y"); await sleep(10); }
  await waitFor(() => window.__rs.project.project.status.redo === 0, null, 15000);
  await idle();
  const Dd = await save("D");
  R.undo = { steps, kinds: [...new Set(kinds)], b_differs: !!(A && B && !A.equals(B)),
    a_equals_c: !!(A && C && A.equals(C)), b_equals_d: !!(B && Dd && B.equals(Dd)), bytes: { A: A && A.length, B: B && B.length } };
  log(`undo/redo: ${steps} steps; A==C ${R.undo.a_equals_c}, B==D ${R.undo.b_equals_d}`);
  try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) { /* ignore */ }

  // ---------------------------------------------------------------- P1 2-D view with 200 components (fps)
  await api("POST", "/v1/project/inputs", { module: "design", inputs: BIG });
  await ev(() => window.__rs.project.refresh());
  await ev(() => window.__designer.load());
  await waitFor(() => window.__designer.view.V.scene && window.__designer.view.V.scene.components >= 200, null, 20000);
  await page.click("#rd-fit");
  await settle(800);
  await shot("big_rocket_200", "dark");
  const runs = [];
  let bmeta = null;
  for (let k = 0; k < 3; k++) {
    const b = await ev(() => window.__designer.bench(3.2, true));
    runs.push({ seconds: b.seconds, fps: b.fps, frames: b.frames });
    bmeta = b;
    await sleep(300);
  }
  const gpu = await ev(() => { const c = document.createElement("canvas"); const gl = c.getContext("webgl"); const ext = gl && gl.getExtension("WEBGL_debug_renderer_info"); return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : (gl ? gl.getParameter(gl.RENDERER) : "no WebGL"); });
  R.perf.view = { runs, gpu_renderer: gpu, components: bmeta.components, items: bmeta.items, frames_differ: runs.length && bmeta.frames_differ, readback_each_frame: bmeta.readback_each_frame, raf_fps: bmeta.raf_fps };
  log(`2-D view: ${runs.map((r) => r.fps.toFixed(0)).join(", ")} fps (${bmeta.components} components) on ${gpu}`);

  // ---------------------------------------------------------------- screenshots at the UI_SPEC sizes (example rocket)
  await api("POST", "/v1/project/new", { name: "Example: L1 sport rocket" });
  await api("POST", "/v1/design/new", { kind: "starter" });
  const em = (await designOf()).mounts[0];
  await api("POST", "/v1/design/motor", { mount_id: em.id, key: "generic:generic-h" });
  await ev(() => window.__rs.project.refresh());
  await ev(() => window.__designer.load());
  await idle();
  const fins2 = flat((await designOf()).design).find((c) => c.type === "trapezoid_fins").id;
  await page.click(`#rd-ti-${fins2} > .rd-row`);
  await idle();
  for (const [w, h] of [[1280, 720], [1920, 1080]]) {
    await size(w, h);
    await ev(() => window.__designer.view.fit());
    await shot("example", "dark", w, h);
    await setTheme("light");
    await shot("example", "light", w, h);
    await setTheme("dark");
  }
  await size(W, H);

  // ---------------------------------------------------------------- finish
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await ev(() => window.__rs.project.refresh());
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext.length, external_urls: ext.slice(0, 5) };
  return R;
}

const closeSoon = (h) => Promise.race([h.close(), sleep(15000)]);

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    fs.writeFileSync(path.join(OUT, "ui", "e2e.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.coverage).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T13: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await closeSoon(handle);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T13: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await closeSoon(handle); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
