// UX-K1 keyboard shortcuts (UI_SPEC 7): one registry, a cheat sheet on "?", Ctrl+K command
// palette over pages and actions (the full search index with settings and glossary is A16, T25).
// Shortcuts that would change text while typing are skipped in text fields unless marked global.
import { h, icon } from "./dom.js";
import { modal } from "./components/modal.js";
import { PAGES, orderedPages } from "./nav.js";
import { project } from "./project.js";

const bindings = [];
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

export function register(list) {
  for (const b of list) {
    bindings.push({ ...b, combos: [b.keys, ...(b.alt || [])].map(norm) });
  }
}

function typing(t) {
  return t && (t.isContentEditable || (t.tagName === "INPUT" && !["button", "checkbox", "radio", "range"].includes(t.type)) || t.tagName === "TEXTAREA" || t.tagName === "SELECT");
}

export function install() {
  register([
    { keys: "Ctrl+K", label: "Command palette", run: () => palette(), global: true },
    { keys: "?", alt: ["Shift+?"], label: "Keyboard shortcuts", run: () => cheatSheet() },
  ]);
  document.addEventListener("keydown", (e) => {
    if (e.defaultPrevented) return;
    const c = comboOf(e);
    const b = bindings.find((x) => x.combos.includes(c));
    if (!b) return;
    // in a number field with no unsaved typing, Ctrl+Z / Ctrl+Y are the project's undo/redo (UX-X4)
    const fieldOk = b.inField && e.target && e.target.classList && e.target.classList.contains("num-field") && !e.target.dataset.dirty;
    if (typing(e.target) && !b.global && !fieldOk && c !== "escape") return;
    if (b.passive) { if (b.run() === true) e.preventDefault(); return; }
    e.preventDefault();
    b.run(e);
  });
}

export function cheatSheet() {
  const rows = bindings.filter((b) => !/^Alt\+[2-9]$/.test(b.keys)).map((b) => h("tr", h("td", b.label),
    h("td", h("kbd", b.keys.replace("Alt+1", "Alt+1…Alt+9")))));
  modal({ title: "Keyboard shortcuts", wide: true,
    body: h("table.keys-table", h("thead", h("tr", h("th", { scope: "col" }, "Action"), h("th", { scope: "col" }, "Keys"))), h("tbody", rows)),
    actions: [{ label: "Close", primary: true }] });
}

export function palette() {
  const mode = (project.status && project.status.mode) || "full";
  const items = [
    ...orderedPages(mode).map((id) => ({ label: `Go to ${PAGES[id].title}`, run: () => { location.hash = `#/${id}`; } })),
    ...bindings.filter((b) => b.keys !== "Ctrl+K" && !/^Alt\+\d$/.test(b.keys)).map((b) => ({ label: b.label, hint: b.keys, run: b.run })),
    { label: "Open the UI gallery", run: () => { location.hash = "#/gallery"; } },
    { label: "Open Diagnostics", run: () => { location.hash = "#/diagnostics"; } },
  ];
  const input = h("input.text-field.palette-input", { type: "text", placeholder: "Type a page or an action", "aria-label": "Command", role: "combobox",
    "aria-expanded": "true", "aria-controls": "palette-list", autocomplete: "off" });
  const list = h("ul.palette-list#palette-list", { role: "listbox", "aria-label": "Commands" });
  let shown = [], active = 0, dlg;
  const render = () => {
    const q = input.value.trim().toLowerCase();
    shown = items.filter((i) => !q || i.label.toLowerCase().includes(q)).slice(0, 12);
    active = Math.min(active, Math.max(0, shown.length - 1));
    list.replaceChildren(...shown.map((it, k) => h(`li.palette-item${k === active ? ".active" : ""}`, { role: "option", id: `pal-${k}`, "aria-selected": String(k === active),
      onmousedown: (e) => { e.preventDefault(); go(k); } }, icon("arrow-right"), h("span", it.label), it.hint ? h("kbd", it.hint) : null)));
    if (shown.length) input.setAttribute("aria-activedescendant", `pal-${active}`);
  };
  const go = (k) => { const it = shown[k]; dlg.close(); if (it) setTimeout(() => it.run(), 0); };
  input.addEventListener("input", () => { active = 0; render(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); active = (active + 1) % Math.max(1, shown.length); render(); }
    if (e.key === "ArrowUp") { e.preventDefault(); active = (active - 1 + shown.length) % Math.max(1, shown.length); render(); }
    if (e.key === "Enter") { e.preventDefault(); go(active); }
  });
  dlg = modal({ title: "Command palette", body: h("div.palette", input, list) });
  render();
  requestAnimationFrame(() => input.focus());
}
