// Flight page, the recommended ejection delay (T23a; UI_SPEC 5.12 UX-F9; MOT-06): the time from burnout to apogee less the parachute's lag, and
// the delay to order or to drill the motor to. Everything shown comes from GET /v1/flier/delay; "Use this delay" writes it into the motor
// configuration as one undo step.
import { h, icon } from "../dom.js";
import { figureFrame } from "./sheet.js";
import { banner, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { num } from "../format.js";
import { refresh } from "../project.js";
import { setLastAction } from "../shell.js";

export function delayCard() {
  const { el, body } = figureFrame("Ejection delay (MOT-06)", null, "fl-delay-card");
  body.id = "fl-delay";
  const S = { d: null };
  const set = (d) => (typeof d.current === "number" ? h("span", "The motor is set to ", num(d.current, "time"), ".") : d.current === "plugged" ? "The motor is set to plugged." : "No delay is set for the motor.");

  function render() {
    const d = S.d;
    el.hidden = !d || !d.available;
    if (el.hidden) return;
    const about = h("p.small.muted", { id: "fl-delay-how" }, "Burnout to apogee", d.lag_s ? [", less the ", num(d.lag_s, "time"), ` that ${d.device} takes after the charge`] : null, d.stage ? ` (${d.stage})` : null, ". ",
      d.plus_minus_s !== undefined ? `± is one standard deviation over ${d.runs} Monte Carlo flights.` : h("a", { href: "#/monte-carlo" }, "Run the Monte Carlo for its ±."));
    const ideal = h("div.fl-delay-ideal", h("span.muted", "Ideal "), h("span", { id: "fl-delay-ideal" }, num(d.ideal_s, "time")), d.plus_minus_s !== undefined ? h("span", { id: "fl-delay-sd" }, " ± ", num(d.plus_minus_s, "time", { sig: 2 })) : null);
    const head = h("div.fl-delay-head", h("div.fl-delay-value", { id: "fl-delay-value", dataset: { delay: d.delay_s === null ? "" : String(d.delay_s) } }, d.delay_s === null ? h("span.muted", "No charge") : num(d.delay_s, "time")),
      h("div", h("div", { id: "fl-delay-text" }, d.text), ideal),
      d.delay_s === null ? null : h("button.btn", { type: "button", id: "fl-delay-use", disabled: d.in_use || d.status !== "solved", onclick: () => use() }, icon(d.in_use ? "check" : "clock"), d.in_use ? "In use" : "Use this delay"));
    const sold = (d.sold_s || []).length ? h("p.small", { id: "fl-delay-sold" }, `${d.designation} comes with ${d.sold_s.map((x) => `${x}`).join(", ")} s${d.plugged ? " or plugged" : ""}. `, set(d)) : null;
    body.replaceChildren(...[head, d.warning && d.delay_s !== null ? banner("warning", `${d.warning.charAt(0).toUpperCase()}${d.warning.slice(1)}.`) : null, sold,
      d.sold && d.sold.note ? h("p.small.muted", `${d.sold.note.charAt(0).toUpperCase()}${d.sold.note.slice(1)}.`) : null, about].filter(Boolean));
  }

  async function load() {
    try { S.d = await api.get("/v1/flier/delay"); } catch (_) { S.d = null; }
    render();
    return S.d;
  }

  async function use() {
    try {
      const r = await api.post("/v1/flier/delay/use", {});
      await refresh();
      setLastAction(`Ejection delay set to ${r.delay_s} s (Undo brings the old one back)`);
      await load();
      return r;
    } catch (e) { toastError("The delay was not set", e); return null; }
  }
  return { el, load, use, state: S };
}
