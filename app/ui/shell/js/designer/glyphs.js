// Component pictograms for the Rocket Designer's palette and tree (T13, UX-RD2). Our own drawings (24 x 24, stroke
// 1.75, round caps: the look of the bundled icon set, UI_SPEC 2.3), one per component type; nothing copied.
import { icon } from "../dom.js";

const P = {
  nose_cone: '<path d="M3 12c4-6 9-7 18-7v14c-9 0-14-1-18-7z"/>',
  body_tube: '<rect x="2.5" y="7" width="19" height="10" rx="1"/>',
  transition: '<path d="M3 6h7l11 3.5v5L10 18H3z"/>',
  tail_cone: '<path d="M3 5.5h9l9 4v5l-9 4H3z"/><path d="M12 5.5v13"/>',
  inner_tube: '<rect x="2.5" y="5" width="19" height="14" rx="1"/><rect x="5" y="9" width="14" height="6" rx="1"/>',
  tube_coupler: '<rect x="2.5" y="6" width="19" height="12" rx="1"/><path d="M8 6v12M16 6v12"/>',
  centering_ring: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/>',
  bulkhead: '<circle cx="12" cy="12" r="9"/><path d="M7 12h10"/>',
  engine_block: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="6"/><path d="M12 6v12"/>',
  mass_component: '<path d="M7 9h10l3 11H4z"/><circle cx="12" cy="6" r="2.5"/>',
  trapezoid_fins: '<path d="M3 20h18l-5-12H9z"/>',
  elliptical_fins: '<path d="M3 20h18c0-7-4-13-9-13S3 13 3 20z"/>',
  freeform_fins: '<path d="M3 20h18l-2-9-5 3-3-8-6 6z"/><circle cx="14" cy="14" r="1"/><circle cx="11" cy="6" r="1"/>',
  tube_fins: '<circle cx="12" cy="12" r="4"/><circle cx="12" cy="4.5" r="2.5"/><circle cx="18.5" cy="16" r="2.5"/><circle cx="5.5" cy="16" r="2.5"/>',
  parachute: '<path d="M3 11a9 7 0 0 1 18 0z"/><path d="M3 11l9 9 9-9M9 11l3 9 3-9"/>',
  streamer: '<path d="M4 4h4v16H4z"/><path d="M8 6c4 0 4 3 8 3s4-3 4-3v8s0 3-4 3-4-3-8-3"/>',
  shock_cord: '<path d="M3 17c3 0 3-10 6-10s3 10 6 10 3-10 6-10"/>',
  launch_lug: '<rect x="4" y="9" width="16" height="6" rx="3"/><path d="M2 19h20"/>',
  rail_button: '<path d="M8 6h8v3h-2v4h3v3H7v-3h3V9H8z"/><path d="M3 20h18"/>',
  add_on: '<path d="M3 18c3-7 6-9 10-9h6v9z"/><circle cx="15" cy="13.5" r="1.75"/><path d="M2 18h20"/>',
  pod_set: '<rect x="2.5" y="9" width="19" height="6" rx="1"/><rect x="6" y="3" width="12" height="4" rx="2"/><rect x="6" y="17" width="12" height="4" rx="2"/>',
  booster: '<rect x="7" y="9" width="14" height="6" rx="1"/><path d="M2 3h9l3 3H2zM2 21h9l3-3H2z"/>',
  stage: '<rect x="2.5" y="8" width="8" height="8" rx="1"/><rect x="13.5" y="8" width="8" height="8" rx="1"/><path d="M10.5 12h3"/>',
  rocket: '<path d="M3 12c3-4 8-5 13-5l5 5-5 5c-5 0-10-1-13-5z"/><path d="M16 7l2-3M16 17l2 3"/>',
  motor: '<rect x="3" y="8" width="13" height="8" rx="1"/><path d="M16 9.5l5-1.5v8l-5-1.5"/>',
};

const cache = new Map();

/** The pictogram of a component type as an inline SVG (aria-hidden; the label goes on the control). The element comes
 *  from the shared icon helper (viewBox 24, stroke 1.75, round caps) and takes this file's drawing. */
export function glyph(type, cls = "rd-glyph") {
  let t = cache.get(type);
  if (!t) {
    t = icon("square");
    t.innerHTML = P[type] || P.body_tube;
    t.removeAttribute("class");
    cache.set(type, t);
  }
  const s = t.cloneNode(true);
  s.setAttribute("class", cls);
  s.setAttribute("aria-hidden", "true");
  return s;
}

export const TYPE_LABEL = {
  rocket: "Rocket", stage: "Stage", booster: "Booster", pod_set: "Pod", nose_cone: "Nose cone", body_tube: "Body tube", transition: "Transition",
  tail_cone: "Tail cone", inner_tube: "Inner tube", tube_coupler: "Coupler", centering_ring: "Centering ring", bulkhead: "Bulkhead",
  engine_block: "Engine block", mass_component: "Mass", trapezoid_fins: "Trapezoidal fins", elliptical_fins: "Elliptical fins",
  freeform_fins: "Freeform fins", tube_fins: "Tube fins", parachute: "Parachute", streamer: "Streamer", shock_cord: "Shock cord",
  launch_lug: "Launch lug", rail_button: "Rail button", add_on: "Add-on part", motor: "Motor",
};
