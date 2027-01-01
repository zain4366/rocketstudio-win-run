// Component editor of the Rocket Designer (T13, UX-RD6): tabbed Shape · Material & finish · Mass & CG (override
// toggles) · Appearance · Comment, with the component's mass, length and CG at the top. A multi-selection edits the
// fields its parts share (a shared edit is one command on every id; values that differ show "mixed"). Every change
// is a command (rocketstudio.design.edit "set"), so it is undoable. Freeform fins get the point editor (UX-RD8).
// Values are SI; the number inputs show and parse the current units (UX-C1).
import { h, icon, uid } from "../dom.js";
import { numberInput } from "../components/inputs.js";
import { setNum } from "../format.js";
import { api } from "../api.js";
import { popover } from "../components/overlay.js";
import { glyph, TYPE_LABEL } from "./glyphs.js";
import { finEditor } from "./finedit.js";
import { clusterEditor, PATTERNS as CLUSTER } from "./cluster.js";
import { looksEditor, looksKey } from "./looks.js";

const SHAPES = [["conical", "Conical"], ["ogive", "Ogive (tangent to secant)"], ["ellipsoid", "Ellipsoid"], ["power", "Power series"],
  ["parabolic", "Parabolic series"], ["haack", "Haack series (LD to LV)"]];
const PARAM = { ogive: [0, 1], power: [0, 1], parabolic: [0, 1], haack: [0, 1 / 3] };
const POS = [["top", "Top of the parent"], ["middle", "Middle of the parent"], ["bottom", "Bottom of the parent"], ["absolute", "From the nose tip"]];
const XSEC = [["square", "Square"], ["rounded", "Rounded"], ["airfoil", "Airfoil"], ["bevelled", "Bevelled (sharp edges)"]];
const DEPLOY = [["ejection", "Motor ejection charge"], ["apogee", "Apogee"], ["altitude", "Altitude during descent"], ["launch", "Timer after lift-off"],
  ["accelerometer", "Accelerometer (integrated velocity reaches zero)"], ["lowerstageseparation", "Lower stage separation"], ["never", "Never"]];
// T23 (FLT-05, DES-01): when a stage or booster drops off and what lights a motor (rocketstudio.flight.staging), and what a pod's distance is
// measured from (rocketstudio.design.massprops)
const SEPARATE = [["upperignition", "The stage above lights"], ["burnout", "Its own motor burns out"], ["ejection", "Its own ejection charge fires"],
  ["ignition", "Its own motor lights"], ["launch", "Timer after lift-off"], ["never", "Never (it stays on)"]];
const IGNITE = [["automatic", "Automatic (lift-off, or the charge of the stage below)"], ["launch", "Timer after lift-off"],
  ["burnout", "The stage below burns out"], ["ejection", "Ejection charge of the stage below"], ["never", "Never"]];
const RADIAL = [["surface", "Between the two surfaces"], ["relative", "From the body's surface to the centre line"], ["absolute", "From the rocket's axis"],
  ["coaxial", "On the rocket's axis"]];
const SEPF = [["separation.event", "Drops off when", "select:SEPARATE"], ["separation.delay_s", "Delay after that", "time"]];
const MASSKIND = [["masscomponent", "Mass"], ["altimeter", "Altimeter"], ["flightcomputer", "Flight computer"], ["deploymentcharge", "Deployment charge"],
  ["tracker", "Tracker"], ["payload", "Payload"], ["recoveryhardware", "Recovery hardware"], ["battery", "Battery"]];
const ADDONKIND = [["camera_shroud", "Camera shroud"], ["rail_guide", "Rail guide"], ["raceway", "Raceway"], ["bracket", "Bracket (plate)"], ["fairing", "Fairing"]];
const FINISH = [["rough", "Rough"], ["unfinished", "Unfinished"], ["normal", "Regular paint"], ["smooth", "Smooth paint"], ["optimum", "Optimum"],
  ["polished", "Polished"], ["mirror", "Mirror"]];

// [path, label, kind] kind: length | mass | angle | ratio | count | check | select:<LIST> | text
const L = (p, l) => [p, l, "length"];
const POSF = [["position.method", "Position", "select:POS"], L("position.offset", "Position offset")];
const SHAPE_FIELDS = {
  rocket: [["name", "Name", "text"], ["designer", "Designer", "text"], ["revision", "Revision", "text"]],
  stage: [["name", "Name", "text"], ...SEPF],
  nose_cone: [["shape", "Shape", "select:SHAPES"], ["shape_param", "Shape parameter", "ratio"], L("length_m", "Length"), L("aft_radius_m", "Base radius"),
    ["aft_radius_auto", "Base radius follows the body tube", "check"], L("thickness_m", "Wall thickness"), ["filled", "Filled (solid)", "check"],
    L("aft_shoulder.length", "Shoulder length"), L("aft_shoulder.radius", "Shoulder radius"), L("aft_shoulder.thickness", "Shoulder thickness"),
    ["aft_shoulder.capped", "Shoulder capped", "check"]],
  body_tube: [L("length_m", "Length"), L("outer_radius_m", "Outer radius"), ["outer_radius_auto", "Radius follows its neighbours", "check"],
    L("thickness_m", "Wall thickness"), ["filled", "Filled (solid)", "check"]],
  transition: [["shape", "Shape", "select:SHAPES"], ["shape_param", "Shape parameter", "ratio"], L("length_m", "Length"), L("fore_radius_m", "Fore radius"),
    ["fore_radius_auto", "Fore radius follows the part ahead", "check"], L("aft_radius_m", "Aft radius"), ["aft_radius_auto", "Aft radius follows the part behind", "check"],
    L("thickness_m", "Wall thickness"), ["filled", "Filled (solid)", "check"]],
  inner_tube: [L("length_m", "Length"), L("outer_radius_m", "Outer radius"), L("thickness_m", "Wall thickness"), ...POSF, ["cluster", "Cluster", "select:CLUSTER"]],
  tube_coupler: [L("length_m", "Length"), L("outer_radius_m", "Outer radius"), ["outer_radius_auto", "Fits the parent tube", "check"], L("thickness_m", "Wall thickness"), ...POSF],
  centering_ring: [L("length_m", "Thickness (length)"), L("outer_radius_m", "Outer radius"), ["outer_radius_auto", "Fits the parent tube", "check"],
    L("inner_radius_m", "Inner radius"), ["inner_radius_auto", "Fits the inner tube", "check"], ...POSF],
  bulkhead: [L("length_m", "Thickness (length)"), L("outer_radius_m", "Outer radius"), ["outer_radius_auto", "Fits the parent tube", "check"], ...POSF],
  engine_block: [L("length_m", "Length"), L("outer_radius_m", "Outer radius"), ["outer_radius_auto", "Fits the parent tube", "check"], L("thickness_m", "Wall thickness"), ...POSF],
  trapezoid_fins: [["fin_count", "Number of fins", "count"], L("root_chord_m", "Root chord"), L("tip_chord_m", "Tip chord"), L("sweep_m", "Sweep length"),
    L("span_m", "Span (height)"), L("thickness_m", "Thickness"), ["cross_section", "Cross-section", "select:XSEC"], ["cant_rad", "Cant angle", "angle"],
    ["angle_offset_rad", "Rotation", "angle"], ...POSF, L("fillet_radius_m", "Fillet radius")],
  elliptical_fins: [["fin_count", "Number of fins", "count"], L("root_chord_m", "Root chord"), L("span_m", "Span (height)"), L("thickness_m", "Thickness"),
    ["cross_section", "Cross-section", "select:XSEC"], ["cant_rad", "Cant angle", "angle"], ["angle_offset_rad", "Rotation", "angle"], ...POSF, L("fillet_radius_m", "Fillet radius")],
  freeform_fins: [["fin_count", "Number of fins", "count"], L("thickness_m", "Thickness"), ["cross_section", "Cross-section", "select:XSEC"],
    ["cant_rad", "Cant angle", "angle"], ["angle_offset_rad", "Rotation", "angle"], ...POSF, L("fillet_radius_m", "Fillet radius")],
  tube_fins: [["fin_count", "Number of tubes", "count"], L("length_m", "Length"), L("outer_radius_m", "Outer radius"), L("thickness_m", "Wall thickness"),
    ["angle_offset_rad", "Rotation", "angle"], ...POSF],
  parachute: [L("diameter_m", "Canopy diameter"), ["cd", "Drag coefficient", "ratio"], ["line_count", "Shroud lines", "count"], L("line_length_m", "Line length"),
    ["deploy.event", "Deploys at", "select:DEPLOY"], L("deploy.altitude_m", "Deploy altitude"), ["deploy.delay_s", "Deploy delay", "time"],
    L("packed_length_m", "Packed length"), L("packed_radius_m", "Packed radius"), ...POSF],
  streamer: [L("strip_length_m", "Strip length"), L("strip_width_m", "Strip width"), ["deploy.event", "Deploys at", "select:DEPLOY"],
    L("deploy.altitude_m", "Deploy altitude"), ["deploy.delay_s", "Deploy delay", "time"], L("packed_length_m", "Packed length"),
    L("packed_radius_m", "Packed radius"), ...POSF],
  shock_cord: [L("cord_length_m", "Cord length"), L("packed_length_m", "Packed length"), L("packed_radius_m", "Packed radius"), ...POSF],
  mass_component: [["mass_kg", "Mass", "mass"], ["kind", "Kind", "select:MASSKIND"], L("packed_length_m", "Length"), L("packed_radius_m", "Radius"), ...POSF],
  launch_lug: [L("length_m", "Length"), L("outer_radius_m", "Outer radius"), L("thickness_m", "Wall thickness"), ["angle_offset_rad", "Angle around the body", "angle"], ...POSF],
  rail_button: [L("outer_diameter_m", "Outer diameter"), L("inner_diameter_m", "Inner diameter"), L("height_m", "Height"), L("base_height_m", "Base height"),
    L("flange_height_m", "Flange height"), ["angle_offset_rad", "Angle around the body", "angle"], ...POSF],
  // AER-13 (T22): drag and mass of a part standing on the body; no normal force
  add_on: [["addon_kind", "Kind", "select:ADDONKIND"], ["mass_kg", "Mass", "mass"], L("length_m", "Length"), L("width_m", "Width"), L("height_m", "Height above the body"),
    L("nose_length_m", "Front ramp length"), ["base_fraction", "Blunt share of the rear (shroud: 0 faired, 1 cut off)", "ratio"],
    ["plate_angle_rad", "Plate angle to the flow (bracket)", "angle"], ["frontal_area_m2", "Frontal area (0: from width and height)", "area"],
    ["instance_count", "How many along the body", "count"], L("instance_separation_m", "Spacing"), ["angle_offset_rad", "Angle around the body", "angle"], ...POSF],
  pod_set: [["instance_count", "Number of pods", "count"], ["radius_offset.method", "Distance is measured", "select:RADIAL"], L("radius_offset.value_m", "Distance"), ["angle_offset_rad", "Rotation", "angle"], ...POSF],
  booster: [["instance_count", "Number of boosters", "count"], ["radius_offset.method", "Distance is measured", "select:RADIAL"], L("radius_offset.value_m", "Distance"),
    ["angle_offset_rad", "Rotation", "angle"], ...POSF, ...SEPF],
};
const BEVEL = L("bevel_length_m", "Bevel length (0: automatic)");          // only for bevelled fins: how far the edges are ground from each side
const LISTS = { SHAPES, POS, XSEC, CLUSTER, DEPLOY, MASSKIND, SEPARATE, IGNITE, RADIAL, ADDONKIND };
const MAT_KIND = { parachute: "surface", streamer: "surface", shock_cord: "line" };
const TABS = ["Shape", "Material & finish", "Mass & CG", "Appearance", "Comment"];

function get(c, path) { return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), c); }

export function createEditor({ onCommand, onMotorPick, kpiOf, isTop = () => false, onCluster = null, onPreview, onShow }) {
  const host = h("div.rd-editor", { id: "rd-editor", "aria-label": "Component editor" });
  const E = { sel: [], comps: [], key: "", tab: 0, fields: new Map(), mounts: new Map(), lens: null, live: [] };

  function render(comps, mounts) {
    E.mounts = new Map((mounts || []).map((m) => [m.id, m]));
    // the parts, their fin points, and what decides which fields there are: a motor mount and its motor, and which stage is the top one (T23)
    const mountKey = (c) => { const m = c.motor_mount ? E.mounts.get(c.id) : null; return c.motor_mount ? `m${(m && m.motor && m.motor.designation) || ""}${JSON.stringify(Object.values(c.motor_mount.motors || {}).map((v) => v && v.ignition))}` : c.separation ? JSON.stringify(c.separation.by_config || 0) : ""; };
    const key = comps.map((c) => `${c.id}:${c.type}:${mountKey(c)}:${c.type === "stage" && isTop(c.id) ? "top" : ""}:${looksKey(c)}`).join(",")
      + `|${comps.map((c) => (c.points || []).length).join(",")}|${comps.map((c) => (c.cross_section === "bevelled" ? "b" : "")).join("")}`;
    if (key === E.key) { update(comps); return; }
    const focusId = host.contains(document.activeElement) ? document.activeElement.id : "";
    E.key = key;
    E.comps = comps;
    E.fields.clear();
    E.live = [];
    if (!comps.length) {
      host.replaceChildren(h("div.empty", h("p.empty-text", "Select a part in the tree or the view to edit it."),
        h("p.muted.small", "Tab to the tree, then use the arrow keys; Enter selects.")));
      return;
    }
    const c0 = comps[0];
    const types = new Set(comps.map((c) => c.type));
    const title = comps.length === 1 ? c0.name : `${comps.length} parts selected`;
    E.nums = { mass: h("span.v", "—"), length: h("span.v", "—"), cg: h("span.v", "—") };
    const head = h("div.rd-ed-head",
      h("div.rd-ed-title", comps.length === 1 ? glyph(c0.type) : null, h("span", { id: "rd-ed-title" }, title),
        comps.length === 1 ? h("span.muted.small", TYPE_LABEL[c0.type] || c0.type) : null,
        comps.some((c) => c.locked) ? h("span.badge.warn", icon("lock"), "Locked") : null),
      h("div.rd-ed-nums", h("div.rd-ed-num", h("span.k", "Mass"), E.nums.mass), h("div.rd-ed-num", h("span.k", "Length"), E.nums.length),
        h("div.rd-ed-num", h("span.k", "CG from nose"), E.nums.cg)),
      comps.length > 1 ? h("p.muted.small", { id: "rd-ed-many" }, types.size === 1 ? "A change goes to all of them and is undone in one step." : "The fields these parts share. A change goes to all of them and is undone in one step.") : null);
    const tabList = h("div.rd-ed-tabs", { role: "tablist", "aria-label": "Editor tabs" });
    const panels = TABS.map((t, i) => h("div.rd-ed-panel", { role: "tabpanel", id: `rd-ed-p${i}`, "aria-labelledby": `rd-ed-t${i}`, hidden: i !== E.tab }));
    const tabs = TABS.map((t, i) => h("button.rd-ed-tab", { type: "button", role: "tab", id: `rd-ed-t${i}`, "aria-controls": `rd-ed-p${i}`,
      "aria-selected": String(i === E.tab), tabindex: i === E.tab ? "0" : "-1", onclick: () => setTab(i) }, t));
    tabList.append(...tabs);
    tabList.addEventListener("keydown", (e) => {
      const i = tabs.indexOf(document.activeElement);
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); const j = (i + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length; setTab(j); tabs[j].focus(); }
    });
    function setTab(i) {
      E.tab = i;
      tabs.forEach((t, k) => { t.setAttribute("aria-selected", String(k === i)); t.tabIndex = k === i ? 0 : -1; });
      panels.forEach((p, k) => { p.hidden = k !== i; });
    }
    // Shape
    let shared = types.size === 1 ? (SHAPE_FIELDS[c0.type] || []) : sharedFields(comps);
    const at = shared.findIndex((f) => f[0] === "cross_section");
    if (at >= 0 && comps.every((c) => c.cross_section === "bevelled")) shared = [...shared.slice(0, at + 1), BEVEL, ...shared.slice(at + 1)];      // T32a
    const top = comps.some((c) => c.type === "stage" && isTop(c.id));
    if (top) shared = shared.filter((f) => !f[0].startsWith("separation."));
    const tube = onCluster && comps.length === 1 && c0.type === "inner_tube" ? clusterEditor(c0, { onCluster }) : null;       // T24, DES-07: in place of the plain list
    if (tube) { shared = shared.filter((f) => f[0] !== "cluster"); E.live.push((cs) => tube.update(cs[0])); }
    panels[0].append(...shared.map((f) => field(comps, f)));
    if (tube) panels[0].append(tube.el);
    if (comps.length === 1 && !top && c0.separation && c0.separation.by_config) {
      const note = fileSettings(c0, c0.separation.by_config, "separation.by_config", (v) => v, c0.separation, "event", "delay_s", "drop this part off");
      if (note) panels[0].append(note);
    }
    if (types.size === 1 && c0.type === "stage") {
      panels[0].append(h("p.muted.small", { id: "rd-sep-note" }, top ? "The top stage carries on to the end, so nothing separates it. Add a stage below it to fly more than one."
        : "A stage never stays on past the ignition of the stage above it. The Flight page shows when each stage burns, drops off and lands."));
    }
    if (types.size === 1 && (c0.type === "pod_set" || c0.type === "booster")) {
      panels[0].append(h("p.muted.small", { id: "rd-pod-note" }, c0.type === "booster" ? "Select the booster, then add its nose cone, tube, fins and motor mount from Add component. Every booster of the set is the same."
        : "Select the pod, then add its nose cone, tube and fins from Add component. Every pod of the set is the same and stays on."));
    }
    if (types.size === 1 && comps.length === 1 && (c0.type === "body_tube" || c0.type === "inner_tube")) panels[0].append(motorSection(c0));
    if (types.size === 1 && comps.length === 1 && c0.type === "freeform_fins") panels[0].append(finEditor(c0, onCommand));
    if (types.size === 1 && comps.length === 1 && (c0.type === "trapezoid_fins" || c0.type === "elliptical_fins")) {
      panels[0].append(h("button.btn", { type: "button", id: "rd-to-freeform", onclick: () => toFreeform(c0) }, "Convert to freeform fins"));
    }
    // Material & finish
    const withMat = comps.filter((c) => c.material !== undefined);
    if (withMat.length === comps.length) panels[1].append(materialPicker(comps));
    else panels[1].append(h("p.muted", "These parts have no material."));
    if (comps.every((c) => c.finish !== undefined)) panels[1].append(field(comps, ["finish", "Surface finish", "select:FINISH"]));
    // Mass & CG overrides
    panels[2].append(
      overrideRow(comps, "mass_kg", "Override mass", "mass", "mass_subtree"),
      overrideRow(comps, "cg_m", "Override CG (from the part's front)", "length", "cg_subtree"),
      overrideRow(comps, "cd", "Override drag coefficient", "ratio", "cd_subtree"),
      h("p.muted.small", "An override replaces the computed value; \"includes children\" applies it to the part and everything inside it."));
    // Appearance
    const looks = looksEditor(comps, { onCommand, onPreview, onShow });
    E.live.push((cs) => looks.update(cs));
    panels[3].append(looks.el);
    // Comment: the notes on a part (DES-16)
    const ta = h("textarea.text-field", { id: "rd-comment", "aria-label": "Comment", value: comps.length === 1 ? (c0.comment || "") : "" });
    ta.addEventListener("change", () => onCommand({ op: "set", ids: comps.map((c) => c.id), path: "comment", value: ta.value.slice(0, 4000) }));
    E.live.push((cs) => { if (document.activeElement !== ta && cs.length === 1) ta.value = cs[0].comment || ""; });
    panels[4].append(h("label.field-label", { for: "rd-comment" }, comps.length === 1 ? "Notes on this part" : "Notes: one text for every selected part"), ta,
      h("p.muted.small", "Saved in the project and printed in the parts list. The design log on the Parts & build tab is for the whole rocket."));
    host.replaceChildren(head, tabList, ...panels);
    update(comps);
    const again = focusId && document.getElementById(focusId);
    if (again && host.contains(again)) again.focus();
  }

  function sharedFields(comps) {
    const lists = comps.map((c) => (SHAPE_FIELDS[c.type] || []).map((f) => f[0]));
    const common = lists.reduce((a, b) => a.filter((p) => b.includes(p)));
    const all = Object.values(SHAPE_FIELDS).flat();
    return common.map((p) => all.find((f) => f[0] === p)).filter((f) => f && f[2] !== "text");
  }

  function field(comps, [path, label, kind], also = []) {
    const ids = comps.map((c) => c.id);
    const vals = comps.map((c) => get(c, path));
    const same = vals.every((v) => JSON.stringify(v) === JSON.stringify(vals[0]));
    const id = `rd-f-${path.replace(/\W/g, "-")}`;
    const mixed = same ? null : h("span.rd-mixed", "mixed: typing sets every selected part");
    const commit = (value) => onCommand(also.length ? [{ op: "set", ids, path, value }, ...also] : { op: "set", ids, path, value });
    let el;
    if (kind === "check") {
      const cb = h("input", { type: "checkbox", id, checked: same && !!vals[0] });
      cb.indeterminate = !same;
      cb.addEventListener("change", () => commit(cb.checked));
      el = h("label.rd-check", cb, label);
      E.fields.set(path, { kind, set: (v) => { if (document.activeElement !== cb) cb.checked = !!v; } });
    } else if (kind.startsWith("select:")) {
      const list = LISTS[kind.slice(7)] || FINISH;
      const sel = h("select.text-field.rd-sel", { id }, list.map(([v, t]) => h("option", { value: v }, t)));
      // a file can bring a choice this list does not have: show it as it is instead of an empty box
      if (same && vals[0] && !list.some(([v]) => v === vals[0])) sel.prepend(h("option", { value: vals[0] }, `${vals[0]} (from the file)`));
      sel.value = same ? vals[0] : "";
      sel.addEventListener("change", () => commit(sel.value));
      el = h("div.field", h("label.field-label", { for: id }, label), sel, mixed);
      E.fields.set(path, { kind, set: (v) => { if (document.activeElement !== sel) sel.value = v; } });
    } else if (kind === "text") {
      const inp = h("input.text-field", { id, value: same ? (vals[0] || "") : "" });
      inp.addEventListener("change", () => commit(inp.value.slice(0, 120)));
      el = h("div.field", h("label.field-label", { for: id }, label), inp);
      E.fields.set(path, { kind, set: (v) => { if (document.activeElement !== inp) inp.value = v || ""; } });
    } else if (kind === "count") {
      const inp = h("input.text-field", { id, type: "number", min: "1", max: "64", step: "1", value: same ? String(vals[0]) : "" });
      inp.addEventListener("change", () => { const n = parseInt(inp.value, 10); if (n >= 1 && n <= 64) commit(n); });
      el = h("div.field", h("label.field-label", { for: id }, label), inp, mixed);
      E.fields.set(path, { kind, set: (v) => { if (document.activeElement !== inp) inp.value = String(v); } });
    } else {
      const q = kind === "time" ? "time" : kind;
      const lim = kind === "length" ? { min: path.endsWith("offset") ? -100 : 0, max: 100 } : kind === "mass" ? { min: 0, max: 1e4 }
        : kind === "angle" ? { min: -Math.PI * 2, max: Math.PI * 2 } : { min: 0, max: 100 };
      if (path === "shape_param") { const r = PARAM[comps[0].shape] || [0, 0]; lim.min = r[0]; lim.max = r[1]; }
      const ni = numberInput({ label, quantity: q, value: same ? vals[0] : NaN, id, inline: true, ...lim, step: kind === "angle" ? 1 : 1,
        onCommit: (v) => commit(v) });
      if (mixed) ni.append(mixed);
      el = ni;
      E.fields.set(path, { kind, set: (v) => { if (document.activeElement !== ni.input && !ni.input.dataset.dirty) ni.setValue(v); } });
    }
    return el;
  }

  function update(comps) {
    E.comps = comps;
    for (const [path, f] of E.fields) {
      const vals = comps.map((c) => get(c, path));
      if (vals.every((v) => JSON.stringify(v) === JSON.stringify(vals[0]))) f.set(vals[0]);
    }
    if (comps.length) for (const f of E.live) f(comps);
    const k = kpiOf(comps);
    if (E.nums) {
      if (k.mass != null) setNum(E.nums.mass, k.mass, "mass"); else E.nums.mass.textContent = "—";
      if (k.length != null) setNum(E.nums.length, k.length, "length"); else E.nums.length.textContent = "—";
      if (k.cg != null) setNum(E.nums.cg, k.cg, "length"); else E.nums.cg.textContent = "—";
    }
  }

  function overrideRow(comps, key, label, kind, subKey) {
    const ids = comps.map((c) => c.id);
    const cur = comps[0].overrides || {};
    const on = cur[key] !== null && cur[key] !== undefined;
    const cb = h("input", { type: "checkbox", id: `rd-ov-${key}`, checked: on });
    const sub = h("input", { type: "checkbox", id: `rd-ov-${key}-sub`, checked: !!cur[subKey], disabled: !on });
    const ni = numberInput({ label: `${label} value`, quantity: kind, value: on ? cur[key] : NaN, id: `rd-ov-${key}-v`, inline: true, min: 0, max: kind === "mass" ? 1e4 : 100,
      onCommit: (v) => onCommand({ op: "set", ids, path: `overrides.${key}`, value: v }, key === "mass_kg" ? { measure: "mass", t_input: E.lastKey } : {}) });
    ni.input.disabled = !on;
    ni.input.addEventListener("keydown", (e) => { if (e.key === "Enter") E.lastKey = e.timeStamp || performance.now(); });
    const kp = kpiOf(comps);
    cb.addEventListener("change", () => onCommand({ op: "set", ids, path: `overrides.${key}`,
      value: cb.checked ? (key === "mass_kg" ? (kp.mass || 0.01) : key === "cg_m" ? Math.max((kp.cg || 0) - (kp.x0 || 0), 0) : 0.5) : null }));
    sub.addEventListener("change", () => onCommand({ op: "set", ids, path: `overrides.${subKey}`, value: sub.checked }));
    E.fields.set(`overrides.${key}`, { kind, set: (v) => {
      const onNow = v !== null && v !== undefined;
      cb.checked = onNow;
      ni.input.disabled = !onNow;
      sub.disabled = !onNow;
      if (onNow && document.activeElement !== ni.input && !ni.input.dataset.dirty) ni.setValue(v);
    } });
    E.fields.set(`overrides.${subKey}`, { kind: "check", set: (v) => { sub.checked = !!v; } });
    return h("div.card-like", h("label.rd-check", cb, label), ni, h("label.rd-check", sub, "Includes children"));
  }

  function materialPicker(comps) {
    const ids = comps.map((c) => c.id);
    const kind = MAT_KIND[comps[0].type] || "bulk";
    const cur = comps[0].material || {};
    const name = h("div.small", { id: "rd-mat-current" }, cur.name ? `${cur.name} (${cur.density} ${kind === "bulk" ? "kg/m³" : kind === "surface" ? "kg/m²" : "kg/m"})` : "No material set");
    const src = h("div.muted.small", cur.source || "");
    const btn = h("button.btn", { type: "button", id: "rd-mat-pick", onclick: () => pick() }, "Choose material…");
    async function pick() {
      const search = h("input.text-field", { "aria-label": "Search materials", placeholder: "Search materials" });
      const list = h("div.combo-list", { role: "listbox", "aria-label": "Materials", style: "max-height:260px;overflow:auto" });
      const run = async () => {
        const r = await api.post("/v1/design/materials", { text: search.value, kind });
        list.replaceChildren(...r.materials.slice(0, 200).map((m) => h("button.menu-item", { type: "button", role: "option",
          onclick: () => { pop.close(); onCommand({ op: "set", ids, path: "material", value: { name: m.name, type: m.type, density: m.density, source: m.source } }); } },
        `${m.name} · ${m.density}`)));
      };
      search.addEventListener("input", run);
      const pop = popover(btn, h("div", { style: "width:320px" }, search, list), { label: "Choose material" });
      await run();
      search.focus();
    }
    return h("div.field", h("span.field-label", `Material (${kind})`), name, src, btn);
  }

  function motorSection(c) {
    const isMount = c.motor_mount !== null && c.motor_mount !== undefined;
    const cb = h("input", { type: "checkbox", id: "rd-mount", checked: isMount });
    cb.addEventListener("change", () => onCommand({ op: "set", ids: [c.id], path: "motor_mount",
      value: cb.checked ? { overhang_m: 0.0, ignition_event: "automatic", ignition_delay_s: 0.0, motors: {} } : null }));
    const parts = [h("label.rd-check", cb, "Holds a motor (motor mount)")];
    if (isMount) {
      const m = E.mounts.get(c.id);
      parts.push(numberInput({ label: "Motor overhang", quantity: "length", value: c.motor_mount.overhang_m, id: "rd-overhang", inline: true, min: -1, max: 1,
        onCommit: (v) => onCommand({ op: "set", ids: [c.id], path: "motor_mount.overhang_m", value: v }) }));
      parts.push(h("div.field", h("span.field-label", "Motor"), h("div", { id: "rd-mount-motor" }, m && m.motor ? `${m.motor.designation} (${m.motor.class_designation || ""})` : "No motor yet"),
        h("button.btn.primary", { type: "button", id: "rd-choose-motor", onclick: (e) => onMotorPick(c.id, e.currentTarget) }, icon("library"), m && m.motor ? "Change motor…" : "Choose motor…")),
        fileSettings(c, c.motor_mount.motors, (k) => `motor_mount.motors.${k}.ignition`, (v) => v && v.ignition, c.motor_mount, "ignition_event", "ignition_delay_s", "light this motor"),
        field([c], ["motor_mount.ignition_event", "The motor lights at", "select:IGNITE"], alsoClear(c)), field([c], ["motor_mount.ignition_delay_s", "Delay after that", "time"], alsoClear(c)));
    }
    return h("div.card-like", { id: "rd-motor-section" }, ...parts);
  }

  // An .ork file writes the ignition of a mount once more for every motor configuration, and those win. Where they say the same as the mount,
  // an edit here clears them, so that it counts everywhere. Where one differs, it stays and the page says so (fileSettings).
  function alsoClear(c) {
    const mm = c.motor_mount;
    const own = Object.entries(mm.motors || {}).filter(([, v]) => v && v.ignition);
    if (!own.length || own.some(([, v]) => differs(v.ignition, mm.ignition_event, mm.ignition_delay_s))) return [];
    return own.map(([k]) => ({ op: "set", ids: [c.id], path: `motor_mount.motors.${k}.ignition`, value: null }));
  }
  const differs = (o, ev, dl) => (o.event || "automatic") !== ev || (o.delay_s || 0) !== (dl || 0);

  /** The settings a file gave single motor configurations, when they differ from the part's own: a sentence and a button that drops them. */
  function fileSettings(c, by, pathOf, pick, own, evKey, dlKey, what) {
    const rows = Object.entries(by || {}).filter(([, v]) => pick(v));
    const n = rows.filter(([, v]) => differs(pick(v), own[evKey], own[dlKey])).length;
    if (!n) return null;
    const clear = typeof pathOf === "string" ? [{ op: "set", ids: [c.id], path: pathOf, value: {} }]
      : rows.map(([k]) => ({ op: "set", ids: [c.id], path: pathOf(k), value: null }));
    return h("div.field.rd-file-settings", h("p.muted.small", `The file has its own way to ${what} in ${n} motor configuration${n > 1 ? "s" : ""}, and that is flown there instead of the choice below.`),
      h("button.btn", { type: "button", onclick: () => onCommand(clear) }, "Use the choice below everywhere"));
  }

  function toFreeform(c) {
    const pts = c.type === "trapezoid_fins"
      ? [[0, 0], [c.sweep_m, c.span_m], [c.sweep_m + c.tip_chord_m, c.span_m], [c.root_chord_m, 0]]
      : Array.from({ length: 17 }, (_, i) => { const t = Math.PI * i / 16; return [c.root_chord_m / 2 * (1 - Math.cos(t)), c.span_m * Math.sin(t)]; });
    const keep = ["name", "fin_count", "thickness_m", "cross_section", "cant_rad", "angle_offset_rad", "position", "material", "finish", "fillet_radius_m", "appearance", "comment"];
    const fields = Object.fromEntries(keep.filter((k) => c[k] !== undefined).map((k) => [k, c[k]]));
    onCommand([{ op: "add", type: "freeform_fins", parent: E.parentOf(c.id), fields: { ...fields, points: pts } }, { op: "delete", ids: [c.id] }]);
  }

  return { el: host, render, update, set parentOf(fn) { E.parentOf = fn; }, E };
}

export { uid };
