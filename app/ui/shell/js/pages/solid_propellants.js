// UX-SM7 (T21a, SOL-14): the propellants of a solid motor. The motor has one propellant, used by every segment that names no other
// (the "Propellant" card, as before). "Add another propellant" makes a card with the same fields for single segments; each segment then
// gets a choice. The project holds the additional ones as solid.more_propellants (a short key and the same performance data; nothing else, PRP-07)
// and the choice as segments[i].propellant_key. A motor that has none writes neither, so its file is as it was.
import { h, icon } from "../dom.js";
import { card } from "../components/card.js";
import { combobox } from "../components/inputs.js";
import { tooltip } from "../components/overlay.js";
import { banner } from "../components/toast.js";
import { clone } from "./sheet.js";

const MOST = 8;                                   // solid/module.py MORE_PROPELLANTS_MAX

const list = (inp) => (inp && inp.more_propellants) || [];
const segments = (inp) => (inp && inp.segments) || [];

/** 1-based numbers of the segments that burn the propellant with this key (null: the motor's own). */
export const usedBy = (inp, key) => segments(inp).map((s, i) => ((s.propellant_key || null) === key ? i + 1 : 0)).filter(Boolean);

/** CSS class that colours a segment's drawings in the hue of its propellant ("" for the motor's own). */
export const hueOf = (inp, seg) => { const k = seg && seg.propellant_key ? list(inp).findIndex((p) => p.key === seg.propellant_key) : -1; return k < 0 ? "" : `prop-${k + 1}`; };

export const nameOf = (pr, fallback = "Unnamed propellant") => pr.name || pr.library_id || fallback;

const plural = (nums) => `segment${nums.length > 1 ? "s" : ""} ${nums.join(", ")}`;

/** The fields of one propellant: the library entry, density and burn-rate record. `ids`: element ids, `path`: its place in the project. */
export function propellantFields({ S, num, commit, rerender }, pr, { ids, path }) {
  const solids = (S.lib && S.lib.solids) || [];
  const laws = S.defs.burn_rates;
  const brId = (pr.burn_rate || {}).library_id || null;
  const law = laws.find((l) => l.id === brId);
  const body = [
    combobox({ label: "Propellant", id: ids.propellant, value: pr.library_id || null,
      items: solids.map((r) => ({ value: r.id, label: r.name || r.id })),
      onChange: async (v) => {
        const rec = solids.find((r) => r.id === v);
        // a name the user typed stays; one the app gave follows the choice
        if (!pr.key || !pr.name || pr.name === pr.library_id || /^Propellant \d+$/.test(pr.name)) pr.name = v;
        pr.library_id = v;
        const match = laws.find((l) => l.available && l.id.split(" ")[0] === v);
        pr.burn_rate = match ? { library_id: match.id } : (pr.burn_rate && pr.burn_rate.ranges ? pr.burn_rate : { library_id: null });
        if (rec && rec.of_default) pr.of = null;
        rerender();
        await commit("Propellant changed");
      } }),
    num("Density", pr, "density_kg_m3", "density", { id: ids.density, min: 500, max: 5000, path: `${path}.density_kg_m3`,
      tip: "Grain density as cast (measured; the theoretical value is an upper bound)" }),
    combobox({ label: "Burn-rate record", id: ids.burnrate, value: brId,
      items: laws.map((l) => ({ value: l.id, label: l.name, hint: l.available ? (l.unverified_ranges ? "not checked" : "") : "unavailable" })),
      onChange: async (v) => {
        const l = laws.find((x) => x.id === v);
        if (l && !l.available) { rerender(); return; }
        pr.burn_rate = { library_id: v };
        rerender();
        await commit("Burn-rate record changed");
      } }),
  ];
  if (!brId && (pr.burn_rate || {}).ranges) body.push(h("p.small.muted", `Burn rate entered in the project: ${pr.burn_rate.ranges.length} pressure range${pr.burn_rate.ranges.length > 1 ? "s" : ""}${pr.burn_rate.source ? ` (${pr.burn_rate.source})` : ""}.`));
  if (law && !law.available) body.push(banner("warning", `Unavailable: ${law.reason}`));
  if (law && law.unverified_ranges) {
    const b = h("span.badge.warning.not-checked", { tabindex: "0", dataset: { unverified: "burn-rate ranges" } }, icon("triangle-exclamation-point"),
      `${law.unverified_ranges} of ${law.ranges} ranges not checked at source`);
    tooltip(b, law.note || "Written from memory of the source table; compare with the source before relying on the result.", "bottom");
    body.push(h("div.unverified-row", b));
  }
  if (law && law.sigma_p_per_K === null) body.push(h("p.small.muted", "No published temperature sensitivity for this record: the hot and cold runs use the app's assumed value and say so on the Review tab."));
  if (law && law.source) body.push(h("p.small.muted.prop-source", h("strong", "Source: "), law.source));
  return body;
}

/** The button under the motor's own propellant. */
export function addPropellantButton({ S, commit, rerender }) {
  const more = list(S.inp);
  const full = more.length >= MOST;
  const btn = h("button.btn.small", { type: "button", id: "solid-add-propellant", disabled: full }, icon("plus"), "Add another propellant");
  if (full) btn.title = `A motor can have ${MOST} additional propellants`;
  btn.addEventListener("click", async () => {
    let k = 2;
    while (more.some((p) => p.key === `p${k}`)) k += 1;
    const pr = Object.assign(clone(S.inp.propellant), { key: `p${k}`, name: `Propellant ${k}` });
    S.inp.more_propellants = [...more, pr];
    rerender();
    const el = document.getElementById(`card-solid-propellant-p${k}`);
    if (el) { el.scrollIntoView({ block: "nearest" }); el.querySelector("input")?.focus({ preventScroll: true }); }
    await commit(`Propellant ${k} added; choose it in a segment`);
  });
  return h("div.add-propellant", btn, h("p.small.muted", more.length ? "Each segment below chooses its propellant."
    : "For motors whose segments do not all burn the same propellant. Every segment uses the one above until it is given another."));
}

/** One card per additional propellant. Its name tells it apart; it can be removed when no segment uses it. */
export function morePropellantCards(ctx) {
  const { S, commit, rerender } = ctx;
  return list(S.inp).map((pr, i) => {
    const mine = usedBy(S.inp, pr.key);
    const id = `in-solid-prop-${pr.key}`;
    const name = h("input.text-field", { id: `${id}-name`, type: "text", value: nameOf(pr), maxlength: "60", "aria-label": "Name of this propellant" });
    name.addEventListener("change", async () => {
      pr.name = name.value.trim() || `Propellant ${i + 2}`;
      rerender();
      await commit(`Propellant renamed to ${pr.name}`);
    });
    const remove = h("button.btn.small", { type: "button", id: `${id}-remove`, "aria-disabled": String(mine.length > 0),
      "aria-describedby": mine.length ? `${id}-why` : null }, icon("trash"), "Remove");
    remove.addEventListener("click", async () => {
      if (mine.length) return;
      const rest = list(S.inp).filter((p) => p !== pr);
      if (rest.length) S.inp.more_propellants = rest; else delete S.inp.more_propellants;
      rerender();
      document.getElementById("solid-add-propellant")?.focus();
      await commit(`${nameOf(pr)} removed`);
    });
    const c = card({ title: nameOf(pr), subtitle: mine.length ? `used by ${plural(mine)}` : "not used by any segment", id: `card-solid-propellant-${pr.key}`, getValues: () => pr,
      body: [h("label.field.prop-name", { for: name.id }, h("span.field-label", "Name"), name),
        ...propellantFields(ctx, pr, { ids: { propellant: id, density: `${id}-density`, burnrate: `${id}-burnrate` }, path: `more_propellants.${i}` }),
        h("div.prop-remove", remove, mine.length ? h("span.small.muted", { id: `${id}-why` }, `Give ${plural(mine)} another propellant first.`) : null)] });
    c.classList.add("propellant-card", `prop-${i + 1}`);
    c.dataset.key = pr.key;
    return c;
  });
}

/** The choice on a segment card; null while the motor has one propellant. */
export function segmentPropellant({ S, commit, rerender }, seg, i) {
  const more = list(S.inp);
  if (!more.length) return null;
  const id = `in-seg-${i}-propellant`;
  const known = !seg.propellant_key || more.some((p) => p.key === seg.propellant_key);
  const options = [["", `${nameOf(S.inp.propellant)} (the motor's)`], ...more.map((p) => [p.key, nameOf(p)])];
  if (!known) options.push([seg.propellant_key, `${seg.propellant_key}: not in this motor`]);
  const sel = h("select.text-field", { id }, options.map(([v, t]) => h("option", { value: v }, t)));
  sel.value = seg.propellant_key || "";
  sel.addEventListener("change", async () => {
    if (sel.value) seg.propellant_key = sel.value; else delete seg.propellant_key;
    rerender();
    document.getElementById(id)?.focus({ preventScroll: true });
    await commit(`Segment ${i + 1}: ${sel.options[sel.selectedIndex].textContent}`);
  });
  return h("div.field", h("label.field-label", { for: id }, "Propellant"), sel, known ? null : h("div.field-msg.error", "Choose one of this motor's propellants."));
}

/** Why the motor cannot be simulated because of a propellant that a segment uses, or null. */
export function propellantProblem(S) {
  const more = list(S.inp);
  const used = new Set(segments(S.inp).map((s) => s.propellant_key || null));
  const sizing = S.inp.mode === "sizing";
  for (const pr of [S.inp.propellant, ...(sizing ? [] : more)]) {
    if (!sizing && pr.key && !used.has(pr.key)) continue;                       // an unused one stops nothing
    const br = pr.burn_rate || {};
    const law = S.defs.burn_rates.find((l) => l.id === br.library_id);
    const who = pr.key ? `${nameOf(pr)}: ` : "";
    if (law && !law.available) return `${who}Burn-rate record unavailable: ${law.reason}`;
    if (!br.library_id && !br.ranges) return `${who}${who ? "choose" : "Choose"} a burn-rate record`;
  }
  const bad = sizing ? -1 : segments(S.inp).findIndex((s) => s.propellant_key && !more.some((p) => p.key === s.propellant_key));
  return bad >= 0 ? `Segment ${bad + 1}: choose its propellant` : null;
}

/** Colour key of the motor section when its segments differ: swatch, name and segments. */
export function propellantLegend(parts) {
  const by = new Map();
  for (const p of parts || []) if (p.kind === "segment" && p.propellant) by.set(p.propellant_index, { name: p.propellant, segs: [...((by.get(p.propellant_index) || {}).segs || []), p.index + 1] });
  if (!by.size) return null;
  return h("div.prop-legend", { role: "list", "aria-label": "Propellant of each segment" }, [...by].sort((a, b) => a[0] - b[0]).map(([k, v]) =>
    h(`span.prop-key.prop-${k}`, { role: "listitem" }, h("i", { "aria-hidden": "true" }), `${v.name}: ${plural(v.segs)}`)));
}
