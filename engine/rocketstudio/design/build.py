"""DES-14, DES-15, DES-16 (T24): vehicle budgets, parts list with costs, build checklist, design log (ADR-024 decision 6).

What the user enters is kept in the project's settings as `build` (check() below is its schema). It is no input of any result: a cost, a note, a
tick or a recorded iteration leaves every result current, and a project that never used these pages is written as before T24. Every number here is
read from the design when it is asked for: nothing is stored but what was typed, and the iterations, which are records of a day.

  mass_budget     mass per subsystem now, with its growth margin, against what was allotted to it; parts sum to the live numbers' mass
  impulse_budget  impulse, propellant and ideal speed gain per burn of the active motor configuration
  margins         stability, rail exit, apogee against the target, descent rates: the live numbers against the project's safety limits
  parts_list      every part with its number, mass, supplier and cost; totals per stage
  steps           the build checklist: steps made from the parts, and the user's own"""

from __future__ import annotations

import csv
import io
import math
import re
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import interchange, live, massprops, model, mounts

G0 = 9.80665
SUBSYSTEMS = (("airframe", "Airframe"), ("fins", "Fins"), ("propulsion", "Propulsion"), ("recovery", "Recovery"), ("electronics", "Electronics"), ("payload", "Payload"),
              ("other", "Ballast and other"))
GROWTH = {"airframe": 0.10, "fins": 0.10, "propulsion": 0.0, "recovery": 0.10, "electronics": 0.10, "payload": 0.10, "other": 0.0}
BY_TYPE = {"trapezoid_fins": "fins", "elliptical_fins": "fins", "freeform_fins": "fins", "tube_fins": "fins", "parachute": "recovery", "streamer": "recovery", "shock_cord": "recovery",
           "engine_block": "propulsion", "add_on": "payload"}
BY_KIND = {"altimeter": "electronics", "flightcomputer": "electronics", "battery": "electronics", "tracker": "electronics", "deploymentcharge": "recovery", "recoveryhardware": "recovery",
           "payload": "payload", "masscomponent": "other"}
ID = r"^[A-Za-z0-9_.:-]{1,80}$"
MONEY = Field(None, ge=0, le=1e9, allow_inf_nan=False)


class BuildError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


# ================================================================================ what the project keeps

class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Subsystem(_M):
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=60)
    growth: float = Field(0.1, ge=0, le=2, allow_inf_nan=False)
    allotted_kg: float | None = Field(None, ge=0, le=1e6, allow_inf_nan=False)


class Targets(_M):
    apogee_m: float | None = Field(None, gt=0, le=1e6, allow_inf_nan=False)
    apogee_tolerance: float | None = Field(None, gt=0, le=1, allow_inf_nan=False)       # share of the target; DEFAULT_TOL when not set
    mass_kg: float | None = Field(None, gt=0, le=1e6, allow_inf_nan=False)
    impulse_Ns: float | None = Field(None, gt=0, le=1e9, allow_inf_nan=False)


class Buy(_M):
    supplier: str = Field("", max_length=120)
    part_no: str = Field("", max_length=80)
    unit_cost: float | None = MONEY
    done: bool = False


class Extra(_M):
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=120)
    stage: str = Field("", max_length=80)                                               # a stage's id; "" for the whole rocket
    quantity: float = Field(1, gt=0, le=1e6, allow_inf_nan=False)
    supplier: str = Field("", max_length=120)
    part_no: str = Field("", max_length=80)
    unit_cost: float | None = MONEY
    done: bool = False


class Step(_M):
    id: str = Field(pattern=ID)
    text: str = Field(min_length=1, max_length=400)
    done: bool = False


class Checklist(_M):
    done: list[str] = Field(default_factory=list, max_length=4000)                      # ids of the made steps that are ticked
    own: list[Step] = Field(default_factory=list, max_length=500)
    hidden: list[str] = Field(default_factory=list, max_length=4000)                    # made steps the user took off the list


class LogEntry(_M):
    id: str = Field(pattern=ID)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    text: str = Field(min_length=1, max_length=4000)


class Iteration(_M):
    id: str = Field(pattern=ID)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    name: str = Field("", max_length=120)
    numbers: dict[str, float | None] = Field(max_length=60)
    motor: str = Field("", max_length=200)

    @field_validator("numbers")
    @classmethod
    def _finite(cls, v):
        if any(x is not None and not math.isfinite(x) for x in v.values()):
            raise ValueError("a recorded number is not finite")
        return v


class Build(_M):
    subsystems: list[Subsystem] | None = Field(None, max_length=40)
    part_of: dict[str, str] | None = None                                              # component id -> subsystem id, where the user moved it
    targets: Targets | None = None
    currency: str | None = Field(None, max_length=8)
    buy: dict[str, Buy] | None = None                                                  # component id, or "motor:<mount id>" -> what was entered for it
    extra: list[Extra] | None = Field(None, max_length=500)
    checklist: Checklist | None = None
    log: list[LogEntry] | None = Field(None, max_length=1000)
    iterations: list[Iteration] | None = Field(None, max_length=200)
    liquid_engine: bool | None = None                                                  # LIQ-16 (T26): the liquid engine's dry-mass estimate counts in the budget

    @model_validator(mode="after")
    def _ids(self):
        for k in ("subsystems", "extra", "log", "iterations"):
            ids = [x.id for x in getattr(self, k) or []]
            if len(ids) != len(set(ids)):
                raise ValueError(f"{k}: two entries have the same id")
        for k, d in (("part_of", self.part_of), ("buy", self.buy)):
            if len(d or {}) > 4000 or any(len(x) > 120 for x in d or {}):
                raise ValueError(f"{k}: too many or too long entries")
        have = {s.id for s in self.subsystems} if self.subsystems else {s for s, _ in SUBSYSTEMS}
        bad = [v for v in (self.part_of or {}).values() if v not in have]
        if bad:
            raise ValueError(f"part_of: there is no subsystem {bad[0][:40]!r}")
        return self


PARTS = tuple(Build.model_fields)
DEFAULT_TOL = 0.05


def check(raw: Any) -> dict | None:
    """The settings as they are stored: only what was set, None when nothing is. BuildError names a bad field."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BuildError("BAD_VALUE", "the build settings must be an object", field="build")
    try:
        m = Build.model_validate(raw)
    except ValidationError as exc:
        e = exc.errors()[0]
        loc = ".".join(str(x) for x in e.get("loc", ()))
        raise BuildError("BAD_VALUE", f"{loc or 'build'}: {str(e.get('msg')).removeprefix('Value error, ')}", field=loc) from None
    d = m.model_dump(mode="json", exclude_defaults=True, exclude_none=True)
    return {k: v for k, v in d.items() if v not in ({}, [], None, "")} or None


def merged(old: dict | None, patch: dict, design: dict | None = None) -> dict | None:
    """The stored settings with the parts in `patch` replaced (None or empty removes one). Entries of parts that are gone are dropped with it."""
    bad = [k for k in patch if k not in PARTS]
    if bad:
        raise BuildError("BAD_VALUE", f"unknown setting {str(bad[0])[:40]!r}", field=str(bad[0])[:40])
    new = {**(old or {}), **patch}
    if design is not None:
        ids = {c["id"] for c, _ in model.walk(design["rocket"])}
        for k in ("part_of", "buy"):
            if isinstance(new.get(k), dict):
                new[k] = {i: v for i, v in new[k].items() if str(i).removeprefix("motor:") in ids}
    return check(new)


# ================================================================================ mass budget

def _parts(design: dict) -> tuple[dict, dict, dict[str, float], dict[str, tuple[float, float]]]:
    """(rocket, places, {part id: mass of all its instances}, {assembly id: a mass that belongs to no part})."""
    rocket = model.normalize_design({"rocket": design["rocket"]})["rocket"]
    massprops.resolve_auto(rocket)
    places = massprops.place(rocket)
    per, loose = interchange.flat_masses(rocket, places)
    return rocket, places, {i: float(p.mass_kg) * len(places[i].instances) for i, p in per.items()}, loose


def _motor_rows(places: dict, link: dict) -> list[dict]:
    """The linked motors as the live numbers weigh them: one per tube of the mount."""
    out = []
    for x in link["linked"]:
        m = link["motors"].get(x["mount_id"])
        if m is None:
            continue
        n = max(len(places[x["mount_id"]].instances), 1)
        out.append({**x, "tubes": n, "each_kg": m["launch_mass_kg"], "propellant_each_kg": m["launch_mass_kg"] - m["burnout_mass_kg"], "mass_kg": m["launch_mass_kg"] * n})
    return out


def _default_subsystem(c: dict) -> str:
    if c["type"] == "mass_component":
        return BY_KIND.get(c.get("kind", ""), "other")
    if c["type"] == "inner_tube" and c.get("motor_mount") is not None:
        return "propulsion"
    return BY_TYPE.get(c["type"], "airframe")


def _subsystems(build: dict | None) -> list[dict]:
    given = (build or {}).get("subsystems")
    if given:
        return [Subsystem.model_validate(s).model_dump() for s in given]
    return [{"id": i, "name": n, "growth": GROWTH[i], "allotted_kg": None} for i, n in SUBSYSTEMS]


def assigned(design: dict, build: dict | None) -> dict[str, str]:
    """component id -> subsystem id: the user's choice, else that of the nearest part around it, else by what it is."""
    subs = {s["id"] for s in _subsystems(build)}
    own = {k: v for k, v in ((build or {}).get("part_of") or {}).items() if v in subs}
    first = next(iter(_subsystems(build)))["id"]
    out: dict[str, str] = {}

    def go(c: dict, above: str | None) -> None:
        mine = own.get(c["id"], above)
        d = _default_subsystem(c)
        out[c["id"]] = mine or (d if d in subs else first)
        for ch in c["children"]:
            go(ch, mine)
    go(design["rocket"], None)
    return out


ENGINE_LABEL = "rough estimate"


def engine_part(build: dict | None, liquid: dict | None) -> dict[str, Any] | None:
    """LIQ-16: the liquid engine's row of the mass budget, once the user has chosen it. `liquid`: the solved values of the liquid module."""
    m = (liquid or {}).get("dry_mass") or {}
    if not (build or {}).get("liquid_engine") or not m.get("total_kg"):
        return None
    return {"id": "liquid_engine", "name": f"Liquid engine ({ENGINE_LABEL})", "mass_kg": float(m["total_kg"]), "label": ENGINE_LABEL}


def mass_budget(design: dict, ml_values: dict | None, build: dict | None = None, liquid: dict | None = None) -> dict[str, Any]:
    """`liquid`: with the project's choice (build.liquid_engine) the engine's estimate is a part of the propulsion row. It is not in the rocket's flown mass."""
    rocket, places, masses, loose = _parts(design)
    link = mounts.link(design, ml_values)
    of = assigned({"rocket": rocket}, build)
    name = {c["id"]: c["name"] for c, _ in model.walk(rocket)}
    rows = {s["id"]: {**s, "mass_kg": 0.0, "parts": []} for s in _subsystems(build)}
    for i, m in [*masses.items(), *((k, v[0]) for k, v in loose.items())]:
        r = rows[of[i]]
        r["mass_kg"] += m
        r["parts"].append({"id": i, "name": name[i], "mass_kg": m})
    own = (build or {}).get("part_of") or {}
    for x in _motor_rows(places, link):
        s = of[x["mount_id"]] if x["mount_id"] in own or "propulsion" not in rows else "propulsion"
        rows[s]["mass_kg"] += x["mass_kg"]
        rows[s]["parts"].append({"id": f"motor:{x['mount_id']}", "name": f"{x['class_designation'] or x['designation']} motor", "mass_kg": x["mass_kg"]})
    eng = engine_part(build, liquid)
    if eng:
        s = "propulsion" if "propulsion" in rows else next(iter(rows))
        rows[s]["mass_kg"] += eng["mass_kg"]
        rows[s]["parts"].append(eng)
    total = sum(r["mass_kg"] for r in rows.values())
    for r in rows.values():
        r["predicted_kg"] = r["mass_kg"] * (1 + r["growth"])
        r["share"] = r["mass_kg"] / total if total > 0 else 0.0
        r["margin_kg"] = r["allotted_kg"] - r["predicted_kg"] if r["allotted_kg"] is not None else None
        r["parts"].sort(key=lambda p: -p["mass_kg"])
    pred = sum(r["predicted_kg"] for r in rows.values())
    limit = ((build or {}).get("targets") or {}).get("mass_kg")
    allot = [r["allotted_kg"] for r in rows.values() if r["allotted_kg"] is not None]
    return {"rows": list(rows.values()), "mass_kg": total, "predicted_kg": pred, "growth_kg": pred - total, "target_kg": limit, "margin_kg": limit - pred if limit is not None else None,
            "allotted_kg": sum(allot) if allot else None, "with_motor": bool(link["motors"]),
            **({"engine": eng} if eng else {})}


# ================================================================================ impulse budget

def impulse_budget(design: dict, ml_values: dict | None, build: dict | None = None) -> dict[str, Any]:
    """Per burn, first to last: impulse, propellant, the mass that is lifted and the ideal speed gain Isp g0 ln(m0/m1) (no drag, no gravity)."""
    limit = ((build or {}).get("targets") or {}).get("impulse_Ns")
    out: dict[str, Any] = {"rows": [], "impulse_Ns": 0.0, "propellant_kg": 0.0, "dv_m_s": 0.0, "limit_Ns": limit, "margin_Ns": None, "configuration": None}
    confs = (ml_values or {}).get("configurations") or []
    link = mounts.link(design, ml_values)
    if not confs or not link["motors"]:
        return out
    out["configuration"] = link["configuration"]
    conf = next(c for c in confs if c["id"] == link["configuration"]["id"])
    rocket, places, _, _ = _parts(design)
    d = {"rocket": rocket}
    tops = [s for s in rocket["children"] if s["type"] == "stage"]
    top_of = {c["id"]: i for i, s in enumerate(tops) for c, _ in model.walk(s)}
    tubes = {x["mount_id"]: x["tubes"] for x in _motor_rows(places, link)}
    motors = {k: dict(v) for k, v in link["motors"].items()}
    single = next(iter(motors)) if len(mounts.mount_components(design)) == 1 else None
    for k, st in enumerate(conf.get("stages") or []):
        ids, names, imp = [], [], 0.0
        for m in st.get("mounts") or []:
            t = (m.get("name") or "").strip() or single
            if t not in motors:
                continue
            ids.append(t)
            n = max(int(m.get("count") or 1), 1)
            names.append({"designation": m.get("class_designation") or m.get("designation"), "count": n})
            imp += float(m.get("total_impulse_Ns") or _area(m.get("thrust_curve") or []))
        if not ids:
            continue
        last = max(top_of.get(i, len(tops) - 1) for i in ids)                          # what is still there when these light
        stack = {**d, "rocket": {**rocket, "children": tops[:last + 1]}}
        here = {i: m for i, m in motors.items() if top_of.get(i, 0) <= last}
        m0 = float(massprops.compute(model.clone(stack), here)["launch"]["mass_kg"])
        prop = sum((motors[i]["launch_mass_kg"] - motors[i]["burnout_mass_kg"]) * tubes[i] for i in ids)
        dv = imp / prop * math.log(m0 / (m0 - prop)) if prop > 0 and m0 > prop else None
        out["rows"].append({"burn": k + 1, "name": st.get("name") or f"Burn {k + 1}", "motors": names, "impulse_Ns": imp, "propellant_kg": prop, "mass_kg": m0,
                            "isp_s": imp / prop / G0 if prop > 0 else None, "dv_m_s": dv})
        for i in ids:
            motors[i]["launch_mass_kg"], motors[i]["launch_cg_m"] = motors[i]["burnout_mass_kg"], motors[i]["burnout_cg_m"]
    tot = sum(r["impulse_Ns"] for r in out["rows"])
    for r in out["rows"]:
        r["share"] = r["impulse_Ns"] / tot if tot > 0 else 0.0
    out.update(impulse_Ns=tot, propellant_kg=sum(r["propellant_kg"] for r in out["rows"]), dv_m_s=sum(r["dv_m_s"] or 0.0 for r in out["rows"]), margin_Ns=limit - tot if limit is not None else None)
    return out


def _area(curve: list) -> float:
    return float(sum((b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in zip(curve, curve[1:])))


# ================================================================================ margins

def descent_rates(design: dict, ml_values: dict | None, elevation_m: float = 0.0) -> dict[str, float | None]:
    """Steady descent of the top stage after burnout: under everything that opens (main), and under what opens before the last (drogue)."""
    from ..recovery.descent import terminal_velocity
    from ..recovery.module import devices_of
    from ..aero.drag import isa
    link = mounts.link(design, ml_values)
    rocket = model.normalize_design({"rocket": design["rocket"]})["rocket"]
    tops = [s for s in rocket["children"] if s["type"] == "stage"]
    if not tops:
        return {"main_m_s": None, "drogue_m_s": None}
    d = {"rocket": {**rocket, "children": tops[:1]}}
    inside = {c["id"] for c, _ in model.walk(tops[0])}
    r = massprops.compute(model.clone(d), {k: v for k, v in link["motors"].items() if k in inside} or None)
    m = float((r.get("burnout") or r["structure"])["mass_kg"])
    cid = (link["configuration"] or {}).get("id")
    devs = [x for x in devices_of(d, cid, None) if x["event"] != "never" and x["cda_m2"] > 0]
    devs.sort(key=lambda x: (x["event"] == "altitude", -x["altitude_m"] if x["event"] == "altitude" else x["delay_s"]))
    if not devs or not m > 0:
        return {"main_m_s": None, "drogue_m_s": None}
    rho = isa(elevation_m).density
    before = sum(x["cda_m2"] for x in devs[:-1])
    return {"main_m_s": terminal_velocity(m, before + devs[-1]["cda_m2"], rho), "drogue_m_s": terminal_velocity(m, before, rho) if before > 0 else None}


MARGIN_ROWS = ("stability", "rail_exit", "thrust_weight", "max_mach", "main_descent", "drogue_descent")


def margins(design: dict, ml_values: dict | None, build: dict | None = None, limits: dict | None = None, launch: dict | None = None, numbers: dict | None = None) -> dict[str, Any]:
    """The margins table: the live numbers (rocketstudio.design.live) against the project's limits, and the apogee against its target, also with every
    subsystem grown by its margin. `numbers`: live numbers already at hand for the same design, motors and launch."""
    from ..recovery import limits as rl
    from ..recovery import safety
    lim = limits or rl.resolve(None)
    launch = launch or live.LAUNCH
    r = numbers or live.compute(design, ml_values, launch=launch)
    ap = r.get("apogee") or {}
    link = mounts.link(design, ml_values)
    ds = descent_rates(design, ml_values, launch["elevation_m"])
    tw = None
    if link["thrust"] and ap:
        last = link["thrust"][-1][0]                              # average thrust over the burn, as the Recovery page has it
        tw = float(_area(link["thrust"]) / last / (r["mass"]["launch_kg"] * G0)) if last > 0 and r["mass"]["launch_kg"] else None
    meas = {"margin_cal": r.get("margin_cal"), "rail_exit_m_s": ap.get("rail_exit_speed_m_s"), "thrust_weight": tw, "max_mach": ap.get("max_mach"),
            "main_descent_m_s": ds["main_m_s"], "drogue_descent_m_s": ds["drogue_m_s"], "apogee_m": ap.get("apogee_m")}
    rows = []
    for c in safety.evaluate(meas, lim):
        if c["id"] not in MARGIN_ROWS:
            continue
        v, bounds = c["value"], c["limit"]
        room = None
        if isinstance(v, (int, float)) and c["verdict"] in ("pass", "warn"):
            gaps = [(v - b if k.startswith("min") else b - v) for k, b in bounds.items() if isinstance(b, (int, float))]
            room = min(gaps) if gaps else None
        rows.append({k: c[k] for k in ("id", "title", "value", "unit", "limit", "verdict", "why")} | {"margin": room})
    t = (build or {}).get("targets") or {}
    target, tol = t.get("apogee_m"), t.get("apogee_tolerance") or DEFAULT_TOL
    apo = ap.get("apogee_m")
    b = mass_budget(design, ml_values, build)
    grown = None
    if apo is not None and b["growth_kg"] > 0 and r.get("mode") == "full":
        grown = (live.compute(_heavier(design, b["growth_kg"], r["cg_x_m"]), ml_values, launch=launch).get("apogee") or {}).get("apogee_m")
    row = {"id": "apogee", "title": "Apogee against the target", "value": apo, "unit": "m", "limit": {"target_m": target, "tolerance": tol}, "margin": apo - target if apo is not None and target else None,
           "grown_m": grown}
    if target is None or apo is None:
        row.update(verdict="na", why="set a target apogee" if target is None else "choose a motor")
    else:
        ok = abs(apo / target - 1) <= tol
        row.update(verdict="pass" if ok else "warn", why=f"{'inside' if ok else 'outside'} {tol * 100:g} % of the target")
    rows.insert(2, row)
    return {"rows": rows, "live": {"mass_kg": r["mass"]["launch_kg"], "cg_x_m": r.get("cg_x_m"), "cp_x_m": r.get("cp_x_m"), "length_m": r.get("length_m")}, "launch": launch, "badge": r.get("badge")}


def _heavier(design: dict, dm: float, x: float) -> dict:
    """The design with a point mass of dm at its CG."""
    d = model.clone(design)
    tube = max((c for c, _ in model.walk(d["rocket"]) if c["type"] == "body_tube"), key=lambda c: c["length_m"], default=None)
    if tube is not None:
        tube["children"].append(model.normalize({"id": model.new_id(), "type": "mass_component", "name": "growth", "mass_kg": dm, "position": {"method": "absolute", "offset": x}, "children": []}))
    return d


def record(design: dict, ml_values: dict | None, build: dict | None, limits: dict | None, launch: dict | None, date: str, name: str = "", liquid: dict | None = None) -> dict[str, Any]:
    """An iteration: the numbers of the design as it is, to be kept as they are."""
    m = margins(design, ml_values, build, limits, launch)
    b = mass_budget(design, ml_values, build, liquid)
    by = {r["id"]: r for r in m["rows"]}
    link = mounts.link(design, ml_values)
    num = {"mass_kg": b["mass_kg"], "predicted_kg": b["predicted_kg"], "length_m": m["live"]["length_m"], "cg_x_m": m["live"]["cg_x_m"], "cp_x_m": m["live"]["cp_x_m"],
           "margin_cal": by["stability"]["value"], "rail_exit_m_s": by["rail_exit"]["value"], "apogee_m": by["apogee"]["value"], "target_m": by["apogee"]["limit"]["target_m"],
           "main_descent_m_s": by["main_descent"]["value"], "drogue_descent_m_s": by["drogue_descent"]["value"], "impulse_Ns": impulse_budget(design, ml_values)["impulse_Ns"]}
    num.update({f"sub:{r['id']}": r["mass_kg"] for r in b["rows"]})
    return {"id": model.new_id(), "date": date, "name": name, "motor": ", ".join(str(x) for x in link["designations"] if x)[:200],
            "numbers": {k: float(v) if isinstance(v, (int, float, np.floating)) and math.isfinite(v) else None for k, v in num.items()}}


# ================================================================================ parts list

def parts_list(design: dict, ml_values: dict | None, build: dict | None = None) -> dict[str, Any]:
    """{"rows", "stages", "total"}: every part, motor and extra entry. A mass that belongs to a stage and no part gets its own row."""
    rocket, places, masses, loose = _parts(design)
    link = mounts.link(design, ml_values)
    buy, b = (build or {}).get("buy") or {}, build or {}
    of = assigned({"rocket": rocket}, build)
    names = {s["id"]: s["name"] for s in _subsystems(build)}
    tops = [s for s in rocket["children"] if s["type"] == "stage"]
    rows: list[dict] = []

    def add(rid: str, stage: str, name: str, type_: str, n: float, mass: float | None, material: str, given: dict, preset: dict | None = None, sub: str = "", note: str = "") -> None:
        cost = given.get("unit_cost")
        rows.append({"id": rid, "stage": stage, "name": name, "type": type_, "quantity": n, "mass_each_kg": mass / n if mass is not None else None, "mass_kg": mass, "material": material,
                     "subsystem": names.get(sub, ""), "supplier": given.get("supplier") or str((preset or {}).get("manufacturer") or ""), "part_no": given.get("part_no") or str((preset or {}).get("part_no") or ""),
                     "unit_cost": cost, "cost": cost * n if cost is not None else None, "done": bool(given.get("done")), "note": note})
    motors = {x["mount_id"]: x for x in _motor_rows(places, link)}
    for s in tops:
        for c, _ in model.walk(s):
            if c["type"] in ("stage", "booster", "pod_set"):
                if c["id"] in loose and loose[c["id"]][0] > 0:
                    add(c["id"], s["id"], f"{c['name']} (weighed as a whole)", c["type"], 1, float(loose[c["id"]][0]), "", buy.get(c["id"], {}), None, of[c["id"]])
                continue
            n = max(len(places[c["id"]].instances), 1)                 # every fin, ring and cluster tube is one
            add(c["id"], s["id"], c["name"], c["type"], n, masses[c["id"]], (c.get("material") or {}).get("name", ""), buy.get(c["id"], {}), c.get("preset"), of[c["id"]], c.get("comment", ""))
            if c["id"] in motors:
                x = motors[c["id"]]
                add(f"motor:{c['id']}", s["id"], f"{x['class_designation'] or x['designation']} motor", "motor", x["tubes"], x["mass_kg"], "", buy.get(f"motor:{c['id']}", {}), None, "propulsion")
    if rocket["id"] in loose and loose[rocket["id"]][0] > 0:
        add(rocket["id"], "", f"{rocket['name']} (weighed as a whole)", "rocket", 1, float(loose[rocket["id"]][0]), "", buy.get(rocket["id"], {}), None, of[rocket["id"]])
    have = {s["id"] for s in tops}
    for e in b.get("extra") or []:
        e = Extra.model_validate(e).model_dump()
        add(f"extra:{e['id']}", e["stage"] if e["stage"] in have else "", e["name"], "extra", e["quantity"], None, "", e)
    stages = []
    for sid, nm in [*((s["id"], s["name"]) for s in tops), ("", "Whole rocket")]:
        mine = [r for r in rows if r["stage"] == sid]
        if sid or mine:
            stages.append({"id": sid, "name": nm, **_sum(mine)})
    return {"rows": rows, "stages": stages, "total": _sum(rows), "currency": b.get("currency") or ""}


def _sum(rows: list[dict]) -> dict[str, Any]:
    priced = [r for r in rows if r["cost"] is not None]
    return {"cost": sum(r["cost"] for r in priced), "unpriced": len(rows) - len(priced), "mass_kg": sum(r["mass_kg"] or 0.0 for r in rows), "rows": len(rows), "done": sum(r["done"] for r in rows)}


CSV_COLUMNS = (("stage", "Stage"), ("name", "Part"), ("type", "Kind"), ("subsystem", "Subsystem"), ("quantity", "Quantity"), ("mass_each_kg", "Mass each (kg)"), ("mass_kg", "Mass (kg)"),
               ("material", "Material"), ("supplier", "Supplier"), ("part_no", "Part number"), ("unit_cost", "Cost each"), ("cost", "Cost"), ("done", "Have it"), ("note", "Notes"))


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return repr(float(v)) if isinstance(v, float) and not float(v).is_integer() else str(int(v))
    s = str(v).replace("\r", " ").replace("\n", " ")
    return "'" + s if s.startswith(("=", "+", "-", "@", "\t")) else s                     # a spreadsheet must not read a name as a formula


def to_csv(pl: dict) -> str:
    names = {s["id"]: s["name"] for s in pl["stages"]}
    cur = f" ({pl['currency']})" if pl["currency"] else ""
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\r\n")
    w.writerow([t + (cur if k in ("unit_cost", "cost") else "") for k, t in CSV_COLUMNS])
    for r in pl["rows"]:
        w.writerow([_cell(names.get(r["stage"], "") if k == "stage" else r[k]) for k, _ in CSV_COLUMNS])
    for s in [*pl["stages"], {"name": "Total", **pl["total"]}]:
        w.writerow([_cell(x) for x in (s["name"], "Total of this stage" if s["name"] != "Total" else "Total", "", "", None, None, s["mass_kg"], "", "", "", None, s["cost"], "", "")])
    return f.getvalue()


# ================================================================================ build checklist

def _made(design: dict) -> list[dict]:
    """Steps from the parts, from the inside out: what most builds of such a rocket need. Each keeps its id (step kind + part id) through edits."""
    out: list[dict] = []
    rocket, places, _, _ = _parts(design)
    pieces = {i: len(p.instances) for i, p in places.items()}
    called = model.labels(rocket)
    all_ = [(c, p, s) for s in rocket["children"] if s["type"] == "stage" for c, p in model.walk(s)]

    def add(kind: str, c: dict, text: str) -> None:
        out.append({"id": f"{kind}:{c['id']}", "part": c["id"], "text": text, "own": False})
    for c, p, s in all_:
        n, t = called[c["id"]], c["type"]
        if t in model.FIN_TYPES and t != "tube_fins":
            add("cut", c, f"Cut {pieces[c['id']]} × {n} with the fin template")
            add("shape", c, f"Sand the edges of {n}: {({'square': 'square', 'rounded': 'rounded', 'airfoil': 'to an airfoil', 'bevelled': 'to a point'})[c['cross_section']]}")
        elif t in ("centering_ring", "bulkhead"):
            add("cut", c, f"Cut or buy {n}" + (f" ({pieces[c['id']]} pieces)" if pieces[c["id"]] > 1 else "") + " and test the fit")
        elif t == "body_tube":
            add("cut", c, f"Cut {n} to length and square its ends")
    for c, p, s in all_:
        if c["type"] == "inner_tube" and c.get("motor_mount") is not None:
            rings = [called[k["id"]] for k, q, _ in all_ if k["type"] in ("centering_ring", "engine_block") and q is not None and q["id"] in (c["id"], (p or {}).get("id"))]
            add("glue", c, f"Glue the motor mount: {called[c['id']]}" + (f" with {', '.join(rings[:6])}" if rings else ""))
        if c.get("motor_mount") is not None:
            add("retain", c, f"Fit the motor retainer to {called[c['id']]}")
    for c, p, s in all_:
        n, t = called[c["id"]], c["type"]
        if t in model.FIN_TYPES:
            add("mark", c, f"Mark the lines for {c['name']} on {(p or {}).get('name', 'the tube')} with the marking wrap")
            add("glue", c, f"Glue {n} on, square to the tube")
            if c.get("fillet_radius_m", 0) > 0:
                add("fillet", c, f"Pour the fillets of {n}")
        elif t in ("tube_coupler",):
            add("glue", c, f"Fit {n} and check that it slides")
        elif t in ("launch_lug", "rail_button"):
            add("glue", c, f"Fix {n} in line with the rocket's axis")
        elif t == "nose_cone":
            add("fit", c, f"Fit the shoulder of {n}: it must hold when shaken and come out by hand")
        elif t == "mass_component":
            add("fit", c, f"Fix {n} so that it cannot move")
        elif t == "shock_cord":
            add("tie", c, f"Tie {n} to both ends and pull on it")
        elif t in ("parachute", "streamer"):
            add("pack", c, f"Attach {n}, fold it and check that it slides out")
    r = rocket
    add("paint", r, "Paint and mark the rocket")
    add("weigh", r, "Weigh the finished rocket without its motor and find its balance point")
    add("enter", r, "Enter the measured mass and CG as overrides and check the stability margin again")
    return out


def steps(design: dict, build: dict | None = None) -> dict[str, Any]:
    """{"rows": [{id, text, done, own, part}], "done", "total", "hidden"}."""
    ck = Checklist.model_validate((build or {}).get("checklist") or {})
    done, hide = set(ck.done), set(ck.hidden)
    made = _made(design)
    rows = [{**s, "done": s["id"] in done} for s in made if s["id"] not in hide]
    rows += [{"id": s.id, "part": None, "text": s.text, "own": True, "done": s.done} for s in ck.own]
    return {"rows": rows, "done": sum(r["done"] for r in rows), "total": len(rows), "hidden": sum(s["id"] in hide for s in made)}


def state(design: dict, ml_values: dict | None, build: dict | None, limits: dict | None, launch: dict | None, liquid: dict | None = None) -> dict[str, Any]:
    """Everything the Budgets and Parts & build pages show."""
    return {"build": build or {}, "mass": mass_budget(design, ml_values, build, liquid), "impulse": impulse_budget(design, ml_values, build), "margins": margins(design, ml_values, build, limits, launch),
            "parts": parts_list(design, ml_values, build), "checklist": steps(design, build)}


def file_stem(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9 _-]", "", name).strip()[:60] or "rocket"
