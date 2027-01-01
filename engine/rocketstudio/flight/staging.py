"""FLT-05 (T23, ADR-023 decisions 5 and 6): stages, strap-on boosters and air starts.

RocketPy flies one rocket with one motor. A staged flight is therefore a chain of legs, each one RocketPy flight of what is still
attached, started from the last state of the leg before. A leg ends at every ignition and every separation, so nothing changes inside one.

schedule(design, ml_values, config, variant)  when each motor lights and each stage or booster leaves. All of these times depend on the
    motors only, so they are known before the flight:
      ignition    the mount's ignition event (automatic, launch, ejection, burnout, never) + its delay + the configuration's delay.
                  automatic: the lowest stage and the boosters at lift-off; an upper stage at the ejection charge of the stage below, or at
                  its burnout when that motor has none (an electronic air start; said in the warnings)
      separation  the stage's separation event (SEPARATION_EVENTS) + its delay, but never later than the ignition of the stage above: a
                  stage firing into the one below is not modelled
    t = 0 is the first ignition.
Mass, centre of mass and inertia of a leg are rocketstudio.design.massprops' own for the stages still attached, with each motor's
propellant burnt in proportion to its own delivered impulse (`LegMotor`), so mass is conserved exactly across a separation.
Drag is the T12 build-up of the attached stages alone. The flight inputs' own table or constant, when given, is used for every leg.

At a leg's start RocketPy's reference point (the dry centre of mass) moves: the position by the offset along the axis and the velocity by
omega x offset, so every point of the rocket is where it was and as fast as it was (`moved`).

A dropped part flies as a point mass from the separation to the ground with its own recovery devices, or tumbling: Niskanen 2013 (OpenRocket
technical documentation) section 3.5: CdA = 1.42 x one fin's area x an efficiency for the number of fins + 0.56 x the body's profile area,
which gave the terminal speeds of five drop-tested lower stages within 3 to 14 %. Badge ESTIMATE. No separation impulse, no
interference between the parts.

fly_6dof / fly_3dof give what rocketstudio.flight.module.run_6dof / run_3dof give. The 3-DOF is a gravity turn (thrust along the velocity).
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from dataclasses import dataclass, field, replace
from functools import cached_property
from types import SimpleNamespace
from typing import Any

import numpy as np

from .. import plugins
from ..design import model as design_model

SEPARATION_EVENTS = design_model.SEPARATION_EVENTS
EPS_T = 1e-6                       # a jump inside a leg's thrust curve is this wide (s)
NODES_MIN = 60                     # thrust nodes per leg: RocketPy interpolates mass and inertia between them
TUMBLE_CD_FIN, TUMBLE_CD_BODY = 1.42, 0.56
TUMBLE_FIN_FACTOR = {1: 0.50, 2: 1.00, 3: 1.50, 4: 1.41, 5: 1.81, 6: 1.73, 7: 1.90, 8: 1.85}
DROP_BADGE = "ESTIMATE"


# ----------------------------------------------------------------------------- schedule

@dataclass
class Burn:
    """The motors of one mount (all its instances lit together). Masses are of all instances; the curve is their summed thrust."""
    mount_id: str
    designation: str
    assembly: str
    config_stage: int
    curve: np.ndarray                    # [[t from ignition, N], ...]
    prop_kg: float
    case_kg: float
    length_m: float
    diameter_m: float
    fronts: list                         # [(x of the motor's front, y, z)] per motor
    ejection_delay_s: float | None = None
    t_ign: float | None = None
    impulse_total: float = 0.0           # of the whole curve, before a failure cut it
    dead_kg: float = 0.0                 # propellant that will never burn (motor failure)
    case_cg_m: float | None = None       # T32a: centres of mass from the motor's front, of an engine whose parts are known; None: half the length
    prop_cg_m: float | None = None

    @property
    def t_end(self) -> float | None:
        return None if self.t_ign is None else self.t_ign + float(self.curve[-1, 0])

    def impulse(self, t: float) -> float:
        """Impulse delivered by the absolute time t: exact for the piecewise-linear curve."""
        if self.t_ign is None:
            return 0.0
        x, ts, fs = t - self.t_ign, self.curve[:, 0], self.curve[:, 1]
        if x <= ts[0]:
            return 0.0
        k = int(np.searchsorted(ts, x, side="left"))
        k = min(k, len(ts))
        out = float(np.sum(0.5 * (fs[1:k] + fs[:k - 1]) * np.diff(ts[:k])))
        if k < len(ts):
            f = float(np.interp(x, ts, fs))
            out += 0.5 * (f + float(fs[k - 1])) * (x - float(ts[k - 1]))
        return out

    def propellant(self, t: float) -> float:
        """Burnable propellant left at t."""
        i = self.impulse(1e18)
        return self.prop_kg * max(0.0, 1.0 - self.impulse(t) / i) if i > 0 else self.prop_kg


@dataclass
class Assembly:
    id: str
    name: str
    kind: str                            # "stage" or "booster"
    number: int                          # massprops.stage_numbers
    core: int                            # index of its core stage from the top
    count: int = 1
    separation: dict = field(default_factory=dict)
    t_ign: float | None = None
    t_burnout: float | None = None
    t_ejection: float | None = None
    ejection_delay_s: float | None = None
    t_sep: float | None = None
    t_event: float | None = None         # the separation event itself, before "no later than the next ignition"


@dataclass
class Leg:
    t0: float
    t1: float
    attached: list                       # assembly ids


@dataclass
class Plan:
    assemblies: dict
    burns: list
    legs: list
    drops: list                          # [{"t_s", "ids": [assembly ids leaving], "id", "name", "upper_ignition_s"}]
    link: dict
    warnings: list
    places: dict
    design: dict
    variant: Any
    t_shift_s: float = 0.0


def _separation(c: dict, config_id: str | None) -> dict:
    """{event, delay_s} of a stage or booster: the motor configuration's own setting when an imported file has one (separation.by_config)."""
    sep = c.get("separation") or {}
    by = sep.get("by_config")
    return dict(by[config_id]) if config_id and isinstance(by, dict) and isinstance(by.get(config_id), dict) else dict(sep)


def _owners(rocket: dict, config_id: str | None = None) -> tuple[dict, dict]:
    """component id -> id of the stage or booster it belongs to, and {id: Assembly}."""
    from ..design.massprops import stage_numbers
    nums = stage_numbers(rocket)
    own: dict[str, str] = {}
    asm: dict[str, Assembly] = {}

    def go(c, cur, core):
        if c["type"] in ("stage", "booster"):
            cur = c["id"]
            asm[cur] = Assembly(cur, c.get("name") or ("Booster" if c["type"] == "booster" else "Stage"), c["type"], nums[cur], core,
                                int(c.get("instance_count") or 1) if c["type"] == "booster" else 1, _separation(c, config_id))
        own[c["id"]] = cur
        for ch in c.get("children") or []:
            go(ch, cur, core)
    for i, st in enumerate(x for x in rocket["children"] if x["type"] == "stage"):
        go(st, None, i)
    return own, asm


def _mounts(design: dict, ml_values: dict | None, config_id: str | None) -> tuple[dict | None, list]:
    """The configuration and its mounts as rocketstudio.design.mounts.link resolves them: [(design component, configuration mount, stage)]."""
    from ..design.mounts import mount_components
    confs = (ml_values or {}).get("configurations") or []
    if not confs:
        return None, []
    ids = [c["id"] for c in confs]
    cid = config_id if config_id in ids else ((ml_values or {}).get("active") or ids[0])
    conf = next((c for c in confs if c["id"] == cid), None)
    comps = {c["id"]: c for c in mount_components(design)}
    out = []
    for si, st in enumerate((conf or {}).get("stages") or []):
        for m in st.get("mounts") or []:
            name = (m.get("name") or "").strip()
            target = name if name in comps else (next(iter(comps)) if not name and len(comps) == 1 else None)
            if target is not None and m.get("total_mass_kg") is not None and m.get("thrust_curve"):
                out.append((comps[target], m, si + 1))
    return conf, out


def _ignition(comp: dict, m: dict, config_id: str | None) -> tuple[str, float]:
    mm = comp.get("motor_mount") or {}
    ev, dl = mm.get("ignition_event") or "automatic", float(mm.get("ignition_delay_s") or 0.0)
    per = ((mm.get("motors") or {}).get(config_id) or {}) if isinstance(mm.get("motors"), dict) else {}
    if isinstance(per, dict) and isinstance(per.get("ignition"), dict):
        ev, dl = per["ignition"].get("event") or ev, float(per["ignition"].get("delay_s") or 0.0)
    return ev, dl + float(m.get("ignition_delay_s") or 0.0)


def needed(design: dict, ml_values: dict | None, config_id: str | None) -> bool:
    """True when the flight has more than one leg: motors in more than one stage, a motor lit after lift-off, a booster, or a stage that
    leaves on its own event. Everything else takes T15's path unchanged (verify_T23 Z1)."""
    conf, rows = _mounts(design, ml_values, config_id)
    if not rows:
        return False
    own, asm = _owners(design["rocket"], (conf or {}).get("id"))
    used = {own.get(c["id"]) for c, _, _ in rows}
    if any(asm[a].kind == "booster" for a in used if a in asm) or any(a.kind == "booster" for a in asm.values()):
        return True
    if len(used) > 1 or any(si > 1 for _, _, si in rows):
        return True
    if any(_ignition(c, m, (conf or {}).get("id"))[1] > 0 for c, m, _ in rows):
        return True
    cores = [a for a in asm.values() if a.kind == "stage"]
    return any(a.core > 0 and a.id in used and (a.separation.get("event") or "upperignition") in ("burnout", "ejection") for a in cores)


def schedule(design: dict, ml_values: dict | None, config_id: str | None, variant: Any = None) -> Plan:
    from ..design import mounts
    from . import project_adapter as pa
    var = variant or pa.Variant()
    warns: list[str] = []
    ml = copy.deepcopy(ml_values) if ml_values else None
    if ml and config_id:
        if any(c.get("id") == config_id for c in ml.get("configurations") or []):
            ml["active"] = config_id
        else:
            warns.append(f"motor configuration {config_id!r} not found: the active one is flown")
    link = mounts.link(design, ml) if ml else {"motors": {}}
    warns += [w for w in link.get("warnings") or [] if "upper stages are carried as mass only" not in w and "ignition delay is not flown" not in w]
    conf, rows = _mounts(design, ml, None)
    if not rows:
        raise pa.AdapterError("NO_MOTOR", "the rocket has no motor to fly", "a flight needs the thrust and masses of a motor configuration",
                              "choose a motor: select the motor mount in the Rocket Designer, then Choose motor", "motor_library")
    places, rocket = pa.placements(design)
    own, asm = _owners(rocket, (conf or {}).get("id"))
    burns: list[Burn] = []
    events: dict[int, tuple[str, float]] = {}
    for comp, m, si in rows:
        mid, mot = comp["id"], link["motors"][comp["id"]]
        pl, L = places[mid], float(mot["length_m"])
        over = float((comp.get("motor_mount") or {}).get("overhang_m") or 0.0)
        curve = [(float(t), float(f)) for t, f in m["thrust_curve"]]
        if curve[0][0] > 0.0:
            curve.insert(0, (0.0, 0.0))
        curve = pa.dispersed_thrust(curve, var)
        if plugins.active() is not None:                                     # T25 (FLT-16)
            curve = plugins.active().thrust(curve)
        c = np.array(curve, float)
        n = len(pl.instances)
        ej = m.get("ejection_delay")
        b = Burn(mid, m.get("designation") or m.get("class_designation") or "motor", own[mid], si, c,
                 n * max(float(mot["launch_mass_kg"]) - float(mot["burnout_mass_kg"]), 0.0), n * float(mot["burnout_mass_kg"]), L,
                 float(mot.get("diameter_m") or 0.0), [(float(x) + float(pl.length) + over - L, float(y), float(z)) for x, y, z, _ in pl.instances],
                 float(ej) if isinstance(ej, (int, float)) and not isinstance(ej, bool) else None)
        b.impulse_total = float(np.sum(0.5 * (c[1:, 1] + c[:-1, 1]) * np.diff(c[:, 0])))
        if mot["launch_cg_m"] != L / 2 or mot["burnout_cg_m"] != L / 2:
            b.case_cg_m, b.prop_cg_m = pa.motor_centres(mot)
        events[id(b)] = _ignition(comp, m, (conf or {}).get("id"))
        burns.append(b)

    # ---------------------------------------------------------------- ignition, from the bottom up
    cores = sorted((a for a in asm.values() if a.kind == "stage"), key=lambda a: a.core)
    by = {a: [b for b in burns if b.assembly == a] for a in asm}

    def summary(bs: list) -> tuple:
        lit = [b for b in bs if b.t_ign is not None]
        if not lit:
            return None, None, None, None
        ejs = [(b.t_end + b.ejection_delay_s, b.ejection_delay_s) for b in lit if b.ejection_delay_s is not None]
        te, de = min(ejs) if ejs else (None, None)
        return min(b.t_ign for b in lit), max(b.t_end for b in lit), te, de

    def light(b: Burn, below: tuple | None, first: bool) -> None:
        ev, dl = events[id(b)]
        if ev == "never":
            return
        if first or ev == "launch":
            if ev in ("burnout", "ejection") and below is None:
                warns.append(f"{b.designation}: there is no motor below it to light it at its {ev}; it is lit at lift-off")
            elif ev in ("burnout", "ejection"):
                pass
            b.t_ign = dl
            if ev not in ("burnout", "ejection") or below is None:
                return
        if below is None or below[0] is None:
            b.t_ign = None
            return
        _, t_bo, t_ej, _ = below
        if ev == "burnout":
            b.t_ign = t_bo + dl
        elif t_ej is not None:
            b.t_ign = t_ej + dl
        elif ev == "ejection":
            b.t_ign = None
            warns.append(f"{b.designation}: set to light at the ejection charge of the stage below, but that motor has none; it never lights")
        else:
            b.t_ign = t_bo + dl
            warns.append(f"{b.designation}: the stage below has no ejection charge; it is lit at that stage's burnout (an electronic air start)")

    lowest = cores[-1].core if cores else 0
    below: tuple | None = None
    for c in reversed(cores):
        bottom = c.core == lowest or below is None
        prev: tuple | None = None
        for si in sorted({b.config_stage for b in by[c.id]}):
            group = [b for b in by[c.id] if b.config_stage == si]
            first = bottom and prev is None
            for b in group:                            # a later configuration stage in the same design stage is lit by the earlier one
                light(b, prev if prev is not None else below, first)
            s = summary(group)
            prev = s if s[0] is not None else prev
        for bo in (a for a in asm.values() if a.kind == "booster" and a.core == c.core):
            for b in by[bo.id]:
                light(b, below if below is not None else summary(by[c.id]), events[id(b)][0] in ("automatic", "launch"))
        s = summary(by[c.id])
        below = s if s[0] is not None else below
    lit = [b for b in burns if b.t_ign is not None]
    if not lit:
        raise pa.AdapterError("NO_IGNITION", "no motor of this configuration ever lights", "every mount is set to never light, or waits for one that does not",
                              "set the ignition event of the lowest stage to automatic or launch", "motor_mount.ignition_event")
    shift = min(b.t_ign for b in lit)
    for b in lit:
        b.t_ign -= shift
    if shift > 0:
        warns.append(f"the first motor lights {shift:g} s after the launch signal: times are counted from that ignition")
    for b in burns:
        if b.t_ign is None:
            warns.append(f"{b.designation} never lights: it is carried as mass")
    for a in asm.values():
        a.t_ign, a.t_burnout, a.t_ejection, a.ejection_delay_s = summary(by[a.id])

    # ---------------------------------------------------------------- separation
    def event_time(a: Assembly, upper: float | None) -> float | None:
        ev, dl = a.separation.get("event") or "upperignition", float(a.separation.get("delay_s") or 0.0)
        if ev not in SEPARATION_EVENTS:
            warns.append(f"{a.name}: separation event {ev!r} is not modelled; it separates at the ignition of the stage above")
            ev = "upperignition"
        if ev == "never":
            return None
        t = {"upperignition": upper, "ignition": a.t_ign, "burnout": a.t_burnout, "ejection": a.t_ejection, "launch": 0.0}[ev]
        if ev == "ejection" and t is None and a.t_burnout is not None:
            warns.append(f"{a.name}: set to separate at its ejection charge, but its motor has none; it separates at burnout")
            t = a.t_burnout
        return None if t is None else t + dl

    drops: list[dict] = []
    for a in asm.values():
        if a.kind == "stage":
            if a.core == 0:
                continue
            upper = next((c.t_ign for c in reversed(cores[:a.core]) if c.t_ign is not None), None)
            a.t_event = t = event_time(a, upper)
            if upper is not None and (t is None or t > upper + 1e-12):
                if (a.separation.get("event") or "upperignition") != "upperignition" or float(a.separation.get("delay_s") or 0.0) > 0:
                    warns.append(f"{a.name}: it would still be attached when the stage above lights; it separates at that ignition (t = {upper:.2f} s)")
                t = upper
        else:
            core = cores[a.core]
            up = core.t_ign if core.t_ign is not None and a.t_ign is not None and core.t_ign > a.t_ign else a.t_burnout
            a.t_event = t = event_time(a, up)
            upper = None
        if t is not None and t <= 0.0:
            raise pa.AdapterError("SEPARATES_AT_LAUNCH", f"{a.name} separates at lift-off", "it would stay on the pad",
                                  "choose a later separation event (burnout, or the ignition of the stage above)", "separation.event")
        if t is not None and a.t_burnout is not None and t < a.t_burnout - 1e-9:
            warns.append(f"{a.name}: it separates before its motor burns out; the propellant left goes with it")
        a.t_sep = t
    gone: set[str] = set()
    for t in sorted({a.t_sep for a in asm.values() if a.t_sep is not None}):
        cut = min((a.core for a in asm.values() if a.kind == "stage" and a.t_sep == t and a.id not in gone), default=None)
        if cut is not None:                            # this stage and everything still attached below or on it
            ids = [a.id for a in asm.values() if a.id not in gone and a.core >= cut]
            low = cores[cut]
            up = next((c.t_ign for c in reversed(cores[:cut]) if c.t_ign is not None), None)
            drops.append({"t_s": t, "ids": ids, "id": low.id, "name": low.name, "upper_ignition_s": up, "count": 1})
            gone |= set(ids)
        for a in [a for a in asm.values() if a.kind == "booster" and a.t_sep == t and a.id not in gone]:
            drops.append({"t_s": t, "ids": [a.id], "id": a.id, "name": a.name, "upper_ignition_s": None, "count": a.count})
            gone.add(a.id)

    # ---------------------------------------------------------------- a failure cuts the motor that is burning (FLT-17)
    if var.motor_fail_t_s is not None:
        tf = float(var.motor_fail_t_s)
        for b in lit:
            if b.t_ign < tf < b.t_end:
                x, ts, fs = tf - b.t_ign, b.curve[:, 0], b.curve[:, 1]
                keep = b.curve[ts < x]
                b.curve = np.vstack([keep, [[x, float(np.interp(x, ts, fs))], [x + 1e-3, 0.0]]])
                burnt = b.prop_kg * b.impulse(1e18) / b.impulse_total
                b.dead_kg, b.prop_kg = b.prop_kg - burnt, burnt

    if drops and (rocket.get("overrides") or {}).get("mass_kg") is not None and rocket["overrides"].get("mass_subtree"):
        warns.append("the mass of the whole rocket is overridden: a stage that leaves takes only its motors with it")

    marks = sorted({0.0} | {b.t_ign for b in lit} | {d["t_s"] for d in drops})
    legs, attached = [], [a for a in asm]
    for k, t in enumerate(marks):
        out = {i for d in drops if d["t_s"] == t for i in d["ids"]}
        attached = [a for a in attached if a not in out]
        legs.append(Leg(t, marks[k + 1] if k + 1 < len(marks) else math.inf, list(attached)))
    return Plan(asm, burns, legs, drops, link, list(dict.fromkeys(warns)), places, design, var, shift)


# ----------------------------------------------------------------------------- one leg's rocket

def _cylinder(m: float, L: float, D: float, front, cg: float | None = None) -> Any:
    """massprops' motor model: a solid cylinder, its centre of mass at half its length (or at `cg` from its front)."""
    from ..design.massprops import axisym
    r = D / 2.0
    return axisym(m, L / 2.0 if cg is None else cg, m * r * r / 2.0, m * (3 * r * r + L * L) / 12.0, front)


def _bodies(bs: list, masses: Any) -> Any:
    """The motors as one body; `masses(burn)` is (case, propellant that will not burn, propellant) of all its instances."""
    from ..design.massprops import Rigid
    tot = Rigid()
    for b in bs:
        case, dead, prop = masses(b)
        n = max(1, len(b.fronts))
        for m, cg in [((case + dead + prop) / n, None)] if b.case_cg_m is None else [(case / n, b.case_cg_m), ((dead + prop) / n, b.prop_cg_m)]:
            if m > 0:
                for fr in b.fronts:
                    tot = tot + _cylinder(m, b.length_m, b.diameter_m, fr, cg)
    return tot


def _leg_nodes(burning: list, t0: float, t1: float) -> np.ndarray:
    ts = {t0}
    end = min(t1, max(b.t_end for b in burning))
    for b in burning:
        ts |= {b.t_ign + float(x) for x in b.curve[:, 0]}
        if b.t_ign > t0 and b.curve[0, 1] > 0:
            ts.add(b.t_ign - EPS_T)
        if b.t_end < end and b.curve[-1, 1] > 0:
            ts.add(b.t_end + EPS_T)
    ts = sorted(t for t in ts | {end} if t0 <= t <= end)
    gap = (end - t0) / NODES_MIN
    out = [ts[0]]
    for t in ts[1:]:
        if t - out[-1] < 1e-9:                          # two curves with a node at the same time
            continue
        n = int(math.ceil((t - out[-1]) / gap - 1e-9)) if gap > 0 else 1
        out += [out[-1] + (t - out[-1]) * k / n for k in range(1, n)] + [t]
    if out[-1] != end:
        out[-1] = end
    return np.array(out)


def _thrust(b: Burn, t: np.ndarray) -> np.ndarray:
    return np.interp(np.asarray(t) - b.t_ign, b.curve[:, 0], b.curve[:, 1], left=0.0, right=0.0)


def leg_model(plan: Plan, k: int, aero_values: dict) -> SimpleNamespace:
    """Everything project_adapter.build needs for leg k (its `phase` argument)."""
    from ..design import massprops as mpr
    leg = plan.legs[k]
    act = {plan.assemblies[a].number for a in leg.attached}
    st = _structure(plan, act)
    on = [b for b in plan.burns if b.assembly in leg.attached]
    burning = [b for b in on if b.t_ign is not None and b.t_ign < leg.t1 - 1e-12 and b.t_end > leg.t0 + 1e-12 and b.prop_kg > 0]
    still = [b for b in on if b not in burning]
    dry = _bodies(on, lambda b: (b.case_kg, b.dead_kg, 0.0)) + _bodies(still, lambda b: (0.0, 0.0, b.propellant(leg.t0)))
    t1 = min(leg.t1, max((b.t_end for b in burning), default=leg.t0))
    prop0, prop1 = _bodies(burning, lambda b: (0.0, 0.0, b.propellant(leg.t0))), _bodies(burning, lambda b: (0.0, 0.0, b.propellant(t1)))
    top = leg.attached[0] if leg.attached else None
    top = next((a for a in leg.attached if plan.assemblies[a].kind == "stage" and plan.assemblies[a].core == 0), top)
    src = plan.assemblies[top]
    if src.t_burnout is None:                           # no motor of its own: the stage below it carries the ejection charge
        src = next((c for c in sorted((plan.assemblies[a] for a in plan.assemblies if plan.assemblies[a].kind == "stage"), key=lambda a: a.core)
                    if c.t_burnout is not None), src)
    lower = next((d["t_s"] for d in plan.drops if any(plan.assemblies[i].core == 1 and plan.assemblies[i].kind == "stage" for i in d["ids"])), None)
    off = mpr.inactive_ids(plan.design["rocket"], act)
    ids = {c["id"] for c, _ in _walk(plan.design["rocket"])} - off
    return SimpleNamespace(
        index=k, t0=leg.t0, t1=leg.t1, last=k == len(plan.legs) - 1, off=off, ids=ids, active=act,
        link={**plan.link, "motors": plan.link["motors"]},
        mp={"structure": mpr.tensor_report(st), "launch": mpr.tensor_report(st + dry + prop0), "burnout": mpr.tensor_report(st + dry + prop1),
            "motors": [{"mount_id": b.mount_id, "count": len(b.fronts)} for b in on]},
        aero=_aero(plan, act, [b.mount_id for b in burning], aero_values), motor=lambda: leg_motor(plan, leg, on, burning, dry, prop0),
        motor_info=lambda x_noz: {
            "nozzle_x_m": x_noz, "length_m": max((b.length_m for b in on), default=0.0), "diameter_m": max((b.diameter_m for b in on), default=0.0),
            "launch_mass_kg": dry.m + prop0.m, "burnout_mass_kg": dry.m + prop1.m, "propellant_kg": prop0.m - prop1.m, "burn_time_s": t1,
            "count": sum(len(b.fronts) for b in on), "model": "one leg of a staged flight: each motor a solid cylinder, CG at " + ("the centre of mass of its parts" if any(b.case_cg_m is not None for b in on) else "L/2")},
        burnout_s=src.t_burnout if src.t_burnout is not None else 0.0, ejection_delay_s=src.ejection_delay_s, ejection_s=src.t_ejection,
        lower_separation_s=lower)


def _walk(rocket: dict):
    from ..design.model import walk
    return walk(rocket)


def _structure(plan: Plan, act: set) -> Any:
    from ..design import massprops as mpr
    return mpr.structure(copy.deepcopy(plan.design), sorted(act))["body"]


_AERO: dict[str, dict] = {}


def _aero(plan: Plan, act: set, lit: list, aero_values: dict) -> dict:
    """The T12 drag tables of the attached stages, in the shape of the aero module's result (cached: Monte Carlo asks for the same ones)."""
    from ..aero import drag as dg
    from ..aero import geometry as geo
    from ..aero import stability as stb
    from ..aero.module import MACH_GRID
    alt = float((aero_values.get("condition") or {}).get("altitude_m") or 0.0)
    motors = {m: plan.link["motors"][m] for m in lit}
    key = hashlib.sha256(json.dumps([plan.design, sorted(act), sorted(lit), motors, alt], sort_keys=True, default=str).encode()).hexdigest()
    got = _AERO.get(key)
    if got is None:
        m = geo.build(plan.design, sorted(act))
        air = dg.isa(alt)
        areas = stb.motor_base_areas(plan.design, m, motors) if motors else {}
        off = dg.curve(m, MACH_GRID, air)
        got = {"drag": {"power_off": off, "power_on": dg.curve(m, MACH_GRID, air, True, areas) if areas else dict(off, power_on=True)},
               "ref_area_m2": m.ref_area, "ref_length_m": m.ref_length}
        if len(_AERO) > 64:
            _AERO.clear()
        _AERO[key] = got
    return {**aero_values, **got}


_LEG_MOTOR: dict[str, Any] = {}


def _leg_motor_class() -> Any:
    """GenericMotor whose exhaust velocity and whose propellant's mass, centre of mass and inertia come from our own sums, at the thrust
    curve's nodes."""
    if "cls" in _LEG_MOTOR:
        return _LEG_MOTOR["cls"]
    from rocketpy import Function, GenericMotor

    def table(self, name):
        return Function(np.column_stack([self.leg_t, self.leg_tab[name]]), "Time (s)", name, "linear", "constant")

    class LegMotor(GenericMotor):
        def __init__(self, leg_t, leg_tab, **kw):
            self.leg_t, self.leg_tab = np.asarray(leg_t, float), leg_tab
            super().__init__(**kw)

        exhaust_velocity = cached_property(lambda self: table(self, "ve"))
        propellant_mass = cached_property(lambda self: table(self, "mp"))
        center_of_propellant_mass = cached_property(lambda self: table(self, "cg"))
        propellant_I_11 = cached_property(lambda self: table(self, "i11"))
        propellant_I_22 = cached_property(lambda self: table(self, "i22"))
        propellant_I_33 = cached_property(lambda self: table(self, "i33"))
    for n in ("exhaust_velocity", "propellant_mass", "center_of_propellant_mass", "propellant_I_11", "propellant_I_22", "propellant_I_33"):
        LegMotor.__dict__[n].__set_name__(LegMotor, n)
    _LEG_MOTOR["cls"] = LegMotor
    return LegMotor


def leg_motor(plan: Plan, leg: Leg, on: list, burning: list, dry: Any, prop0: Any) -> tuple[Any, float]:
    """(motor, x of its nozzle): all motors attached in this leg as one RocketPy motor on the axis."""
    pool = burning or on
    x_noz = max((fr[0] + b.length_m for b in pool for fr in b.fronts), default=float(dry.c[0]))
    r_noz = max((b.diameter_m for b in pool), default=0.02) / 2.0
    if burning:
        t = _leg_nodes(burning, leg.t0, leg.t1)
        f = np.sum([_thrust(b, t) for b in burning], axis=0)
        per = [b.prop_kg / b.impulse(1e18) for b in burning]                          # kg per N s of each motor
        mdot = np.sum([_thrust(b, t) * p for b, p in zip(burning, per)], axis=0)
        mean = sum(b.impulse(1e18) for b in burning) / sum(b.prop_kg for b in burning)
        ve = np.where(mdot > 0, f / np.where(mdot > 0, mdot, 1.0), mean)
        mp, cg, i11, i22, i33 = [], [], [], [], []
        last = float(prop0.c[0])
        for x in t:
            p = _bodies(burning, lambda b: (0.0, 0.0, b.propellant(float(x))))
            last = float(p.c[0]) if p.m > 1e-12 else last
            mp.append(p.m), cg.append(x_noz - last)
            i11.append(float(p.I[1, 1])), i22.append(float(p.I[2, 2])), i33.append(float(p.I[0, 0]))
        thrust, m0 = np.column_stack([t, f]), prop0.m
    else:                                               # a coasting leg: a motor that is over before the leg starts
        t = np.array([leg.t0 - 2e-3, leg.t0 - 1e-3])
        thrust, m0 = np.column_stack([t, [0.0, 0.0]]), 1e-12
        ve, mp, cg = [1000.0, 1000.0], [1e-12, 1e-12], [x_noz - float(dry.c[0])] * 2
        i11 = i22 = i33 = [0.0, 0.0]
    L = max((b.length_m for b in pool), default=0.1)
    motor = _leg_motor_class()(
        t, {"ve": ve, "mp": mp, "cg": cg, "i11": i11, "i22": i22, "i33": i33}, thrust_source=thrust, burn_time=(float(t[0]), float(t[-1])), chamber_radius=r_noz,
        chamber_height=L, chamber_position=L / 2.0, propellant_initial_mass=m0, nozzle_radius=r_noz, dry_mass=dry.m,
        dry_inertia=(float(dry.I[1, 1]), float(dry.I[2, 2]), float(dry.I[0, 0])), center_of_dry_mass_position=x_noz - float(dry.c[0]), nozzle_position=0,
        interpolation_method="linear", coordinate_system_orientation="nozzle_to_combustion_chamber")
    return motor, x_noz


def smooth_ends(rocket: Any, m: Any) -> None:
    """RocketPy takes the second derivative of the centre of mass from three points 1 us apart. A leg starts and ends exactly where the
    propellant starts or stops moving it, a corner of the table: that second difference is then up to 1e6 times the change of slope for
    1 us (40 000 m/s2 on a 0.4 kg rocket, though only some 0.03 m/s of speed). The table therefore runs on in a straight line for 1 ms
    past the leg's start, and past its end when a motor is still burning there."""
    from rocketpy import Function
    t = np.asarray(rocket.motor.leg_t, float)
    if t[-1] <= m.t0:                                   # a coasting leg: the centre of mass does not move
        return
    f = rocket.com_to_cdm_function
    v = np.array([float(f.get_value_opt(float(x))) for x in t])
    d = 1e-3
    t1, v1 = [t[0] - d, *t], [v[0] - (v[1] - v[0]) / (t[1] - t[0]) * d, *v]
    if t[-1] >= m.t1 - 1e-12:
        t1, v1 = [*t1, t[-1] + d], [*v1, v[-1] + (v[-1] - v[-2]) / (t[-1] - t[-2]) * d]
    rocket.com_to_cdm_function = Function(np.column_stack([t1, v1]), "Time (s)", "Z Coordinate COM to CDM (m)", "linear", "constant")


# ----------------------------------------------------------------------------- moving the reference point

def _rot(q) -> np.ndarray:
    """Body to inertial rotation of RocketPy's attitude quaternion (Matrix.transformation)."""
    a, b, c, d = (float(x) for x in q)
    return np.array([[1 - 2 * (c * c + d * d), 2 * (b * c - a * d), 2 * (b * d + a * c)], [2 * (b * c + a * d), 1 - 2 * (b * b + d * d), 2 * (c * d - a * b)],
                     [2 * (b * d - a * c), 2 * (c * d + a * b), 1 - 2 * (b * b + c * c)]])


def point(y, x_ref: float, x: float) -> tuple[np.ndarray, np.ndarray]:
    """Position and velocity of the rocket's point at x (from the nose tip, on the axis) from a state y = [x, y, z, vx, vy, vz, e0..e3, w1..w3]
    of its point at x_ref."""
    R, d = _rot(y[6:10]), np.array([0.0, 0.0, x_ref - x])
    return np.asarray(y[0:3], float) + R @ d, np.asarray(y[3:6], float) + R @ np.cross(np.asarray(y[10:13], float), d)


def moved(y, x_old: float, x_new: float) -> list:
    p, v = point(y, x_old, x_new)
    return [*map(float, p), *map(float, v), *map(float, y[6:13])]


# ----------------------------------------------------------------------------- dropped parts

def _around(plan: Plan, drop: dict) -> tuple[set, set]:
    """The stage numbers attached just before and just after this drop (drops at one time leave one after the other)."""
    left = {a.number: a.id for a in plan.assemblies.values()}
    for d in plan.drops:
        after = {n: i for n, i in left.items() if i not in d["ids"]}
        if d is drop:
            return set(left), set(after)
        left = after
    raise KeyError(drop["id"])


def tumbling_cda(plan: Plan, drop: dict) -> float:
    """Niskanen 2013 eq. 3.99 on the parts that leave (all instances of a booster together)."""
    from ..aero import geometry as geo
    own, _ = _owners(plan.design["rocket"])
    m = geo.build(plan.design, sorted(_around(plan, drop)[0]))
    mine = lambda x: own.get(x.id) in drop["ids"]  # noqa: E731
    a = sum(TUMBLE_CD_BODY * b.planform_area * max(1, len(b.instances)) for b in m.bodies if mine(b))
    for f in (f for f in m.fins if mine(f)):
        a += TUMBLE_CD_FIN * f.area * TUMBLE_FIN_FACTOR.get(int(f.fin_count), TUMBLE_FIN_FACTOR[8]) * max(1, int(f.sets))
    for t in (t for t in m.tube_fins if mine(t)):
        a += TUMBLE_CD_BODY * 2.0 * t.outer_radius * t.length * len(t.instances)
    return max(float(a), 1e-6)


def _part_devices(plan: Plan, ids: list, cfg_id: str | None, var: Any) -> list[dict]:
    """The recovery devices inside a dropped part, each with the absolute time or the altitude it opens at."""
    from ..recovery.module import devices_of
    from . import project_adapter as pa
    own, _ = _owners(plan.design["rocket"])
    out = []
    for d in devices_of(plan.design, cfg_id, None):
        a = plan.assemblies.get(own.get(d["id"]))
        if a is None or a.id not in ids or (var.devices is not None and d["id"] not in var.devices):
            continue
        d = pa.dispersed_device(d, var)
        ev, dl = var.retrigger.get(d["id"], d["event"]), float(d["delay_s"])
        t = None
        if var.deploy_all_at_s is not None:
            ev, t = "timer", float(var.deploy_all_at_s)
        elif ev == "ejection":
            t = None if a.t_ejection is None else a.t_ejection + dl
            if t is None:
                continue
        elif ev == "launch":
            t = dl
        elif ev == "lowerstageseparation":
            low = next((x["t_s"] for x in plan.drops if any(plan.assemblies[i].kind == "stage" and plan.assemblies[i].core == a.core + 1 for i in x["ids"])), None)
            if low is None:
                continue
            t = low + dl
        elif ev == "never":
            continue
        out.append({**d, "event": ev, "t_open_s": t})
    return out


def fall(start: dict, mass_kg: float, cda_m2: float, devices: list[dict], prof: Any, elev: float, t_max_s: float = 7200.0) -> dict:
    """A dropped part from its separation to the ground: rocketstudio.recovery.events' point mass and RK4, 10 ms for 3 s after the start and
    after each deployment, then 50 ms; apogee, altitudes and the ground located by bisection."""
    from ..recovery import events as rev
    sysm = rev._Sys(float(mass_kg), prof, lambda mach: cda_m2)
    s = (*map(float, start["p"]), *map(float, start["v"]), 0.0, 0.0, 0.0)
    t = last = float(start["t_s"])
    t_end = t + t_max_s
    tr = {"t_s": [t], "x_m": [s[0]], "y_m": [s[1]], "z_agl_m": [s[2] - elev], "vz_m_s": [s[5]]}
    waiting = [dict(d) for d in devices]
    opened: list[dict] = []
    ap = (t, s[2]) if s[5] <= 0 else None
    done = False
    while t < t_end and not done:
        for d in list(waiting):
            if d["event"] in ("apogee", "accelerometer") and ap is not None and d["t_open_s"] is None:
                d["t_open_s"] = ap[0] + float(d["delay_s"])
            if d["t_open_s"] is not None and d["t_open_s"] <= t + 1e-9:
                info = sysm.state_info(s)
                opened.append({"id": d["id"], "name": d["name"], "kind": d["kind"], "t_s": t, "altitude_agl_m": s[2] - elev, "speed_m_s": info["speed_m_s"]})
                sysm.cda_open += float(d["cda_m2"])
                waiting.remove(d)
                last = t
        h = rev.DT_FINE if t - last < rev.FINE_AFTER_S else rev.DT_CANOPY
        nxt = min((d["t_open_s"] for d in waiting if d["t_open_s"] is not None), default=math.inf)
        h = min(h, max(nxt - t, 1e-9))
        s1 = sysm.rk4(s, h)
        hits = []
        if s1[2] <= elev:
            hits.append((lambda q: q[2] - elev, "ground", None))
        if ap is None and s1[5] <= 0:
            hits.append((lambda q: q[5], "apogee", None))
        for d in waiting:
            if d["event"] == "altitude" and d["t_open_s"] is None and s[2] - elev > float(d["altitude_m"]) >= s1[2] - elev and s1[5] < 0:
                hits.append(((lambda z: lambda q: q[2] - z)(elev + float(d["altitude_m"])), "altitude", d))
        if hits:
            fr, kind, d = min(((rev._bisect(sysm, s, h, f) if f(s) > 0 else 0.0, k, x) for f, k, x in hits), key=lambda r: r[0])
            h *= fr
            s1 = sysm.rk4(s, h)
            if kind == "ground":
                done = True
            elif kind == "apogee":
                ap = (t + h, s1[2])
            else:
                d["t_open_s"] = t + h + float(d["delay_s"])
        t, s = t + h, s1
        if done or t - tr["t_s"][-1] >= 0.1 - 1e-9:
            for k, v in (("t_s", t), ("x_m", s[0]), ("y_m", s[1]), ("z_agl_m", s[2] - elev), ("vz_m_s", s[5])):
                tr[k].append(v)
    info = sysm.state_info(s)
    return {"track": tr, "deployments": opened, "landed": done, "apogee_agl_m": (ap[1] if ap else s[2]) - elev, "apogee_t_s": ap[0] if ap else t,
            "landing": {"t_s": t, "x_m": s[0], "y_m": s[1], "distance_m": math.hypot(s[0], s[1]), "bearing_deg": math.degrees(math.atan2(s[0], s[1])) % 360.0,
                        "speed_m_s": info["speed_m_s"], "vertical_m_s": -s[5]}, "end_height_m": s[2] - elev}


def _share(plan: Plan, act: set) -> float:
    """The part of the structure's mass that these stages hold (Monte Carlo's mass change is shared in proportion)."""
    full = _structure(plan, {a.number for a in plan.assemblies.values()}).m
    return _structure(plan, act).m / full if full > 0 else 0.0


def dropped_body(plan: Plan, drop: dict) -> Any:
    """The rigid body that leaves at a separation (all instances of a booster together): the structure before less the structure after, so
    that mass, centre of mass and inertia add up exactly whatever is overridden in the design, and its motors."""
    from ..design.massprops import Rigid
    before, after = _around(plan, drop)
    a, b = _structure(plan, before), _structure(plan, after) if after else Rigid()
    m = float(a.m - b.m)
    if m > 1e-12:
        off = lambda k, c: k * (float(c @ c) * np.eye(3) - np.outer(c, c))  # noqa: E731
        ca, cb = np.asarray(a.c, float), np.asarray(b.c, float)
        c = (a.m * ca - b.m * cb) / m
        st = Rigid(m, c, np.asarray(a.I) + off(a.m, ca) - np.asarray(b.I) - off(b.m, cb) - off(m, c))
        add = float(plan.variant.structure_mass_add_kg)
        if add != 0.0:
            k = 1.0 + add * (_share(plan, before) - (_share(plan, after) if after else 0.0)) / m
            st = Rigid(m * k, c, st.I * k)
    else:
        st = Rigid()
    bs = [x for x in plan.burns if x.assembly in drop["ids"]]
    return st + _bodies(bs, lambda x: (x.case_kg, x.dead_kg, x.propellant(drop["t_s"])))


def _drop_part(plan: Plan, drop: dict, y, x_ref: float, prof: Any, elev: float, cfg_id: str | None) -> dict:
    body = dropped_body(plan, drop)
    n = max(1, int(drop["count"]))
    p, v = point(y, x_ref, float(body.c[0]))
    cda = tumbling_cda(plan, drop) / n
    devs = _part_devices(plan, drop["ids"], cfg_id, plan.variant)
    f = fall({"t_s": drop["t_s"], "p": p, "v": v}, body.m / n, cda, devs, prof, elev)
    return {"id": drop["id"], "name": drop["name"], "count": n, "mass_kg": body.m / n, "t_separation_s": drop["t_s"], "tumbling_cda_m2": cda,
            "badge": DROP_BADGE, "how": "recovery device" if f["deployments"] else "tumbling", **f}


# ----------------------------------------------------------------------------- the chain of 6-DOF legs

class StagedFlight:
    """The legs of a staged flight behind the names rocketstudio.flight.module reads from one RocketPy Flight."""

    def __init__(self, plan: Plan, legs: list, prof: Any, elev: float, cfg_id: str | None):
        self.plan, self.legs, self._prof, self._elev, self._cfg = plan, legs, prof, elev, cfg_id
        first, last = legs[0][0], legs[-1][0]
        self.out_of_rail_time, self.out_of_rail_velocity = float(first.out_of_rail_time), float(first.out_of_rail_velocity)
        self.t_initial, self.t_final = 0.0, float(last.t_final)
        self.x_impact, self.y_impact, self.impact_velocity = last.x_impact, last.y_impact, last.impact_velocity
        self.parachute_events = [e for fl, _, _ in legs for e in getattr(fl, "parachute_events", []) or []]
        tops = [fl for fl, _, _ in legs if len(np.atleast_1d(fl.apogee_state)) > 1 and float(fl.solution[0][6]) >= 0.0]
        top = max(tops, key=lambda f: float(f.apogee)) if tops else last
        self.apogee, self.apogee_time = float(top.apogee), float(top.apogee_time)
        self.apogee_x, self.apogee_y = float(top.apogee_x), float(top.apogee_y)

    def _leg(self, t: float) -> Any:
        for fl, _, m in self.legs:
            if t < m.t1:
                return fl
        return self.legs[-1][0]

    def z(self, t):
        return self._leg(t).z(t)

    def x(self, t):
        return self._leg(t).x(t)

    def y(self, t):
        return self._leg(t).y(t)

    def vz(self, t):
        return self._leg(t).vz(t)

    def speed(self, t):
        return self._leg(t).speed(t)

    def static_margin(self, t):
        return self._leg(t).static_margin(t)

    def series(self, keep: list[float], only: Any = None) -> dict:
        """rocketstudio.flight.series.from_rocketpy leg by leg, joined (at a leg's start the values of the new leg's first sample are left out)."""
        from . import series as S
        parts = []
        for k, (fl, built, m) in enumerate(self.legs):
            one = S.from_rocketpy(fl, built, [t for t in keep if t is not None and m.t0 <= t <= m.t1] + [m.t0], only)
            a = 0 if k == 0 else 1
            parts.append({n: v[a:] for n, v in one.items()})
        out = {n: np.concatenate([p[n] for p in parts]) for n in parts[0]}
        idx = S._thin(out["t"], [t for t in keep if t is not None] + [m.t0 for _, _, m in self.legs])
        return {n: v[idx] for n, v in out.items()}

    @cached_property
    def separations(self) -> list[dict]:
        """verify_T23 S2: each separation with the mass on both sides and the jump of the nose tip's position and velocity."""
        out = []
        for d in self.plan.drops:
            k = next((i for i, (_, _, m) in enumerate(self.legs) if m.t0 == d["t_s"]), None)
            if k is None or k == 0:
                continue
            (f0, b0, _), (f1, b1, _) = self.legs[k - 1], self.legs[k]
            y0, y1 = f0.solution[-1][1:], f1.solution[0][1:]
            p0, v0 = point(y0, b0.rocket.center_of_dry_mass_position, 0.0)
            p1, v1 = point(y1, b1.rocket.center_of_dry_mass_position, 0.0)
            same = [x for x in self.plan.drops if x["t_s"] == d["t_s"]]
            out.append({"id": d["id"], "name": d["name"], "count": d["count"], "t_s": d["t_s"], "upper_ignition_s": d["upper_ignition_s"],
                        "mass_before_kg": float(b0.rocket.total_mass(d["t_s"])),
                        "mass_after_kg": float(b1.rocket.total_mass(d["t_s"])) + sum(dropped_body(self.plan, x).m for x in same),
                        "dropped_kg": dropped_body(self.plan, d).m, "position_jump_m": float(np.linalg.norm(p1 - p0)),
                        "velocity_jump_m_s": float(np.linalg.norm(v1 - v0)), "altitude_agl_m": float(y0[2]) - self._elev,
                        "speed_m_s": float(np.linalg.norm(y0[3:6]))})
        return out

    @cached_property
    def parts(self) -> list[dict]:
        out = []
        for d in self.plan.drops:
            k = next((i for i, (_, _, m) in enumerate(self.legs) if m.t0 == d["t_s"]), None)
            if k:
                f0, b0, _ = self.legs[k - 1]
                out.append(_drop_part(self.plan, d, f0.solution[-1][1:], b0.rocket.center_of_dry_mass_position, self._prof, self._elev, self._cfg))
        return out

    def report(self) -> dict:
        """What the flight result says about the stages (key "staging")."""
        t_last = self.legs[-1][2].t0
        burns = [{"stage": b.assembly, "name": self.plan.assemblies[b.assembly].name, "designation": b.designation, "t_ignition_s": b.t_ign, "t_burnout_s": b.t_end}
                 for b in sorted(self.plan.burns, key=lambda b: (b.t_ign is None, b.t_ign or 0.0)) if b.t_ign is not None and b.t_ign <= t_last + 1e-9]
        return {"legs": [{"t0_s": m.t0, "t1_s": min(m.t1, float(fl.t_final)), "attached": [self.plan.assemblies[a].name for a in self.plan.legs[m.index].attached],
                          "mass_kg": m.mp["launch"]["mass_kg"]} for fl, _, m in self.legs],
                "burns": burns, "separations": self.separations, "parts": self.parts,
                "method": "a chain of RocketPy flights; dropped parts are point masses with their own recovery devices or a tumbling drag (Niskanen 2013, 3.5)"}


def _leg_variant(plan: Plan, act: set) -> Any:
    v = plan.variant
    return v if v.structure_mass_add_kg == 0.0 else replace(v, structure_mass_add_kg=float(v.structure_mass_add_kg) * _share(plan, act))


def fly_6dof(design: dict, ml_values: dict, aero_values: dict, env_values: dict, inputs: Any, variant: Any = None, guard: Any = None,
             flight_kw: dict | None = None) -> tuple[StagedFlight, Any, float]:
    """run_6dof of a staged flight: (StagedFlight, Built, seconds). `flight_kw` changes RocketPy's arguments (checks only)."""
    from rocketpy import Flight
    from . import burnstep
    from . import environment as envm
    from . import project_adapter as pa
    from .module import _Seeded, clean_solution
    from .rocketpy_adapter import NetworkGuard
    t_start = time.perf_counter()
    g = guard or NetworkGuard()
    plan = schedule(design, ml_values, inputs.configuration, variant)
    cfg = plan.link.get("configuration") or {}
    legs: list = []
    warns = list(plan.warnings)
    y = None
    x_ref = 0.0
    k = removed = 0

    def one(k, y, x_ref):
        m = leg_model(plan, k, aero_values)
        built = pa.build(design, ml_values, aero_values, env_values, inputs, _leg_variant(plan, m.active), phase=m)
        smooth_ends(built.rocket, m)
        kw = {**built.flight_kwargs, **(flight_kw or {})}
        if math.isfinite(m.t1):
            kw["max_time"] = m.t1
            kw["terminate_on_apogee"] = False
        x_new = float(built.rocket.center_of_dry_mass_position)
        if y is not None:
            kw["initial_solution"] = [m.t0, *moved(y, x_ref, x_new)]
        kw.update(rocket=built.rocket, environment=built.environment)
        lit = [b for b in plan.burns if b.assembly in plan.legs[k].attached and b.t_ign is not None and b.t_ign < m.t1 and b.t_end > m.t0]
        if not lit:
            return m, built, Flight(**kw), x_new
        step = burnstep.step_for(min(b.t_end - b.t_ign for b in lit))
        return m, built, burnstep.flight(max(b.t_end for b in lit), step, **kw), x_new

    with _Seeded(inputs.sensors.seed):
        while k < len(plan.legs):
            if guard is None:
                with g:
                    m, built, fl, x_new = one(k, y, x_ref)
            else:
                m, built, fl, x_new = one(k, y, x_ref)
            removed += clean_solution(fl)
            on_rail = k == 0 and burnstep.on_rail(fl)
            if on_rail and k + 1 == len(plan.legs):
                raise pa.AdapterError("NEVER_LEAVES_RAIL", "the rocket never leaves the rail", "the motors' thrust does not lift it",
                                      "choose a stronger motor for the first stage, or make the rocket lighter", "motor_library")
            if on_rail:
                nxt = plan.legs[k + 1]
                if nxt.attached != plan.legs[k].attached:
                    d = next(d for d in plan.drops if d["t_s"] == nxt.t0)
                    raise pa.AdapterError("SEPARATES_ON_RAIL", f"{d['name']} separates at t = {nxt.t0:.2f} s, while the rocket is still on the rail",
                                          "a stage that leaves on the rail is not modelled", "choose a later separation event, or a motor with more thrust",
                                          "separation.event")
                plan.legs[k] = Leg(plan.legs[k].t0, nxt.t1, nxt.attached)              # lit on the rail: one leg, so that the rail stays
                del plan.legs[k + 1]
                continue
            legs.append((fl, built, m))
            warns += [w for w in built.info["warnings"] if w not in warns]
            if math.isfinite(m.t1) and float(fl.t_final) < m.t1 - 1e-6:
                warns.append(f"the rocket is on the ground at t = {float(fl.t_final):.2f} s, before what was to happen at t = {m.t1:.2f} s")
                break
            y, x_ref = [float(v) for v in fl.solution[-1][1:]], x_new
            if math.isfinite(m.t1) and float(y[5]) < 0:
                warns.append(f"at t = {m.t1:.2f} s the rocket is already falling: the next stage starts on the way down")
            k += 1
    prof, elev = envm.profile_of(env_values), float(env_values["site"]["elevation_m"])
    fl = StagedFlight(plan, legs, prof, elev, cfg.get("id"))
    first, last = legs[0][1], legs[-1][1]
    lit = [b for b in plan.burns if b.t_ign is not None and b.t_ign <= legs[-1][2].t0 + 1e-9]
    info = {**first.info, "burnout_mass_kg": last.info["burnout_mass_kg"], "devices": last.info["devices"], "warnings": warns,
            "repeated_rows_removed": removed, "first_burnout_s": min(b.t_end for b in lit), "last_burnout_s": max(b.t_end for b in lit), "staged": True}
    info["motor"] = {**first.info["motor"], "burn_time_s": max(b.t_end for b in lit), "count": sum(len(b.fronts) for b in plan.burns),
                     "launch_mass_kg": first.info["motor"]["launch_mass_kg"], "model": "stages: " + ", ".join(b.designation for b in plan.burns)}
    built = pa.Built(first.environment, SimpleNamespace(burn_out_time=info["motor"]["burn_time_s"]), first.rocket, first.flight_kwargs, info,
                     [d for _, b, _ in legs for d in b.devices], {k2: v for _, b, _ in legs for k2, v in b.triggers.items()}, last.air_brakes)
    return fl, built, time.perf_counter() - t_start


def events_with_stages(events: list[dict], rep: dict, t_final: float, ser: dict) -> list[dict]:
    """The event list of a staged flight: an ignition and a burnout per motor and each separation, in place of the single burnout."""
    t, alt = np.asarray(ser["t"], float), np.asarray(ser["altitude"], float)
    at = lambda x: float(np.interp(x, t, alt))  # noqa: E731
    out = [e for e in events if e["kind"] != "burnout"]
    for b in rep["burns"]:
        if b["t_ignition_s"] <= t_final:
            out.append({"kind": "ignition", "t_s": b["t_ignition_s"], "altitude_agl_m": at(b["t_ignition_s"]), "label": f"{b['name']}: {b['designation']} lit",
                        "id": b["stage"]})
        if b["t_burnout_s"] <= t_final:
            out.append({"kind": "burnout", "t_s": b["t_burnout_s"], "altitude_agl_m": at(b["t_burnout_s"]), "label": f"{b['name']}: burnout", "id": b["stage"]})
    for s in rep["separations"]:
        out.append({"kind": "separation", "t_s": s["t_s"], "altitude_agl_m": s["altitude_agl_m"], "label": f"{s['name']} separates", "id": s["id"]})
    order = {"launch": 0, "burnout": 1, "separation": 2, "ignition": 3}
    out.sort(key=lambda e: (e["t_s"], order.get(e["kind"], 4)))
    return out


# ----------------------------------------------------------------------------- 3-DOF

def fly_3dof(design: dict, ml_values: dict, aero_values: dict, env_values: dict, inputs: Any, variant: Any = None, keep: bool = True) -> dict:
    """run_3dof of a staged flight: a point mass in a gravity turn, RK4 5 ms while a motor burns and 20 ms while none does; every ignition,
    burnout and separation ends a step. The descent is rocketstudio.recovery.events' own."""
    from ..recovery import events as rev
    from ..recovery.module import devices_of
    from . import environment as envm
    from . import project_adapter as pa
    from .atmosphere import G0
    plan = schedule(design, ml_values, inputs.configuration, variant)
    var, notes = plan.variant, list(plan.warnings)
    prof, elev = envm.profile_of(env_values), float(env_values["site"]["elevation_m"])
    grav = float(env_values["site"].get("gravity_m_s2") or G0)
    rail = env_values["rail"]
    inc, hd = math.radians(float(rail["inclination_deg"])), math.radians(float(rail["heading_deg"]))
    r_ = np.array([math.cos(inc) * math.sin(hd), math.cos(inc) * math.cos(hd), math.sin(inc)])
    models = [leg_model(plan, k, aero_values) for k in range(len(plan.legs))]
    rb = pa._rail_buttons(plan.places)
    lit0 = [b for b in plan.burns if b.t_ign == 0.0]
    x_noz = max(fr[0] + b.length_m for b in lit0 for fr in b.fronts)
    eff = max(float(rail["length_m"]) - abs(x_noz - rb[0]), 0.0) if rb else float(rail["length_m"])
    add = float(var.structure_mass_add_kg)

    def tables(m):
        off, on, _ = pa._drag_tables(m.aero, inputs)
        off, on = pa.dispersed_drag(pa._with_zero(off), var), pa.dispersed_drag(pa._with_zero(on), var)
        return [np.array(x, float).T for x in (off, on)], float(m.aero["ref_area_m2"])
    tabs = [tables(m) for m in models]

    def mass(k, t):
        m = models[k]
        on = [b for b in plan.burns if b.assembly in plan.legs[k].attached]
        return m.mp["structure"]["mass_kg"] + (add * _share(plan, m.active) if add else 0.0) + sum(b.case_kg + b.dead_kg + b.propellant(t) for b in on)
    burns_of = [[b for b in plan.burns if b.assembly in leg.attached and b.t_ign is not None] for leg in plan.legs]
    cold = [mass(k, 1e18) - sum(b.propellant(1e18) for b in burns_of[k]) for k in range(len(models))]     # the burning propellant is added below

    def deriv(k, t, s, tm, on_rail):
        x, y, z, vx, vy, vz = s
        bs = burns_of[k]
        lit = [b for b in bs if b.t_ign < tm < b.t_end]              # by the step's middle: a burn starts and ends between two steps
        F = sum(float(np.interp(t - b.t_ign, b.curve[:, 0], b.curve[:, 1])) for b in lit)
        m = cold[k] + sum(b.propellant(t) for b in bs)
        _, _, rho, a = prof.at(z)
        wu, wv = prof.wind(z)
        rx, ry = vx - wu, vy - wv
        vr = math.sqrt(rx * rx + ry * ry + vz * vz)
        (off, on), area = tabs[k]
        tb = on if lit else off
        q = 0.5 * rho * vr * area * float(np.interp(vr / a if a > 0 else 0.0, tb[0], tb[1]))
        V = math.sqrt(vx * vx + vy * vy + vz * vz)
        if on_rail:
            acc = max((F - q * vr) / m - grav * r_[2], 0.0 if V < 1e-9 else -1e9)
            return (vx, vy, vz, acc * r_[0], acc * r_[1], acc * r_[2])
        ux, uy, uz = (vx / V, vy / V, vz / V) if V > 1e-6 else r_
        return (vx, vy, vz, (F * ux - q * rx) / m, (F * uy - q * ry) / m, (F * uz - q * vz) / m - grav)

    def rk4(k, t, s, h, on_rail):
        tm = t + 0.5 * h
        k1 = deriv(k, t, s, tm, on_rail)
        k2 = deriv(k, t + 0.5 * h, tuple(a + 0.5 * h * b for a, b in zip(s, k1)), tm, on_rail)
        k3 = deriv(k, t + 0.5 * h, tuple(a + 0.5 * h * b for a, b in zip(s, k2)), tm, on_rail)
        k4 = deriv(k, t + h, tuple(a + h * b for a, b in zip(s, k3)), tm, on_rail)
        return tuple(a + h / 6.0 * (b + 2 * c + 2 * d + e) for a, b, c, d, e in zip(s, k1, k2, k3, k4))

    knots = sorted({0.0} | {leg.t0 for leg in plan.legs} | {b.t_ign + float(x) for b in plan.burns if b.t_ign is not None for x in b.curve[:, 0]})
    k, t, s = 0, 0.0, (0.0, 0.0, elev, 0.0, 0.0, 0.0)
    on_rail, t_rail, v_rail = eff > 0, 0.0, 0.0
    tr: dict[str, list] = {n: [] for n in ("t_s", "x_m", "y_m", "z_m", "vz_m_s", "speed_m_s", "mass_kg")}
    seps: list[dict] = []
    vmax = mmax = 0.0
    last_burn = max(b.t_end for b in plan.burns if b.t_ign is not None)

    def note():
        for n, v in (("t_s", t), ("x_m", s[0]), ("y_m", s[1]), ("z_m", s[2]), ("vz_m_s", s[5]), ("speed_m_s", math.sqrt(s[3] ** 2 + s[4] ** 2 + s[5] ** 2)),
                     ("mass_kg", cold[k] + sum(b.propellant(t) for b in burns_of[k]))):
            tr[n].append(v)
    note()
    while t < 600.0:
        while k + 1 < len(plan.legs) and t >= plan.legs[k].t1 - 1e-12:
            for d in (d for d in plan.drops if d["t_s"] == plan.legs[k + 1].t0):
                seps.append({"drop": d, "p": s[:3], "v": s[3:], "t_s": t})
            k += 1
        burning = any(b.t_ign <= t < b.t_end for b in burns_of[k])
        h = 0.005 if burning else 0.02
        nk = next((x for x in knots if x > t + 1e-12), math.inf)
        h = min(h, nk - t)
        s1 = rk4(k, t, s, h, on_rail)
        if on_rail:
            f = lambda q: eff - math.dist(q[:3], (0.0, 0.0, elev))  # noqa: E731
            if f(s1) <= 0:
                lo, hi = 0.0, 1.0
                for _ in range(48):
                    mid = 0.5 * (lo + hi)
                    lo, hi = (mid, hi) if f(rk4(k, t, s, mid * h, True)) > 0 else (lo, mid)
                h *= hi
                s1 = rk4(k, t, s, h, True)
                on_rail, t_rail, v_rail = False, t + h, math.sqrt(sum(x * x for x in s1[3:]))
        later = any(b.t_ign > t for b in burns_of[k]) or k + 1 < len(plan.legs)
        stop = not on_rail and s1[5] <= 0 < s[5] and not later
        if stop:
            lo, hi = 0.0, 1.0
            for _ in range(48):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if rk4(k, t, s, mid * h, False)[5] > 0 else (lo, mid)
            h *= hi
            s1 = rk4(k, t, s, h, False)
        t, s = t + h, s1
        note()
        V = tr["speed_m_s"][-1]
        vmax, mmax = max(vmax, V), max(mmax, V / prof.at(s[2])[3])
        if stop:
            break
        if not on_rail and s[2] < elev:
            raise RuntimeError("the rocket falls back to the ground before its last stage has lit")
        if on_rail and not burning and t > last_burn:
            raise RuntimeError("the rocket never leaves the rail: the thrust is below its weight")
    zs = np.asarray(tr["z_m"])
    i = int(np.argmax(zs))
    m_b = cold[k]
    devs, opened, own = [], [], models[-1]
    for d in devices_of(design, (plan.link.get("configuration") or {}).get("id"), None):
        if d["id"] not in own.ids or (var.devices is not None and d["id"] not in var.devices):
            continue
        d = pa.dispersed_device(d, var)
        ev = var.retrigger.get(d["id"], d["event"])
        dd = dict(d, event=ev)
        if var.deploy_all_at_s is not None:
            dd.update(event="launch", delay_s=float(var.deploy_all_at_s))
        ev = dd["event"]
        if ev == "never":
            continue
        if ev == "ejection":
            if own.ejection_s is None:
                continue
            dd["t_trigger_s"] = own.ejection_s
        elif ev == "lowerstageseparation":
            if own.lower_separation_s is None:
                continue
            dd["t_trigger_s"] = own.lower_separation_s
        elif ev == "accelerometer":
            dd["event"] = "apogee"
        td = dd["t_trigger_s"] + float(dd["delay_s"]) if dd.get("t_trigger_s") is not None else (float(dd["delay_s"]) if ev == "launch" else None)
        if td is not None and td < t:
            opened.append(dd)
            notes.append(f"{dd['name']} opens during the ascent (t = {td:.2f} s): the 3-DOF opens it at apogee")
        else:
            devs.append(dd)
    (off, _), area = tabs[-1]
    start = {"t_s": t, "x_m": s[0], "y_m": s[1], "z_asl_m": s[2], "vx": s[3], "vy": s[4], "vz": 0.0, "v_est": 0.0}
    dsc = rev.descend(start, m_b, devs, lambda M: float(np.interp(M, off[0], off[1])) * area, prof, elev,
                      [x["height_agl_m"] for x in env_values["wind"]["levels"]] or [0.0], opened=opened)
    land = dsc["landing"]
    out = {"impact_m": [land["x_m"], land["y_m"]], "distance_m": math.hypot(land["x_m"], land["y_m"]),
           "bearing_deg": math.degrees(math.atan2(land["x_m"], land["y_m"])) % 360.0, "impact_speed_m_s": land["speed_m_s"], "vertical_m_s": land["vertical_m_s"],
           "landing_t_s": land["t_s"], "apogee_agl_m": float(zs[i]) - elev, "apogee_t_s": float(tr["t_s"][i]), "apogee_m": [tr["x_m"][i], tr["y_m"][i]],
           "rail_exit_speed_m_s": v_rail, "rail_exit_t_s": t_rail, "max_speed_m_s": vmax, "max_mach": mmax, "burnout_t_s": last_burn,
           "deployments": dsc["deployments"], "notes": list(dict.fromkeys(notes + dsc["notes"]))}
    if keep:
        out["_asc"], out["_desc"], out["_mass_desc"], out["_elev"] = SimpleNamespace(trajectory=tr), dsc, m_b, elev
        out["_info"] = {"launch_mass_kg": models[0].mp["launch"]["mass_kg"] + add, "burnout_mass_kg": m_b, "motor": {"burn_time_s": last_burn},
                        "configuration": plan.link.get("configuration") or {}, "designations": plan.link.get("designations") or [], "warnings": plan.warnings}
        cfg_id = (plan.link.get("configuration") or {}).get("id")
        out["_parts"], out["_separations"] = [], []
        out["_legs"] = [{"t0_s": leg.t0, "t1_s": min(leg.t1, t), "attached": [plan.assemblies[a].name for a in leg.attached], "mass_kg": m.mp["launch"]["mass_kg"]}
                        for leg, m in zip(plan.legs, models)]
        out["_burns"] = [{"stage": b.assembly, "name": plan.assemblies[b.assembly].name, "designation": b.designation, "t_ignition_s": b.t_ign,
                          "t_burnout_s": b.t_end} for b in sorted((b for b in plan.burns if b.t_ign is not None), key=lambda b: b.t_ign)]
        for x in seps:
            d = x["drop"]
            body, n = dropped_body(plan, d), max(1, int(d["count"]))
            f = fall({"t_s": x["t_s"], "p": x["p"], "v": x["v"]}, body.m / n, tumbling_cda(plan, d) / n,
                     _part_devices(plan, d["ids"], cfg_id, var), prof, elev)
            out["_separations"].append({"id": d["id"], "name": d["name"], "count": n, "t_s": x["t_s"], "upper_ignition_s": d["upper_ignition_s"], "dropped_kg": body.m,
                                        "altitude_agl_m": x["p"][2] - elev, "speed_m_s": math.sqrt(sum(q * q for q in x["v"]))})
            out["_parts"].append({"id": d["id"], "name": d["name"], "count": n, "mass_kg": body.m / n, "t_separation_s": x["t_s"], "badge": DROP_BADGE, **f})
    return out
