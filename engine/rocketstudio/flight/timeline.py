"""FLT-19 (T23): the flight's sequence of events as a bar: what happens when, and what the rocket is doing between.

`build(values)` reads a solved flight's own event list (nothing is computed again, so every time equals the flight's own bit for bit):
  events  [{kind, t_s, label, altitude_agl_m}] in time order; a lift-off without separate ignitions is also the ignition
  phases  [{kind: rail | burn | coast | descent | drogue | main, t0_s, t1_s, label}] end to end from 0 to the landing
  parts   the landings of dropped stages and boosters
"""

from __future__ import annotations

from typing import Any

RENAME = {"launch": "ignition", "drogue": "deployment", "main": "deployment", "intermediate": "deployment"}
SKIP = ("trigger",)


def build(values: dict) -> dict[str, Any]:
    ev = [e for e in values.get("events") or [] if e.get("kind") not in SKIP and e.get("t_s") is not None]
    staged = any(e["kind"] == "ignition" for e in ev)
    out = []
    for e in ev:
        if e["kind"] == "launch" and staged:
            continue
        out.append({"kind": RENAME.get(e["kind"], e["kind"]), "role": e["kind"], "t_s": e["t_s"], "label": e["label"], "altitude_agl_m": e.get("altitude_agl_m")})
    order = {"burnout": 0, "separation": 1, "ignition": 2}
    out.sort(key=lambda e: (e["t_s"], order.get(e["kind"], 3)))
    end = max((e["t_s"] for e in out), default=0.0)
    burns = ([(b["t_ignition_s"], b["t_burnout_s"], b["name"]) for b in values["staging"]["burns"]] if values.get("staging")
             else [(0.0, next((e["t_s"] for e in out if e["kind"] == "burnout"), 0.0), "")])
    apogee = next((e["t_s"] for e in out if e["kind"] == "apogee"), end)
    chutes = [e for e in out if e["kind"] == "deployment"]
    marks = sorted({0.0, end, apogee, *(t for b in burns for t in b[:2]), *(e["t_s"] for e in chutes)})
    phases: list[dict] = []
    for a, b in zip(marks, marks[1:]):
        if b <= a or a >= end:
            continue
        b, mid = min(b, end), 0.5 * (a + min(b, end))
        lit = [x for x in burns if x[0] <= mid < x[1]]
        canopy = [e for e in chutes if e["t_s"] <= mid]
        kind = "burn" if lit else canopy[-1]["role"] if canopy else "coast" if mid < apogee else "descent"
        kind = "main" if kind == "intermediate" else kind
        label = {"burn": "Burn" + (f": {', '.join(x[2] for x in lit)}" if lit and lit[0][2] else ""), "coast": "Coast", "descent": "Falling, no canopy",
                 "drogue": "Under the drogue", "main": "Under the main"}[kind]
        if phases and phases[-1]["label"] == label:
            phases[-1]["t1_s"] = b
        else:
            phases.append({"kind": kind, "t0_s": a, "t1_s": b, "label": label})
    parts = [{"name": p["name"], "t_separation_s": p["t_separation_s"], "t_landing_s": p["landing"]["t_s"], "how": p.get("how")}
             for p in (values.get("staging") or {}).get("parts") or []]
    return {"events": out, "phases": phases, "parts": parts, "t_end_s": end}
