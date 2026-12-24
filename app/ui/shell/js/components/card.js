// UX-C5 card: title, optional subtitle, collapse chevron, "?" help, overflow menu (reset to
// defaults, copy values, paste values; UX-X6). UI-06: rounded corners, collapsible sections.
import { h, icon, uid } from "../dom.js";
import { menu, tooltip } from "./overlay.js";
import { toast } from "./toast.js";

export function card({ title, subtitle, help, body, collapsible = true, collapsed = false, actions = [],
  onReset, getValues, setValues, id } = {}) {
  const bodyId = uid("card-body");
  const content = h("div.card-body", { id: bodyId }, body);
  const chevron = collapsible ? h("button.icon-btn.card-chevron", { type: "button", "aria-expanded": String(!collapsed),
    "aria-controls": bodyId, "aria-label": `${collapsed ? "Expand" : "Collapse"} ${title}` }, icon("chevron-down")) : null;
  const items = [];
  if (onReset) items.push({ label: "Reset to defaults", onSelect: onReset });
  if (getValues) items.push({ label: "Copy values", onSelect: async () => {
    await navigator.clipboard.writeText(JSON.stringify(getValues(), null, 1)).catch(() => {});
    toast("success", "Values copied", { message: `${title}: values on the clipboard as JSON` });
  } });
  if (setValues) items.push({ label: "Paste values", onSelect: async () => {
    try {
      const v = JSON.parse(await navigator.clipboard.readText());
      setValues(v);
      toast("success", "Values pasted", { message: title });
    } catch (e) {
      toast("error", "Nothing to paste", { message: "The clipboard does not hold card values", fix: "Copy values from a card first" });
    }
  } });
  items.push(...actions);
  const more = items.length ? h("button.icon-btn", { type: "button", "aria-label": `${title}: more actions` }, icon("ellipsis")) : null;
  if (more) more.addEventListener("click", () => menu(more, items, { label: `${title} actions` }));
  const helpBtn = help ? h("button.icon-btn.help-btn", { type: "button", "aria-label": `Help: ${title}` }, icon("circle-question-mark")) : null;
  if (helpBtn) tooltip(helpBtn, help, "top");
  const el = h("section.card", { "aria-label": title, id: id || null },
    h("header.card-head",
      chevron,
      h("div.card-titles", h("h3.card-title", title), subtitle ? h("div.card-sub", subtitle) : null),
      h("div.card-tools", helpBtn, more)),
    content);
  const setCollapsed = (c) => {
    el.classList.toggle("collapsed", c);
    if (chevron) { chevron.setAttribute("aria-expanded", String(!c)); chevron.setAttribute("aria-label", `${c ? "Expand" : "Collapse"} ${title}`); }
    content.hidden = c;
  };
  if (chevron) chevron.addEventListener("click", () => setCollapsed(!el.classList.contains("collapsed")));
  setCollapsed(collapsed);
  el.setCollapsed = setCollapsed;
  return el;
}
