// UX-K1 keyboard shortcuts (UI_SPEC 7): one registry, a cheat sheet on "?", Ctrl+K command palette (search.js: the same index as the
// search in Settings, A16). T25 (SH-07): every shortcut has an id and can be given other keys in Settings, Shortcuts; the changed ones are the
// preference `shortcuts` {id: keys}, "" takes one away. Shortcuts that would change text while typing are skipped in text fields unless global.
import { h } from "./dom.js";
import { modal } from "./components/modal.js";
import { prefs } from "./prefs.js";
import { openPalette } from "./search.js";
import { spaceKey } from "./replay/player.js";

export const bindings = [];
const norm = (s) => s.toLowerCase().replace(/\s+/g, "");

function comboOf(e) {
  const parts = [];
  if (e.ctrlKey || e.metaKey) parts.push("ctrl");
  if (e.altKey) parts.push("alt");
  if (e.shiftKey && !(e.key.length === 1 && !/[a-z0-9]/i.test(e.key))) parts.push("shift");
  let k = e.key;
  if (k === " ") k = "space";
  if (k === "Esc") k = "escape";
  if (e.altKey && /^Digit\d$/.test(e.code)) k = e.code.slice(5);
  if (k.length === 1) k = k.toLowerCase();
  parts.push(k.toLowerCase());
  return parts.join("+");
}

/** The keys a shortcut has now: the user's own, or the ones it came with. */
export const keysOf = (b) => { const own = (prefs.shortcuts || {})[b.id]; return own === undefined ? b.keys : own; };
const combosOf = (b) => { const own = (prefs.shortcuts || {})[b.id]; return own === undefined ? b.combos : own ? [norm(own)] : []; };

/** list: {id, keys, alt?, label, run, global?, inField?, passive?, fixed?}. fixed: cannot be given other keys; without run it is only listed. */
export function register(list) {
  for (const b of list) bindings.push({ ...b, combos: [b.keys, ...(b.alt || [])].map(norm) });
}

function typing(t) {
  return t && (t.isContentEditable || (t.tagName === "INPUT" && !["button", "checkbox", "radio", "range"].includes(t.type)) || t.tagName === "TEXTAREA" || t.tagName === "SELECT");
}

let capturing = false;

export function install() {
  register([
    { id: "palette", keys: "Ctrl+K", label: "Search everything (command palette)", run: () => openPalette(), global: true },
    { id: "shortcuts", keys: "?", alt: ["Shift+?"], label: "Keyboard shortcuts", run: () => cheatSheet() },
    { id: "play", keys: "Space", label: "Play or pause (launch replay, burnback, flow)", run: () => spaceKey(), passive: true },
    { id: "menu", keys: "Shift+F10", label: "Menu of the focused element (as a right-click)", fixed: true },
    { id: "part_delete", keys: "Delete", label: "Delete the selected part (Rocket Designer)", fixed: true },
    { id: "part_duplicate", keys: "Ctrl+D", label: "Duplicate the selected part (Rocket Designer)", fixed: true },
  ]);
  document.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || capturing) return;
    const c = comboOf(e);
    const b = bindings.find((x) => x.run && combosOf(x).includes(c));
    if (!b) return;
    // in a number field with no unsaved typing, Ctrl+Z / Ctrl+Y are the project's undo/redo (UX-X4)
    const fieldOk = b.inField && e.target && e.target.classList && e.target.classList.contains("num-field") && !e.target.dataset.dirty;
    if (typing(e.target) && !b.global && !fieldOk && c !== "escape") return;
    if (b.passive) { if (b.run() === true) e.preventDefault(); return; }
    e.preventDefault();
    b.run(e);
  });
}

/** The shortcuts as they are listed: Alt+1 to Alt+9 are one line. */
export const listed = () => bindings.filter((b) => !/^module_[2-9]$/.test(b.id));
export const shownKeys = (b) => (b.id === "module_1" ? "Alt+1…Alt+9" : keysOf(b));

export function cheatSheet() {
  const rows = listed().filter((b) => shownKeys(b)).map((b) => h("tr", h("td", b.label), h("td", h("kbd", shownKeys(b)))));
  modal({ title: "Keyboard shortcuts", wide: true,
    body: [h("table.keys-table", h("thead", h("tr", h("th", { scope: "col" }, "Action"), h("th", { scope: "col" }, "Keys"))), h("tbody", rows)),
      h("p.small.muted", "Give an action other keys in Settings, Shortcuts.")],
    actions: [{ label: "Close", primary: true }] });
}

// ------------------------------------------------------------------------ other keys (Settings, Shortcuts)
const NAMED = { " ": "Space", Enter: "Enter", Tab: "Tab", Insert: "Insert", Delete: "Delete", Home: "Home", End: "End", PageUp: "PageUp", PageDown: "PageDown",
  ArrowUp: "ArrowUp", ArrowDown: "ArrowDown", ArrowLeft: "ArrowLeft", ArrowRight: "ArrowRight" };
// what moves through the page and what copies text stays as it is everywhere
const KEPT = new Set(["tab", "shift+tab", "enter", "space", "arrowup", "arrowdown", "arrowleft", "arrowright", "shift+arrowup", "shift+arrowdown", "shift+arrowleft",
  "shift+arrowright", "home", "end", "pageup", "pagedown", "delete", "ctrl+c", "ctrl+x", "ctrl+v", "ctrl+a", "ctrl+d", "alt+f4", "shift+f10", ...Array.from({ length: 9 }, (_, i) => `alt+${i + 1}`)]);

/** Why these keys cannot belong to action `id`; null when they can. */
export function refusal(id, keys) {
  const n = norm(keys);
  if (KEPT.has(n)) return `${keys} already moves through the page or edits text`;
  const other = bindings.find((b) => b.id !== id && combosOf(b).includes(n));
  return other ? `${keys} is already "${other.label}"` : null;
}

/** The next keys pressed, as text ("Ctrl+Shift+E"); null when Esc was pressed. onHint tells what is held so far. */
export function capture(onHint = () => {}) {
  capturing = true;
  return new Promise((resolve) => {
    const end = (v) => { capturing = false; document.removeEventListener("keydown", down, true); resolve(v); };
    function down(e) {
      e.preventDefault();
      e.stopPropagation();
      const mods = [e.ctrlKey || e.metaKey ? "Ctrl" : "", e.altKey ? "Alt" : "", e.shiftKey ? "Shift" : ""].filter(Boolean);
      if (["Control", "Alt", "Shift", "Meta", "AltGraph"].includes(e.key)) { onHint(`${mods.join("+")}+…`); return; }
      if (e.key === "Escape") { end(null); return; }
      const sign = e.key.length === 1 && !/[a-z0-9]/i.test(e.key);
      const k = NAMED[e.key] || (/^F([1-9]|1[0-2])$/.test(e.key) ? e.key : /^[!-~]$/.test(e.key) ? e.key.toUpperCase() : null);
      if (!k) { onHint("That key cannot be used; try another"); return; }
      end([...mods.filter((m) => !(sign && m === "Shift")), k].join("+"));
    }
    document.addEventListener("keydown", down, true);
  });
}
