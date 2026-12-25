// Drawing helpers for the Solid Motor and Nozzle pages (UX-SM1, SM2, SM6, UX-N3): SVG views of
// entity lists and outlines that the engine built. Geometry comes from the sidecar in metres;
// nothing is computed here but the fit to the frame. Colours come from CSS classes (tokens).
import { h } from "../dom.js";
import { format } from "../format.js";

const NS = "http://www.w3.org/2000/svg";
export const svgEl = (tag, attrs = {}, ...kids) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) e.setAttribute(k, String(v));
  e.append(...kids.filter(Boolean));
  return e;
};

const pts = (flat) => { const out = []; for (let i = 0; i + 1 < flat.length; i += 2) out.push([flat[i], flat[i + 1]]); return out; };

/** Fit box [x0, y0, x1, y1] (metres, y up) into a viewBox with a margin; returns the svg and a group flipped to y-up. */
function frame(box, { label, cls = "", margin = 0.06, minSpan = 1e-6 } = {}) {
  const w = Math.max(box[2] - box[0], minSpan), ht = Math.max(box[3] - box[1], minSpan);
  const m = margin * Math.max(w, ht);
  const svg = svgEl("svg", { class: `drawing ${cls}`, viewBox: `${box[0] - m} ${-(box[3] + m)} ${w + 2 * m} ${ht + 2 * m}`, role: "img",
    "aria-label": label, preserveAspectRatio: "xMidYMid meet" });
  const g = svgEl("g", { transform: "scale(1,-1)" });
  svg.append(g);
  return { svg, g, span: Math.max(w, ht) };
}

/** Entity rows ["line", x1, y1, x2, y2, layer] | ["circle", x, y, r, layer] | ["polyline", [[x, y]...], closed, layer]. */
export function entitySvg(entities, bounds, label) {
  const { svg, g } = frame(bounds, { label, cls: "drawing-entities" });
  for (const e of entities) {
    const layer = String(e[e.length - 1]).toLowerCase();
    const cls = `dw dw-${layer}`;
    if (e[0] === "line") g.append(svgEl("line", { x1: e[1], y1: e[2], x2: e[3], y2: e[4], class: cls }));
    else if (e[0] === "circle") g.append(svgEl("circle", { cx: e[1], cy: e[2], r: e[3], class: cls }));
    else if (e[0] === "polyline") g.append(svgEl(e[2] ? "polygon" : "polyline", { points: e[1].map((p) => `${p[0]},${p[1]}`).join(" "), class: cls }));
  }
  return svg;
}

/** Outline items {"c": [x, y, r]} | {"p": [x0, y0, ...]} as SVG shapes with the given class. */
export function outlineShapes(items, cls) {
  return (items || []).map((it) => (it.c
    ? svgEl("circle", { cx: it.c[0], cy: it.c[1], r: it.c[2], class: cls })
    : svgEl("polygon", { points: pts(it.p).map((p) => `${p[0]},${p[1]}`).join(" "), class: cls })));
}

/** UX-SM1: one segment's cross-section (grain disc, port outline, inert parts). `pv` from POST /v1/solid/preview. */
export function crossSectionSvg(pv, { small = false } = {}) {
  const R = pv && pv.outer_radius_m ? pv.outer_radius_m : 1;
  const { svg, g } = frame([-R, -R, R, R], { label: pv && pv.shape ? `Cross-section of a ${pv.shape.replace("_", " ")} segment` : "Cross-section",
    cls: `xsec${small ? " xsec-small" : ""}`, margin: 0.04 });
  if (!pv || !pv.outer_radius_m) return svg;
  g.append(svgEl("circle", { cx: 0, cy: 0, r: R, class: `xs-grain${pv.error ? " xs-error" : ""}` }));
  g.append(...outlineShapes(pv.outline, "xs-port"), ...outlineShapes(pv.inert, "xs-inert"));
  if (pv.inhibited && pv.inhibited.port) g.append(...outlineShapes(pv.outline, "xs-inhibited"));
  g.append(svgEl("circle", { cx: 0, cy: 0, r: R, class: "xs-case" }));
  return svg;
}

async function dimText(dims) {
  const out = [];
  for (const [k, d] of Object.entries(dims || {})) {
    if (d.text) { out.push(`${k} ${d.text}`); continue; }                        // a name, not a length (the propellant of a segment, T21a)
    if (d.value === null || d.value === undefined) continue;
    let text = String(d.value);
    if (d.quantity === "count") text = String(d.value);
    else { try { text = (await format({ value: d.value, kind: d.quantity })).text; } catch (_) { /* keep the raw value */ } }
    out.push(`${k} ${text}`);
  }
  return out;
}

/** UX-SM2: motor section to scale. Hover or focus a part for its dimensions; `onPick(part)` on click. */
export function sectionSvg(sec, { onPick, selected = null } = {}) {
  const readout = h("div.section-readout", { "aria-live": "polite" }, h("span.muted", "Point at a part for its dimensions."));
  if (!sec || !sec.parts.length) return { el: h("div.section-view", readout), readout };
  const R = sec.radius_m, L = sec.length_m;
  const { svg, g } = frame([0, -R, L, R], { label: "Motor section to scale: case, propellant segments and nozzle", cls: "section", margin: 0.05 });
  const show = async (part) => {
    const d = await dimText(part.dimensions);
    readout.replaceChildren(h("strong", `${part.label}: `), h("span.mono", d.join(" · ")), part.note ? h("span.muted", ` ${part.note}`) : "");
  };
  const hook = (el, part) => {
    el.setAttribute("tabindex", "0");
    el.setAttribute("role", "button");
    el.setAttribute("aria-label", part.label);
    el.addEventListener("mouseenter", () => show(part));
    el.addEventListener("focus", () => show(part));
    if (onPick) {
      el.addEventListener("click", () => onPick(part));
      el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(part); } });
    }
  };
  for (const part of sec.parts) {
    if (part.kind === "case") {
      for (const s of [1, -1]) {
        const y = s > 0 ? part.r_inner_m : -part.r_outer_m;
        const r = svgEl("rect", { x: part.x0_m, y, width: part.x1_m - part.x0_m, height: part.r_outer_m - part.r_inner_m, class: "sec-case" });
        hook(r, part);
        g.append(r);
      }
    } else if (part.kind === "segment") {
      const grp = svgEl("g", { class: `sec-seg${selected === part.index ? " selected" : ""}${part.propellant ? ` prop-${part.propellant_index}` : ""}`, "data-segment": part.index });
      const w = part.x1_m - part.x0_m;
      grp.append(svgEl("rect", { x: part.x0_m, y: -part.r_m, width: w, height: 2 * part.r_m, class: "sec-grain" }));
      const inner = part.inner_r_m || [];
      if (inner.length) {
        const o = part.offset_m || 0;
        grp.append(svgEl("rect", { x: part.x0_m, y: o - inner[0], width: w, height: 2 * inner[0], class: "sec-port" }));
        if (inner.length > 1) grp.append(svgEl("rect", { x: part.x0_m, y: -inner[1], width: w, height: 2 * inner[1], class: "sec-grain sec-rod" }));
      }
      const inh = part.inhibited || {};
      if (inh.forward) grp.append(svgEl("line", { x1: part.x0_m, y1: -part.r_m, x2: part.x0_m, y2: part.r_m, class: "sec-inhibited" }));
      if (inh.aft) grp.append(svgEl("line", { x1: part.x1_m, y1: -part.r_m, x2: part.x1_m, y2: part.r_m, class: "sec-inhibited" }));
      if (inh.port && inner.length) {
        for (const s of [1, -1]) grp.append(svgEl("line", { x1: part.x0_m, y1: s * inner[0], x2: part.x1_m, y2: s * inner[0], class: "sec-inhibited" }));
      }
      hook(grp, part);
      g.append(grp);
    } else if (part.kind === "nozzle") {
      const up = part.wall.map((p) => `${p[0]},${p[1]}`).join(" ");
      const down = part.wall.slice().reverse().map((p) => `${p[0]},${-p[1]}`).join(" ");
      const outer = `${part.wall[part.wall.length - 1][0]},${R} ${part.wall[0][0]},${R}`;
      const grp = svgEl("g", { class: "sec-nozzle-g" });
      grp.append(svgEl("polygon", { points: `${up} ${outer}`, class: "sec-nozzle" }),
        svgEl("polygon", { points: `${down} ${part.wall[0][0]},${-R} ${part.wall[part.wall.length - 1][0]},${-R}`, class: "sec-nozzle" }),
        svgEl("line", { x1: part.x_throat_m, y1: -part.wall[1][1], x2: part.x_throat_m, y2: part.wall[1][1], class: "sec-throat" }));
      hook(grp, part);
      g.append(grp);
    }
  }
  g.append(svgEl("line", { x1: 0, y1: 0, x2: L, y2: 0, class: "sec-axis" }));
  return { el: h("div.section-view", svg, readout), readout, svg };
}

/** Title block of a drawing (UX-SM6) as a table; rows from the engine's title_block. */
export function drawingTitleBlock(tb) {
  const rows = [["Project", tb.project], ["Drawing", tb.drawing], ["Scale", tb.scale], ["Units", tb.units], ["Date", tb.date],
    ["Revision", tb.revision], ["State", tb.state], ["Made with", tb.app]];
  return h("table.title-block.drawing-title", { "aria-label": `Title block: ${tb.drawing}` },
    h("tbody", rows.map(([k, v]) => h("tr", h("th", { scope: "row" }, k), h("td", v)))));
}

/** A theme token as a colour a canvas accepts (resolves var() and color-mix through the CSS engine). */
export function tokenColor(name) {
  const probe = document.createElement("span");
  probe.style.color = `var(${name})`;
  probe.style.display = "none";
  document.body.append(probe);
  const c = getComputedStyle(probe).color;
  probe.remove();
  return c;
}

/** UX-N1: nozzle wall to scale (both walls about the axis), throat line and stations from the
 *  engine's contour (x from the throat, metres). Hover a station for its position and angle. */
export function nozzleSvg(contour, geometry, { onStation } = {}) {
  const xs = contour.x_m, rs = contour.r_m;
  const R = Math.max(...rs);
  const { svg, g } = frame([xs[0], -R, xs[xs.length - 1], R], { label: `Nozzle contour to scale, ${geometry.type}`, cls: "nozzle-svg", margin: 0.05 });
  const up = xs.map((x, i) => `${x},${rs[i]}`).join(" ");
  const down = xs.map((x, i) => `${x},${-rs[i]}`).join(" ");
  g.append(svgEl("polyline", { points: up, class: "nz-wall" }), svgEl("polyline", { points: down, class: "nz-wall" }),
    svgEl("line", { x1: xs[0], y1: 0, x2: xs[xs.length - 1], y2: 0, class: "sec-axis" }));
  const st = geometry.stations || {};
  for (const [name, s] of Object.entries(st)) {
    const grp = svgEl("g", { class: `nz-station nz-${name}`, tabindex: "0", role: "button", "aria-label": `Station: ${name.replace("_", " ")}` });
    grp.append(svgEl("line", { x1: s.x_m, y1: -s.r_m, x2: s.x_m, y2: s.r_m, class: name === "throat" ? "sec-throat" : "nz-station-line" }));
    if (onStation) {
      grp.addEventListener("mouseenter", () => onStation(name, s));
      grp.addEventListener("focus", () => onStation(name, s));
    }
    g.append(grp);
  }
  return svg;
}
