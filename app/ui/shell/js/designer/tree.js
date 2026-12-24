// Component tree of the Rocket Designer (T13, UX-RD1): the WAI-ARIA tree pattern (role tree / treeitem / group,
// aria-level, aria-expanded, aria-selected, aria-multiselectable, roving tabindex), drag to reorder or move between
// parents, a context menu (right-click, Shift+F10 or the Menu key), multi-select (Ctrl/Shift click, Shift+Arrow,
// Space, Ctrl+A), eye (hide in views) and lock icons. Keyboard: Arrow keys move, Right/Left expand, collapse or go to
// the child/parent, Home/End, type-ahead, Alt+Up/Down reorders, Alt+Shift+Left/Right moves out of / into the
// neighbour, Delete, Ctrl+D duplicate, Ctrl+C/X/V, F2 rename. The tree changes nothing itself: every action goes to
// the page as a command (rocketstudio.design.edit), so it is undoable (UX-X4).
import { h, icon, announce } from "../dom.js";
import { menu } from "../components/overlay.js";
import { openMenuAt } from "../components/context_menu.js";
import { glyph, TYPE_LABEL } from "./glyphs.js";

const CONTAINERS = new Set(["rocket", "stage", "booster", "pod_set", "nose_cone", "body_tube", "transition", "inner_tube", "tube_coupler"]);

export function createTree({ onSelect, onCommand, onContext, canHold, onCopy, onPaste }) {
  const root = h("ul.rd-tree", { role: "tree", "aria-label": "Rocket components", "aria-multiselectable": "true", tabindex: "0", id: "rd-tree" });
  const S = { design: null, sel: [], focus: null, collapsed: new Set(), byId: new Map(), parentOf: new Map(), order: [], mounts: new Map(),
    drag: null, typed: "", typedAt: 0 };

  // ------------------------------------------------------------------ render
  function render(design, sel, mounts) {
    S.design = design;
    S.sel = sel.slice();
    S.mounts = new Map((mounts || []).map((m) => [m.id, m]));
    S.byId.clear();
    S.parentOf.clear();
    if (!design) { root.replaceChildren(); S.order = []; return; }
    const kids = [item(design.rocket, 1, null)];
    root.replaceChildren(...kids);
    S.order = visible();
    if (!S.focus || !S.byId.has(S.focus)) S.focus = S.sel[0] || design.rocket.id;
    applyFocus(false);
  }

  function item(c, level, parent) {
    S.byId.set(c.id, c);
    S.parentOf.set(c.id, parent);
    const kids = c.children || [];
    const open = kids.length > 0 && !S.collapsed.has(c.id);
    const name = h("span.rd-name", { class: c.hidden ? "hidden-part" : null }, c.name || TYPE_LABEL[c.type] || c.type);
    const mount = S.mounts.get(c.id);
    const twisty = h("span.rd-twisty", { "aria-hidden": "true" }, kids.length ? icon(open ? "chevron-down" : "chevron-right") : null);
    twisty.addEventListener("click", (e) => { e.stopPropagation(); toggle(c.id); });
    const eye = c.type !== "rocket" && c.type !== "stage" ? h("button.rd-rowbtn", { type: "button", tabindex: "-1", class: c.hidden ? "on" : null,
      "aria-label": `${c.hidden ? "Show" : "Hide"} ${c.name} in the views`, title: c.hidden ? "Hidden in the views: show" : "Hide in the views",
      onclick: (e) => { e.stopPropagation(); onCommand({ op: "hide", ids: targetIds(c.id), value: !c.hidden }); } }, icon(c.hidden ? "eye-off" : "eye")) : null;
    const lock = c.type !== "rocket" ? h("button.rd-rowbtn", { type: "button", tabindex: "-1", class: c.locked ? "on" : null,
      "aria-label": `${c.locked ? "Unlock" : "Lock"} ${c.name}`, title: c.locked ? "Locked: unlock" : "Lock against edits",
      onclick: (e) => { e.stopPropagation(); onCommand({ op: "lock", ids: targetIds(c.id), value: !c.locked }); } }, icon(c.locked ? "lock" : "lock-open")) : null;
    const row = h("div.rd-row", { style: `padding-left:${(level - 1) * 14 + 2}px`, draggable: c.type !== "rocket" ? "true" : null },
      twisty, glyph(c.type), name, mount && mount.motor ? h("span.rd-motor-tag", { title: "Motor in this mount" }, mount.motor.class_designation || mount.motor.designation) : null,
      eye, lock);
    const li = h("li", { role: "treeitem", id: `rd-ti-${c.id}`, "aria-level": String(level), "aria-selected": String(S.sel.includes(c.id)),
      "aria-label": `${TYPE_LABEL[c.type] || c.type} ${c.name}${c.hidden ? ", hidden" : ""}${c.locked ? ", locked" : ""}${mount && mount.motor ? `, motor ${mount.motor.designation}` : ""}`,
      tabindex: "-1", dataset: { id: c.id, type: c.type } }, row);
    if (kids.length) li.setAttribute("aria-expanded", String(open));
    if (kids.length && open) li.append(h("ul", { role: "group" }, kids.map((k) => item(k, level + 1, c.id))));
    row.addEventListener("click", (e) => clickSelect(c.id, e));
    row.addEventListener("contextmenu", (e) => { e.preventDefault(); if (!S.sel.includes(c.id)) select([c.id], c.id); openMenu(row, c.id, e); });
    row.addEventListener("dblclick", () => toggle(c.id));
    dragHandlers(row, c);
    return li;
  }

  function visible() {
    return [...root.querySelectorAll("[role=treeitem]")].map((li) => li.dataset.id);
  }

  const liOf = (id) => document.getElementById(`rd-ti-${id}`);

  function applyFocus(move = true) {
    for (const li of root.querySelectorAll("[role=treeitem]")) {
      const on = li.dataset.id === S.focus;
      li.tabIndex = on ? 0 : -1;
      li.classList.toggle("focused", on && root.contains(document.activeElement));
    }
    root.tabIndex = S.focus ? -1 : 0;
    const li = liOf(S.focus);
    if (li) {
      root.setAttribute("aria-activedescendant", li.id);
      if (move) { li.focus({ preventScroll: true }); li.scrollIntoView({ block: "nearest" }); }
    }
  }

  function select(ids, focus = ids[ids.length - 1]) {
    S.sel = ids.filter((x) => S.byId.has(x));
    S.focus = focus || S.focus;
    for (const li of root.querySelectorAll("[role=treeitem]")) li.setAttribute("aria-selected", String(S.sel.includes(li.dataset.id)));
    applyFocus(root.contains(document.activeElement));
    onSelect(S.sel.slice(), S.focus);
  }

  function clickSelect(id, e) {
    if (e.shiftKey && S.focus) {
      const a = S.order.indexOf(S.focus), b = S.order.indexOf(id);
      const [i, j] = a < b ? [a, b] : [b, a];
      select(S.order.slice(i, j + 1), id);
    } else if (e.ctrlKey || e.metaKey) {
      select(S.sel.includes(id) ? S.sel.filter((x) => x !== id) : [...S.sel, id], id);
    } else select([id], id);
    liOf(id) && liOf(id).focus({ preventScroll: true });
  }

  function targetIds(id) { return S.sel.includes(id) ? S.sel.slice() : [id]; }

  function toggle(id, force) {
    const c = S.byId.get(id);
    if (!c || !(c.children || []).length) return;
    const open = force !== undefined ? force : S.collapsed.has(id);
    if (open) S.collapsed.delete(id); else S.collapsed.add(id);
    render(S.design, S.sel, [...S.mounts.values()]);
    S.focus = id;
    applyFocus(true);
  }

  // ------------------------------------------------------------------ context menu (UX-RD1; T25 SH-07: at the pointer, and for several parts at once)
  const sameKind = (id) => S.order.filter((x) => S.byId.get(x).type === S.byId.get(id).type);

  function openMenu(anchor, id, e = null) {
    const c = S.byId.get(id);
    const ids = targetIds(id);
    const isRoot = c.type === "rocket";
    const many = ids.length > 1, alike = sameKind(id);
    const items = [
      ...(many ? [{ label: `Edit ${ids.length} parts together`, onSelect: () => onContext("edit", ids, id) }, "-"] : []),
      { label: "Add child…", disabled: !CONTAINERS.has(c.type), reason: "this part holds nothing", onSelect: () => onContext("add-child", ids, id) },
      { label: "Duplicate (Ctrl+D)", disabled: isRoot, onSelect: () => onCommand({ op: "duplicate", ids }) },
      { label: "Copy (Ctrl+C)", disabled: isRoot, onSelect: () => onCopy(ids) },
      { label: "Cut (Ctrl+X)", disabled: isRoot, onSelect: () => { onCopy(ids); onCommand({ op: "delete", ids }); } },
      { label: "Paste into (Ctrl+V)", onSelect: () => onPaste(id) },
      { label: "Delete (Delete)", disabled: isRoot, onSelect: () => onCommand({ op: "delete", ids }) },
      "-",
      { label: c.hidden ? "Show in the views" : "Hide in the views", disabled: isRoot || c.type === "stage", onSelect: () => onCommand({ op: "hide", ids, value: !c.hidden }) },
      { label: c.locked ? "Unlock" : "Lock", disabled: isRoot, onSelect: () => onCommand({ op: "lock", ids, value: !c.locked }) },
      { label: "Rename (F2)", onSelect: () => rename(id) },
      { label: `Select every ${(TYPE_LABEL[c.type] || c.type).toLowerCase()} (${alike.length})`, disabled: alike.length < 2, reason: "there is only this one", onSelect: () => select([...alike.filter((x) => x !== id), id], id) },
      { label: "Save as preset", disabled: true, reason: "the parts library holds the parts that come with the app" },
    ];
    const label = many ? `Actions for ${ids.length} parts` : `Actions for ${c.name}`;
    if (e && Number.isFinite(e.clientX)) openMenuAt(e, items, label); else menu(anchor, items, { label, side: "right" });
  }

  function rename(id) {
    const li = liOf(id);
    const c = S.byId.get(id);
    if (!li || !c) return;
    const name = li.querySelector(".rd-name");
    const input = h("input.text-field", { value: c.name, "aria-label": `New name for ${c.name}`, style: "height:22px;flex:1" });
    name.replaceWith(input);
    input.focus();
    input.select();
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      const v = input.value.trim();
      if (ok && v && v !== c.name) onCommand({ op: "set", ids: [id], path: "name", value: v.slice(0, 120) });
      else render(S.design, S.sel, [...S.mounts.values()]);
      setTimeout(() => liOf(id) && liOf(id).focus(), 0);
    };
    input.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); });
    input.addEventListener("blur", () => finish(true));
  }

  // ------------------------------------------------------------------ drag (UX-RD1)
  function zone(row, e) {
    const r = row.getBoundingClientRect();
    const f = (e.clientY - r.top) / r.height;
    return f < 0.28 ? "before" : f > 0.72 ? "after" : "into";
  }

  function dropPlan(targetId, where) {
    const ids = S.drag || [];
    const t = S.byId.get(targetId);
    if (!t || !ids.length || ids.includes(targetId)) return null;
    for (const id of ids) {                          // no drop inside one's own subtree
      let p = targetId;
      while (p) { if (p === id) return null; p = S.parentOf.get(p); }
    }
    if (where === "into") return ids.every((id) => canHold(t.type, S.byId.get(id).type)) ? { parent: targetId, index: null } : null;
    const pid = S.parentOf.get(targetId);
    const p = S.byId.get(pid);
    if (!p || !ids.every((id) => canHold(p.type, S.byId.get(id).type))) return null;
    const idx = (p.children || []).findIndex((k) => k.id === targetId);
    return { parent: pid, index: where === "before" ? idx : idx + 1 };
  }

  function clearDrop() { for (const r of root.querySelectorAll(".rd-row")) r.classList.remove("drop-into", "drop-before", "drop-after", "drop-no"); }

  function dragHandlers(row, c) {
    row.addEventListener("dragstart", (e) => {
      S.drag = targetIds(c.id).filter((id) => S.byId.get(id).type !== "rocket");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", S.drag.join(","));
    });
    row.addEventListener("dragend", () => { S.drag = null; clearDrop(); });
    row.addEventListener("dragover", (e) => {
      if (!S.drag) return;
      const where = zone(row, e);
      const plan = dropPlan(c.id, where);
      clearDrop();
      row.classList.add(plan ? `drop-${where}` : "drop-no");
      if (plan) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; }
    });
    row.addEventListener("dragleave", () => row.classList.remove("drop-into", "drop-before", "drop-after", "drop-no"));
    row.addEventListener("drop", (e) => {
      e.preventDefault();
      const plan = S.drag && dropPlan(c.id, zone(row, e));
      clearDrop();
      if (plan) onCommand(plan.index === null ? { op: "move", ids: S.drag, parent: plan.parent } : { op: "move", ids: S.drag, parent: plan.parent, index: plan.index });
      S.drag = null;
    });
  }

  // ------------------------------------------------------------------ keyboard (WAI-ARIA tree)
  root.addEventListener("focusin", () => applyFocus(false));
  root.addEventListener("focusout", () => setTimeout(() => applyFocus(false), 0));
  root.addEventListener("keydown", (e) => {
    if (!S.design || e.target.tagName === "INPUT") return;
    const id = S.focus;
    const c = S.byId.get(id);
    const i = S.order.indexOf(id);
    const ctrl = e.ctrlKey || e.metaKey;
    const go = (j, extend = e.shiftKey) => {
      j = Math.max(0, Math.min(S.order.length - 1, j));
      const to = S.order[j];
      if (extend) {
        const anchor = S.sel.length ? S.order.indexOf(S.sel[0]) : i;
        const [a, b] = anchor < j ? [anchor, j] : [j, anchor];
        select(S.order.slice(a, b + 1), to);
      } else if (ctrl) { S.focus = to; applyFocus(true); } else select([to], to);
    };
    let handled = true;
    if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      if (c && c.type !== "rocket") onCommand({ op: "reorder", id, delta: e.key === "ArrowUp" ? -1 : 1 });
    } else if (e.altKey && e.shiftKey && e.key === "ArrowLeft") {             // move out to the grandparent, after the parent
      const pid = S.parentOf.get(id), gid = pid && S.parentOf.get(pid);
      const g = gid && S.byId.get(gid);
      if (g && canHold(g.type, c.type)) onCommand({ op: "move", ids: [id], parent: gid, index: g.children.findIndex((k) => k.id === pid) + 1 });
      else announce(`${c.name} cannot move out of its parent`);
    } else if (e.altKey && e.shiftKey && e.key === "ArrowRight") {            // move into the sibling above
      const pid = S.parentOf.get(id);
      const sib = pid && S.byId.get(pid).children;
      const k = sib ? sib.findIndex((x) => x.id === id) : -1;
      const prev = k > 0 ? sib[k - 1] : null;
      if (prev && canHold(prev.type, c.type)) onCommand({ op: "move", ids: [id], parent: prev.id });
      else announce(`${c.name} cannot move into the part above it`);
    } else if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(S.order.length - 1);
    else if (e.key === "ArrowRight") {
      if (c && (c.children || []).length) { if (S.collapsed.has(id)) toggle(id, true); else go(i + 1, false); }
    } else if (e.key === "ArrowLeft") {
      if (c && (c.children || []).length && !S.collapsed.has(id)) toggle(id, false);
      else if (S.parentOf.get(id)) go(S.order.indexOf(S.parentOf.get(id)), false);
    } else if (e.key === "Enter") select([id], id);
    else if (e.key === " ") select(S.sel.includes(id) ? S.sel.filter((x) => x !== id) : [...S.sel, id], id);
    else if (ctrl && (e.key === "a" || e.key === "A")) select(S.order.slice(), id);
    else if (e.key === "*") { const pid = S.parentOf.get(id); for (const k of (S.byId.get(pid) || S.design.rocket).children || []) S.collapsed.delete(k.id); render(S.design, S.sel, [...S.mounts.values()]); }
    else if (e.key === "Delete" && c && c.type !== "rocket") onCommand({ op: "delete", ids: targetIds(id) });
    else if (ctrl && (e.key === "d" || e.key === "D") && c && c.type !== "rocket") onCommand({ op: "duplicate", ids: targetIds(id) });
    else if (ctrl && (e.key === "c" || e.key === "C")) onCopy(targetIds(id));
    else if (ctrl && (e.key === "x" || e.key === "X")) { onCopy(targetIds(id)); onCommand({ op: "delete", ids: targetIds(id) }); }
    else if (ctrl && (e.key === "v" || e.key === "V")) onPaste(id);
    else if (e.key === "F2") rename(id);
    else if ((e.shiftKey && e.key === "F10") || e.key === "ContextMenu") { const li = liOf(id); if (li) openMenu(li.querySelector(".rd-row"), id); }
    else if (e.key.length === 1 && !ctrl && !e.altKey && /\S/.test(e.key)) {   // type-ahead
      const now = performance.now();
      S.typed = (now - S.typedAt < 600 ? S.typed : "") + e.key.toLowerCase();
      S.typedAt = now;
      const names = S.order.map((x) => (S.byId.get(x).name || "").toLowerCase());
      let j = names.findIndex((n, k) => k > i && n.startsWith(S.typed));
      if (j < 0) j = names.findIndex((n) => n.startsWith(S.typed));
      if (j >= 0) go(j, false);
    } else handled = false;
    if (handled) { e.preventDefault(); e.stopPropagation(); }
  });

  return {
    el: root, render, select, focus: () => { const li = liOf(S.focus); (li || root).focus(); },
    selected: () => S.sel.slice(), focused: () => S.focus, state: S,
  };
}
