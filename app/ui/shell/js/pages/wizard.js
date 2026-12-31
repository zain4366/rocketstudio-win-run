// New-project wizard (T13; UI_SPEC 5.21, UX-NW1; CERT-07 Simple-mode path start). Opened by New project (top bar,
// Home) and from the Designer's empty state. Six large cards; modules not in this release are shown disabled with the
// reason; each choice lands on a page with its next step highlighted (UX-P4, no dead ends).
import { h, icon } from "../dom.js";
import { modal, confirm } from "../components/modal.js";
import { toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { project, newProject, setMode, refresh } from "../project.js";
import { setLastAction } from "../shell.js";

const CHOICES = [
  { key: "simple", ic: "rocket", title: "Fly a commercial or generic motor (Simple)", text: "A starter rocket you can resize, a motor from the library, stability and apogee at once. Simple mode hides motor design and CFD." },
  { key: "solid", ic: "cylinder", title: "Design a solid motor", text: "Grains, ballistics, burnback and nozzle; then use your motor in a rocket." },
  { key: "hybrid", ic: "blend", title: "Design a hybrid", text: "Nitrous oxide feed, regression law and blowdown." },     // T20
  { key: "liquid", ic: "droplet", title: "Design a liquid engine", text: "Chamber, injector, feed system, cooling and pump cycles, from one target such as thrust." },     // T27
  { key: "ork", ic: "file", title: "Import an OpenRocket file", text: "Read an .ork file: parts, materials, overrides, motor configurations; motors found in your library are linked." },
  { key: "example", ic: "library", title: "Open example", text: "An L1-size sport rocket (55 mm, 38 mm mount) with the generic H motor: stability and apogee ready to explore." },
];

async function fresh(name) {
  if (project.status && project.status.dirty) {
    const ok = await confirm({ title: "Discard unsaved changes?", message: "The current project has unsaved changes. Starting a new project discards them.", confirmLabel: "Discard and start" });
    if (!ok) return false;
  }
  await newProject(name);
  return true;
}

async function go(key) {
  try {
    if (key === "simple") {
      if (!(await fresh("New rocket"))) return;
      await setMode("simple");
      await api.post("/v1/design/new", { kind: "starter" });
      window.__rsNext = { page: "designer", step: "motor" };
      if (location.hash === "#/designer") await refresh(); else location.hash = "#/designer";
      setLastAction("New project: fly a commercial or generic motor (Simple)");
    } else if (key === "solid") {
      if (!(await fresh("New solid motor"))) return;
      await setMode("full");
      location.hash = "#/solid";
      toast("info", "Next step: define the motor", { message: "Pick a propellant and add grain segments on the Define tab, then Solve." });
      setLastAction("New project: design a solid motor");
    } else if (key === "hybrid") {                  // T20 (UX-HY1)
      if (!(await fresh("New hybrid motor"))) return;
      await setMode("full");
      location.hash = "#/hybrid";
      toast("info", "Next step: define the motor", { message: "Pick the feed, the regression law and the grain on the Define tab, then Simulate (or size it from targets)." });
      setLastAction("New project: design a hybrid motor");
    } else if (key === "liquid") {                  // T27 (UX-L1)
      if (!(await fresh("New liquid engine"))) return;
      await setMode("full");
      location.hash = "#/liquid";
      toast("info", "Next step: start from an example engine", { message: "Pick one on the Define tab, or choose propellants, pressure and thrust yourself, then Solve." });
      setLastAction("New project: design a liquid engine");
    } else if (key === "ork") {
      if (!(await fresh("Imported rocket"))) return;
      window.__rsNext = { page: "designer", step: "import" };
      if (location.hash === "#/designer") await refresh(); else location.hash = "#/designer";
      setLastAction("New project: import an OpenRocket .ork file");
    } else if (key === "example") {
      if (!(await fresh("Example: L1 sport rocket"))) return;
      const st = await api.post("/v1/design/new", { kind: "starter" });
      const mount = (st.mounts || [])[0];
      if (mount) await api.post("/v1/design/motor", { mount_id: mount.id, key: "generic:generic-h" });
      location.hash = "#/designer";
      toast("info", "Example opened", { message: "Drag a fin tip in the view or change a size in the editor: margin and apogee follow live." });
      setLastAction("Opened the example rocket");
    }
    await refresh();
  } catch (e) { toastError("The project was not started", e); }
}

export function openWizard() {
  let dlg;
  const cards = CHOICES.map((c) => {
    const b = h("button.nw-card", { type: "button", id: `nw-${c.key}`, "aria-disabled": String(!!c.disabled),
      "aria-describedby": `nw-${c.key}-text`, onclick: () => { if (c.disabled) return; dlg.close(); go(c.key); } },
    icon(c.ic, "ctl"), h("span.nw-title", c.title), h("span.nw-text", { id: `nw-${c.key}-text` }, c.text, c.disabled ? ` Not available yet: ${c.disabled}.` : ""),
    c.disabled ? h("span.nw-why", `Not available yet: ${c.disabled}`) : null);
    b.querySelector("svg").classList.add("nw-ic");
    return b;
  });
  dlg = modal({ title: "New project", label: "New-project wizard", wide: true, body: [h("p.muted", "What do you want to do first? You can add the rest later."),
    h("div.nw-grid", { role: "group", "aria-label": "Ways to start" }, cards)] });
  setTimeout(() => cards[0].focus(), 50);
  return dlg;
}

export const _go = go;          // e2e hook
