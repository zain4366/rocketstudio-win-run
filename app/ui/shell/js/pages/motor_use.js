// "Use in flight": a motor of the library, or the project's own engine, into the motor configuration that is in use. Motor Library (Browse),
// Hybrid Motor (Drawings) and Liquid Engine (Feed) share it.
import { h, icon } from "../dom.js";
import { setLastAction } from "../shell.js";
import { api } from "../api.js";
import { refresh } from "../project.js";
import { menu } from "../components/overlay.js";
import { toast, toastError } from "../components/toast.js";

/** Puts motor `key` in; with more than one stage in the configuration, asks which one. */
export async function useMotor(key, name, anchor, done = null) {
  let stage = 0;
  try {
    const inp = (await api.get("/v1/motors/configs")).inputs;
    const conf = inp && (inp.configurations.find((x) => x.id === inp.active) || inp.configurations[0]);
    if (conf && conf.stages.length > 1) {
      stage = await new Promise((res) => menu(anchor, conf.stages.map((s, i) => ({ label: `Stage ${i + 1}${s.name ? ` (${s.name})` : ""}`, onSelect: () => res(i) })),
        { label: "Into which stage?" }));
    }
  } catch (_) { stage = 0; }
  try {
    const out = await api.post("/v1/motors/use", { key, stage });
    await refresh();
    if (done) done(out);
    setLastAction(`${name} put into configuration "${out.used.configuration}", stage ${out.used.stage + 1}`);
    toast("success", `${name} is in the motor configuration`, { message: "Solve the configurations to update the flight; Configurations shows stages, clusters and delays" });
  } catch (e) { toastError("Could not use the motor", e); }
}

/** The button of an engine's own page. `why`: what has to happen before it can fly. */
export function useEngineButton({ key, name, id, why = null }) {
  return h("button.btn.small", { type: "button", id, disabled: why ? true : null, title: why || null, onclick: (e) => useMotor(key, name, e.currentTarget) }, icon("rocket"), "Use in flight");
}
