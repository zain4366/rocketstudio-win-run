// Entry point (UX-S2, amendment A2: non-blocking start). The frame (sidebar, top bar, Home) is
// built at once from local defaults; preferences, engine states, the project and the GPU fill in
// as they arrive. Engines warm up in the sidecar; their footer dots change as each becomes ready.
// The UI gallery loads only when it is opened, so it never slows the first paint.
import { api, reportCrash } from "./api.js";
import * as prefs from "./prefs.js";
import * as project from "./project.js";
import * as jobs from "./jobs.js";
import { buildFrame, route, registerPage, pollEngines, detectGpu, bindShellKeys, shell, renderSidebar, renderTopbar } from "./shell.js";
import { install as installKeys } from "./shortcuts.js";
import { modulePage } from "./pages/module.js";
import { homePage } from "./pages/home.js";
import { diagnosticsPage } from "./pages/misc.js";
import { installContextMenus } from "./components/context_menu.js";
import * as recovery from "./recovery.js";
import * as agent from "./agent.js";
import { fieldOf, loadFields } from "./fieldhelp.js";

// QA-03: every uncaught error goes to the local crash log (never off the machine)
// ("ResizeObserver loop" only says that a size notice goes out with the next picture: not an error, and WebKit would write dozens of them)
window.addEventListener("error", (e) => { if (!/^ResizeObserver loop/.test(e.message || "")) reportCrash(e.error || e.message, "window error"); });
window.addEventListener("unhandledrejection", (e) => reportCrash(e.reason, "unhandled promise"));

registerPage("module", modulePage);
registerPage("home", homePage);
registerPage("settings", (id, p) => import("./pages/settings.js").then((m) => m.settingsPage(id, p)));         // T25
registerPage("diagnostics", diagnosticsPage);
registerPage("gallery", () => import("./pages/gallery.js").then((m) => m.galleryPage()));
// T7: the Propellants page loads when it is first opened (its code never slows the first paint)
registerPage("propellants", (id, p) => import("./pages/propellants.js").then((m) => m.propellantsPage(id, p)));
registerPage("solid", (id, p) => import("./pages/solid.js").then((m) => m.solidPage(id, p)));
registerPage("hybrid", (id, p) => import("./pages/hybrid.js").then((m) => m.hybridPage(id, p)));             // T20
registerPage("liquid", (id, p) => import("./pages/liquid.js").then((m) => m.liquidPage(id, p)));             // T27
registerPage("test_data", (id, p) => import("./pages/testdata.js").then((m) => m.testDataPage(id, p)));       // T20
registerPage("nozzle", (id, p) => import("./pages/nozzle.js").then((m) => m.nozzlePage(id, p)));
registerPage("motor_library", (id, p) => import("./pages/motor_library.js").then((m) => m.motorLibraryPage(id, p)));
registerPage("aero", (id, p) => import("./pages/aero.js").then((m) => m.aeroPage(id, p)));
registerPage("designer", (id, p) => import("./pages/designer.js").then((m) => m.designerPage(id, p)));
registerPage("structures", (id, p) => import("./pages/structures.js").then((m) => m.structuresPage(id, p)));
registerPage("flight", (id, p) => import("./pages/flight.js").then((m) => m.flightPage(id, p)));            // T15
registerPage("mc", (id, p) => import("./pages/mc.js").then((m) => m.mcPage(id, p)));                        // T16
registerPage("optimize", (id, p) => import("./pages/optimize.js").then((m) => m.optimizePage(id, p)));            // T30
registerPage("bench", (id, p) => import("./pages/bench.js").then((m) => m.benchPage(id, p)));                     // T30a
// T17: Reports, Fly Day (Simple flight wizard, Certification, Flight Card), Explorer (Design diff), Help
registerPage("flowfield", (id, p) => import("./pages/flowfield.js").then((m) => m.flowfieldPage(id, p)));       // T28
registerPage("reports", (id, p) => import("./pages/reports.js").then((m) => m.reportsPage(id, p)));
registerPage("simple", (id, p) => import("./pages/simple.js").then((m) => m.simplePage(id, p)));
registerPage("certification", (id, p) => import("./pages/flyday.js").then((m) => m.certPage(id, p)));
registerPage("flight_card", (id, p) => import("./pages/flyday.js").then((m) => m.cardPage(id, p)));
registerPage("gonogo", (id, p) => import("./pages/gonogo.js").then((m) => m.goNoGoPage(id, p)));              // T23a
registerPage("logbook", (id, p) => import("./pages/logbook.js").then((m) => m.logbookPage(id, p)));             // T23a
registerPage("explorer", (id, p) => import("./pages/explorer.js").then((m) => m.explorerPage(id, p)));
registerPage("help", (id, p) => import("./pages/help.js").then((m) => m.helpPage(id, p)));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function start() {
  const T = (shell.timing = { main_start: performance.now() });
  const root = document.getElementById("root");
  // Saved theme/zoom before the first paint if the sidecar answers quickly; defaults otherwise.
  await Promise.race([prefs.load(), sleep(150)]);
  T.prefs = performance.now();
  prefs.apply();
  buildFrame(root);
  T.frame = performance.now();
  installKeys();
  bindShellKeys();
  installContextMenus();                 // T25 (SH-07)
  renderTopbar();                        // the buttons name their shortcuts, which exist only now
  window.addEventListener("hashchange", () => { route(); });
  await route();
  T.route = performance.now();
  root.removeAttribute("aria-busy");
  // First paint of the shell: two animation frames after it is in the DOM (UX-S2 timing, verify_T2 K1)
  requestAnimationFrame(() => requestAnimationFrame(() => {
    shell.shellVisibleMs = Date.now();
    T.visible = performance.now();
    api.post("/v1/telemetry/mark", { name: "shell_visible", epoch_ms: shell.shellVisibleMs }).catch(() => {});
  }));
  prefs.load().then(() => { renderSidebar(); renderTopbar(); }).catch(() => {});
  project.refresh().catch(() => {});
  pollEngines();
  recovery.start();                      // T25 (SH-08): the copy of an earlier run, if one is left
  agent.start();                         // T25 (API-04): the question of an AI agent
  prefs.load().then(() => { if (prefs.prefs.tour && prefs.prefs.tour.open) import("./evaluate.js").then((m) => m.resumeEvaluate()); }).catch(() => {});       // T32 (SH-11): the evaluation goes on after a restart
  setTimeout(detectGpu, 400);           // WebGPU adapter query after first paint (never blocks start-up)
  // The Solid Motor, Nozzle and Aerodynamics page code is fetched once the shell is idle, so their first
  // visit (often during a running job) only builds the page (UX-PF1 page switch < 150 ms; T12 laptop round 1:
  // the first Aerodynamics visit took 389 ms with its code fetched and compiled on the switch)
  // T13: the Rocket Designer and its wizard too (UX-PF1 first visit, verify_T13 S1)
  // T14: Structures & Recovery too (verify_T14 P1). T27: Liquid Engine, which brings its drawings and tabs; the Nozzle page brings its 3-D view.
  // T28: Flowfield Studio, which brings the solver and the viewer
  setTimeout(() => { for (const m of ["./pages/solid.js", "./pages/liquid.js", "./pages/nozzle.js", "./pages/aero.js", "./pages/designer.js", "./pages/wizard.js", "./pages/structures.js", "./pages/flight.js", "./pages/mc.js", "./pages/optimize.js", "./pages/bench.js", "./pages/flowfield.js",
    "./pages/reports.js", "./pages/report_view.js", "./pages/simple.js", "./pages/flyday.js", "./pages/gonogo.js", "./pages/logbook.js", "./pages/motor_library.js", "./pages/explorer.js", "./pages/help.js", "./pages/settings.js", "./pages/settings_more.js", "./pages/packs.js", "./katex.js", "./walkthrough.js", "./guided.js", "./evaluate.js"]) import(m).catch(() => {});
    // T18: KaTeX and its fonts too, so the first equation drawn (a methods page, Show calculation) does not load them on a click
    setTimeout(() => { import("./katex.js").then((k) => k.warm()).catch(() => {}); }, 1500); }, 2500);
  api.get("/v1/status").then((s) => {
    if (s.selftest) import("./selftest.js").then((m) => m.selftest(shell.shellVisibleMs)).catch((e) => reportCrash(e, "self-test"));
    if (s.tour) import("./tour.js").then((m) => m.tour()).catch((e) => reportCrash(e, "offline tour"));
    // T18: the keyboard-walkthrough recorder, only when the app was started to record one (the owner's script)
    if (s.walkthrough) import("./walkthrough.js").then((m) => m.start()).catch((e) => reportCrash(e, "walkthrough recorder"));
  }).catch(() => {});
}

// Test hooks for the e2e run (tools/t6/e2e_T6.cjs); same origin only, nothing secret.
window.__rs = { shell, prefs, project, jobs, route, fieldOf, loadFields };

start().catch((e) => {
  reportCrash(e, "start-up");
  const root = document.getElementById("root");
  if (root) root.textContent = `The interface failed to start: ${e.message}. See Diagnostics in the logs folder.`;
});
