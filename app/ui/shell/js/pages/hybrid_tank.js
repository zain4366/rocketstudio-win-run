// Hybrid Motor, Tank tab (UX-HY3): the tank schematic with its liquid and vapour, the level following the time slider (play to
// animate), and the tank's temperature, pressure, mass and quality at that instant, from GET /v1/hybrid/tank (the stored burn;
// the liquid volume fraction from the stored N2O mass and the saturated densities, CoolProp). Feeds without an N2O
// tank show their supply pressure only.
import { h, icon } from "../dom.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { api } from "../api.js";
import { format } from "../format.js";
import { svgEl } from "./drawing.js";
import { figureFrame } from "./sheet.js";

export function tankTab(ctx) {
  const { sheets } = ctx;
  const sheet = sheets.Tank;
  const D = { view: null, i: 0, timer: null };
  const fig = figureFrame("Tank", null, "hybrid-tank-figure");
  const read = h("dl.inspector-dl.fact-list.tank-readout", { id: "hybrid-tank-readout", "aria-live": "polite" });
  const slider = h("input.tank-slider", { type: "range", id: "hybrid-tank-time", min: "0", max: "0", step: "1", value: "0", "aria-label": "Time in the burn" });
  const play = h("button.btn.small", { type: "button", id: "hybrid-tank-play", "aria-pressed": "false" }, icon("play"), "Play");
  const timeText = h("span.mono", { id: "hybrid-tank-time-text" }, "—");
  const bannerHost = h("div.sheet-banner");
  const svgHost = h("div.tank-svg-host");
  fig.body.append(svgHost, h("div.tank-controls", play, h("label.field-label", { for: "hybrid-tank-time" }, "Time"), slider, timeText), read);
  sheet.append(bannerHost, fig.el);

  function tankSvg(frac, quality, topped) {
    const W = 160, H = 300, x = 40, y = 20, w = 80, ht = 250;
    const lh = Math.max(0, Math.min(1, frac || 0)) * (ht - 4);
    const svg = svgEl("svg", { class: "tank-schematic", viewBox: `0 0 ${W} ${H}`, role: "img",
      "aria-label": `N2O tank: liquid ${(100 * (frac || 0)).toFixed(0)} % of the volume${quality !== null && quality !== undefined ? `, quality ${Number(quality).toFixed(3)}` : ""}` });
    svg.append(svgEl("rect", { x, y, width: w, height: ht, rx: 18, class: "sch-part" }),
      svgEl("clipPath", { id: "hybrid-tank-inside" }, svgEl("rect", { x: x + 2, y: y + 2, width: w - 4, height: ht - 4, rx: 16 })),
      svgEl("rect", { x: x + 2, y: y + ht - 2 - lh, width: w - 4, height: lh, class: "sch-liquid", id: "hybrid-tank-liquid", "clip-path": "url(#hybrid-tank-inside)" }),
      svgEl("text", { x: x + w / 2, y: y + 22, "text-anchor": "middle", class: "sch-label" }, topped ? "He + vapour" : "vapour"),
      svgEl("text", { x: x + w / 2, y: y + ht - 10, "text-anchor": "middle", class: "sch-label" }, frac > 0.02 ? "liquid" : ""),
      svgEl("line", { x1: x + w / 2, y1: y + ht, x2: x + w / 2, y2: H - 8, class: "sch-line" }),
      svgEl("text", { x: x + w / 2 + 6, y: H - 10, class: "sch-label" }, "to injector"));
    return svg;
  }

  function show(i) {
    const v = D.view;
    if (!v || !v.t_s) return;
    D.i = Math.max(0, Math.min(v.t_s.length - 1, i));
    slider.value = String(D.i);
    const lf = v.liquid_fraction ? v.liquid_fraction[D.i] : null;
    const q = v.quality ? v.quality[D.i] : null;
    svgHost.replaceChildren(v.available ? tankSvg(lf, q, v.kind === "n2o_pressurant") : h("p.small.muted", v.note || ""));
    // without an N2O tank the stored state is the supply's: regulated GOX has its bottle, a constant flow only the oxidizer left
    const n2o = String(v.kind || "").startsWith("n2o"), gox = v.kind === "gox_regulated";
    const rows = [["Time", v.t_s[D.i], "time"], [n2o ? "Tank pressure" : "Supply pressure", (v.p_tank_Pa || [])[D.i], "pressure"],
      [v.T_vapour_K ? "Liquid temperature" : n2o ? "Tank temperature" : gox ? "Bottle temperature" : "Oxidizer temperature", (v.T_tank_K || [])[D.i], "temperature"],
      ...(v.T_vapour_K ? [["Vapour temperature", v.T_vapour_K[D.i], "temperature"]] : []),
      [n2o ? "N2O in the tank" : gox ? "Oxygen in the bottle" : "Oxidizer left", (v.m_oxidizer_kg || [])[D.i], "mass"]]
      .concat(n2o ? [["Quality (vapour mass fraction)", q, "ratio"], ["Liquid volume fraction", lf, "ratio"]] : [], [["Chamber pressure", (v.pc_Pa || [])[D.i], "pressure"]]);
    read.replaceChildren(...rows.flatMap(([k, val, kind]) => {
      const dd = h("dd.mono", { dataset: { what: k } }, val === null || val === undefined ? "—" : "…");
      if (val !== null && val !== undefined) format({ value: val, kind }).then((r) => { dd.textContent = r.text; }).catch(() => {});
      return [h("dt", k), dd];
    }));
    format({ value: v.t_s[D.i], kind: "time" }).then((r) => { timeText.textContent = r.text; }).catch(() => {});
  }

  function stop() { if (D.timer) { clearInterval(D.timer); D.timer = null; } play.setAttribute("aria-pressed", "false"); play.lastChild.textContent = "Play"; }
  play.addEventListener("click", () => {
    if (D.timer) { stop(); return; }
    if (!D.view || !D.view.t_s) return;
    if (D.i >= D.view.t_s.length - 1) D.i = 0;
    play.setAttribute("aria-pressed", "true");
    play.lastChild.textContent = "Pause";
    const step = Math.max(1, Math.round(D.view.t_s.length / 150));
    D.timer = setInterval(() => { if (D.i >= D.view.t_s.length - 1) stop(); else show(D.i + step); }, 40);
  });
  slider.addEventListener("input", () => show(Number(slider.value)));

  function render() {
    const v = D.view;
    bannerHost.replaceChildren();
    if (v.stale) bannerHost.append(banner("warning", "Inputs changed since this result was computed: the tank shows the old burn."));
    if (!v.t_s) {
      svgHost.replaceChildren(emptyState({ iconName: "cylinder", text: v.note || "Simulate the motor to see its tank.", action: "Open Define", onAction: () => ctx.go("Define") }));
      read.replaceChildren(); slider.max = "0"; slider.disabled = true; play.disabled = true;
      return;
    }
    slider.disabled = false; play.disabled = false;
    slider.max = String(v.t_s.length - 1);
    if (v.note) bannerHost.append(banner("info", v.note));
    if (v.liquid_runout_s) bannerHost.append(h("p.small", { id: "hybrid-tank-runout" }, "Liquid runs out at ", h("span.mono", `${Number(v.liquid_runout_s).toFixed(3)} s`), v.kind === "n2o_pressurant" ? "; the burn ends there (the gas phase after it is not modelled)." : "; the vapour phase follows."));
    show(Math.min(D.i, v.t_s.length - 1));
  }

  return {
    dirty: true,
    async load() {
      if (!D.view) { svgHost.replaceChildren(h("p.small.muted", { id: "hybrid-tank-loading" }, "Reading the tank's burn…")); slider.disabled = true; play.disabled = true; }
      D.view = await api.get("/v1/hybrid/tank");
      render();
    },
    onShow() {},
    onHide() { stop(); },
    show,
    get view() { return D.view; },
  };
}
