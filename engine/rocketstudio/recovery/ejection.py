"""STR-14 (T24a, ADR-028): how much black powder a bay needs, whether its shear pins let go, and the vent holes of an altimeter bay.

The method's numbers are data with their sources (data/recovery/ejection.json). The black powder itself is STR-05's own function
(recovery.charge.size), so a bay gives the same grams here and on the Recovery tab.

    target(diameter, own)        the pressure to aim for: 15 psi, in a wide tube the pressure that pushes with 350 lbf, or the user's own
    size_bay(b)                  one bay: free volume, pressure, force, black powder, shear pins, what the published ground tests say
    pins(hold, force, ...)       the pins' verdict: the joint holds in flight and the charge separates it (STR-09), with two pins at least
    vents(diameter, length, n)   the hole of each port by two rules, and the drill to take
    merge(stored, patch)         the stored part (fly-day settings, "charges") after a change, checked

Stored: {"bays": {tube id: {field: value}}, "own": [{"id", "name", fields}], "vents": {"bay", "diameter_m", "length_m", "ports"}}, only what the
user entered. Nothing becomes stale through it: these are answers of the moment, not results.
"""

from __future__ import annotations

import copy
import json
import math
from functools import lru_cache
from typing import Any

from . import charge, shearpins

INCH = 0.0254
FIELDS = {"diameter_m": (0.005, 5.0), "length_m": (0.005, 20.0), "taken_m3": (0.0, 100.0), "pressure_Pa": (1000.0, 2e6), "strength_N": (0.1, 1e5), "hold_N": (0.0, 1e6)}
REQUIRED = ("diameter_m", "length_m")
OWN_MAX, NAME_MAX, PINS_MAX, PORTS_MAX = 6, 60, 64, 8
NO_PINS = "the joint holds by friction alone: it must not slide apart by the rocket's own weight, and the ground test must open it"
VERDICTS = ("ok", "two_pins_at_least", "too_few_pins", "too_many_pins", "no_count_works", "charge_too_small")


class EjectionError(ValueError):
    def __init__(self, code: str, message: str, field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = code, message, field, fix


@lru_cache(maxsize=1)
def data() -> dict:
    from ..core.appinfo import data_dir
    return json.loads((data_dir() / "recovery" / "ejection.json").read_text(encoding="utf-8"))


def label() -> str:
    return data()["label"]


# ================================================================================ the charge

def target(diameter_m: float, own_Pa: float | None = None) -> dict:
    """{"pressure_Pa", "limited_by": "pressure" | "force" | "own"} for a bore."""
    if own_Pa is not None:
        return {"pressure_Pa": float(own_Pa), "limited_by": "own"}
    c = data()["charge"]
    p = c["pressure_psi"] * charge.PSI
    widest = charge.pressure_for_force(c["force_lbf"] * charge.LBF, diameter_m)
    return {"pressure_Pa": widest, "limited_by": "force"} if widest < p else {"pressure_Pa": p, "limited_by": "pressure"}


def pins(hold_N: float | None, force_N: float, pin_N: float, f_min: float, f_max: float, count: int | None = None, hold_factor: float = shearpins.HOLD_FACTOR,
         sep_factor: float = shearpins.SEP_FACTOR) -> dict:
    """The verdict on a joint's shear pins. Without a count the smallest one that holds is proposed. hold_N None: the load in flight is not
    known, and only the separation is judged."""
    least = int(data()["charge"]["pins_at_least"])
    j = shearpins.size_joint(hold_N or 0.0, force_N, pin_N, f_min, f_max, hold_factor, sep_factor)
    lo, hi = max(least, j["n_min"]), j["n_max"]
    out = {"n_min": lo, "n_max": hi, "count": count if count is not None else (lo if lo <= hi else None), "chosen": count is not None, "hold_known": hold_N is not None, "why": "",
           "shear_all_N": None, "pressure_ratio": None}
    n = out["count"] if out["count"] is not None else lo
    out["shear_all_N"] = n * f_max * pin_N * sep_factor                         # the force that shears n of the strongest pins with the factor
    out["pressure_ratio"] = out["shear_all_N"] / force_N if force_N > 0 else None
    if hi < least:
        return {**out, "verdict": "charge_too_small", "why": f"the charge does not shear {least} pins with a factor of {sep_factor:g}: raise the pressure or take a weaker pin"}
    if lo > hi:
        return {**out, "verdict": "no_count_works", "why": f"holding in flight takes {lo} pins, the charge shears {hi}: raise the pressure or take another pin"}
    if count is None:
        return {**out, "verdict": "ok"}
    if count < least:
        return {**out, "verdict": "two_pins_at_least", "why": f"use {least} pins or more, evenly around the joint, so that it opens straight"}
    if count < lo:
        return {**out, "verdict": "too_few_pins", "why": f"{count} pins may shear in flight: {lo} hold with a factor of {hold_factor:g}"}
    if count > hi:
        return {**out, "verdict": "too_many_pins", "why": f"the charge shears {hi} pins with a factor of {sep_factor:g}, not {count}"}
    return {**out, "verdict": "ok"}


def size_bay(b: dict) -> dict:
    """b: {diameter_m, length_m, taken_m3?, pressure_Pa?, pin_id?, strength_N?, count?, hold_N?, hold_factor?, sep_factor?}."""
    d, length, taken = float(b["diameter_m"]), float(b["length_m"]), float(b.get("taken_m3") or 0.0)
    whole = charge.area(d) * length
    if taken >= whole:
        raise EjectionError("NO_VOLUME", "the packed parts take up the whole bay", "taken_m3", "the free volume is what the gas fills: enter less")
    free_length = length if taken == 0.0 else (whole - taken) / charge.area(d)
    t = target(d, b.get("pressure_Pa"))
    c = charge.size(d, free_length, t["pressure_Pa"])
    lib = {p["id"]: p for p in shearpins.load_pins()}
    pid = b.get("pin_id") or next(iter(lib))
    strength = float(b["strength_N"]) if pid == "custom" and b.get("strength_N") else lib[pid]["single_shear_N"] if pid in lib else None
    f_min, f_max = shearpins.env_factors()
    pn = pins(b.get("hold_N"), c["force_N"], strength, f_min, f_max, b.get("count"), b.get("hold_factor") or shearpins.HOLD_FACTOR, b.get("sep_factor") or shearpins.SEP_FACTOR) \
        if strength else {"verdict": None, "count": None, "why": NO_PINS if pid == "none" else "enter the pin's strength", "hold_known": b.get("hold_N") is not None}
    pn.update(pin_id=pid, pin=lib[pid]["label"] if pid in lib else "no shear pins" if pid == "none" else "your own pin", pin_N=strength, source=lib[pid]["source"] if pid in lib else "" if pid == "none" else "entered by you")
    pn["pressure_needed_Pa"] = t["pressure_Pa"] * pn["pressure_ratio"] if pn.get("pressure_ratio") and pn["pressure_ratio"] > 1.0 and pn["verdict"] != "ok" else None
    tests = data()["ground_tests"]["pairs_g"]
    more = [actual / calc for calc, actual in tests]
    return {"diameter_m": d, "length_m": length, "taken_m3": taken, "volume_m3": c["volume_m3"], "free_length_m": free_length, **t, "force_N": c["force_N"], "bp_g": c["bp_g"],
            "tests": {"low_g": c["bp_g"] * min(more), "high_g": c["bp_g"] * max(more), "count": len(tests)}, "pins": pn, "label": label()}


# ================================================================================ vent holes

def drill_of(hole_m: float) -> dict:
    """The next drill up: in steps of 1/64 in, and of 0.1 mm (0.5 mm from 10 mm on)."""
    n = max(math.ceil(hole_m / INCH * 64.0 - 1e-9), math.ceil(data()["vents"]["min_hole_in"] * 64.0))
    g = math.gcd(n, 64)
    a, b = n // g, 64 // g
    mm = hole_m * 1000.0
    step = 0.1 if mm <= 10.0 else 0.5
    k = max(math.ceil(mm / step - 1e-9), math.ceil(data()["vents"]["min_hole_in"] * 25.4 / step - 1e-9))
    return {"inch": f"{a // b}" + (f" {a % b}/{b}" if a % b else "") if a >= b else f"{a}/{b}", "inch_m": n / 64.0 * INCH, "mm": round(k * step, 1)}


def vents(diameter_m: float, length_m: float, ports: int) -> dict:
    """Each method's hole for `ports` equal holes that share one hole's area."""
    v, D, L = data()["vents"], diameter_m / INCH, length_m / INCH
    rows = []
    for m in v["methods"]:
        single = m["k"] * D * D * L if m["id"] == "manual" else m["hole_in"] * math.sqrt(math.pi / 4.0 * D * D * L / m["per_in3"])
        hole = single / math.sqrt(ports) * INCH
        rows.append({"id": m["id"], "title": m["title"], "what": m["what"], "source": m["source"], "single_m": single * INCH, "hole_m": hole, "total_area_m2": ports * math.pi / 4.0 * hole * hole, "drill": drill_of(hole)})
    return {"diameter_m": diameter_m, "length_m": length_m, "ports": ports, "volume_m3": charge.area(diameter_m) * length_m, "methods": rows, "place": v["place"], "ports_note": v["ports_note"], "label": label()}


# ================================================================================ where: the design's own bays

def _tubes(rocket: dict):
    from ..design import model
    for c, parent in model.walk(rocket):
        yield c, parent


def bays_of(design: dict | None, recovery_inputs: dict | None = None, recovery_values: dict | None = None) -> list[dict]:
    """One row per tube that holds a parachute or streamer: the bays of the Recovery tab, with its measures (its inputs, else the tube's own).
    The load on the joint in flight comes from the solved recovery; without one it is not known."""
    rocket = (design or {}).get("rocket")
    joints, solved = (recovery_inputs or {}).get("joints") or {}, {j["tube_id"]: j for j in (recovery_values or {}).get("joints") or []}
    events = {d["id"]: d.get("event") for d in (recovery_values or {}).get("devices") or []}
    out: dict[str, dict] = {}
    for c, parent in _tubes(rocket) if rocket else ():
        if c["type"] not in ("parachute", "streamer") or not parent or parent["type"] in ("rocket", "stage"):
            continue
        ji = joints.get(parent["id"]) or {}
        r = float(parent.get("outer_radius_m") or parent.get("aft_radius_m") or 0.0) - float(parent.get("thickness_m") or 0.0)
        row = out.setdefault(parent["id"], {"key": parent["id"], "name": parent.get("name") or "bay", "devices": [], "fired_by": [], "diameter_m": ji.get("bay_diameter_m") or max(2.0 * r, 1e-4),
                                            "length_m": ji.get("bay_length_m") or float(parent.get("length_m") or 0.0), "hold_N": (solved.get(parent["id"]) or {}).get("hold_load_N")})
        row["devices"].append(c.get("name") or c["type"])
        ev = events.get(c["id"]) or (c.get("deploy") or {}).get("event", "ejection")
        row["fired_by"].append({"ejection": "motor", "never": "never"}.get(ev, "electronics"))
    return list(out.values())


def vent_bays_of(design: dict | None) -> list[dict]:
    """The tubes an altimeter can sit in: those that hold one first, then the couplers, then the other tubes."""
    rocket = (design or {}).get("rocket")
    rows = []
    for c, _ in _tubes(rocket) if rocket else ():
        if c["type"] not in ("body_tube", "tube_coupler"):
            continue
        d = 2.0 * (float(c.get("outer_radius_m") or 0.0) - float(c.get("thickness_m") or 0.0))
        if d <= 0 or not c.get("length_m"):
            continue
        holds = any(k["type"] == "mass_component" and k.get("kind") in ("altimeter", "flightcomputer") for k in c.get("children") or [])
        rows.append({"key": c["id"], "name": c.get("name") or c["type"].replace("_", " "), "diameter_m": d, "length_m": float(c["length_m"]), "altimeter": holds, "coupler": c["type"] == "tube_coupler"})
    return sorted(rows, key=lambda r: (not r["altimeter"], not r["coupler"]))


# ================================================================================ what the user entered

def _check(patch: dict, where: str) -> dict:
    out = {}
    lib = {p["id"] for p in shearpins.load_pins()} | {"custom", "none"}
    for k, v in patch.items():
        if k in FIELDS:
            lo, hi = FIELDS[k]
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi):
                raise EjectionError("BAD_VALUE", f"{k.rsplit('_', 1)[0].replace('_', ' ')} must be a number from {lo:g} to {hi:g} (SI units)", k)
        elif k == "count":
            if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= PINS_MAX):
                raise EjectionError("BAD_VALUE", f"the number of pins is a whole number from 1 to {PINS_MAX}", k)
        elif k == "pin_id":
            if v is not None and v not in lib:
                raise EjectionError("UNKNOWN_PIN", f"no pin {str(v)[:40]!r}", k, "one of: " + ", ".join(sorted(lib)))
        elif k == "name" and where == "own":
            if not isinstance(v, str) or not v.strip() or len(v) > NAME_MAX:
                raise EjectionError("BAD_VALUE", f"a bay's name has 1 to {NAME_MAX} characters", k)
            v = v.strip()
        else:
            raise EjectionError("UNKNOWN_FIELD", f"no field {str(k)[:40]!r}", str(k)[:40])
        out[k] = v
    return out


def with_length(stored: dict | None, key: str, values: dict | None, length_m: float | None) -> dict | None:
    """The length is kept beside a packed volume, because "Use in Recovery" writes the shorter free length there, which must not be shortened again."""
    if not values or values.get("taken_m3") is None or values.get("length_m") is not None or ((stored or {}).get("bays") or {}).get(key, {}).get("length_m") is not None or length_m is None:
        return values
    return {**values, "length_m": length_m}


def merge(stored: dict | None, patch: dict) -> dict | None:
    """patch: {"bay": key, "values": {field: value or null} or null for all}, {"add": {...}}, {"remove": id} or {"vents": {...} or null}."""
    if not isinstance(patch, dict) or not set(patch) & {"bay", "add", "remove", "vents"}:
        raise EjectionError("BAD_PATCH", "say what to change: bay, add, remove or vents", "bay")
    new = copy.deepcopy(stored or {})
    own = new.setdefault("own", [])
    if "add" in patch:
        add = _check(patch["add"] if isinstance(patch["add"], dict) else {}, "own")
        if any(add.get(k) is None for k in REQUIRED):
            raise EjectionError("BAD_VALUE", "a bay needs its inside diameter and its length", "diameter_m")
        if len(own) >= OWN_MAX:
            raise EjectionError("TOO_MANY", f"at most {OWN_MAX} bays of your own", "add")
        n = 1 + max([int(x["id"].rsplit("-", 1)[1]) for x in own] or [0])
        own.append({"id": f"own-{n}", "name": add.pop("name", None) or f"Bay {n}", **{k: v for k, v in add.items() if v is not None}})
    if "remove" in patch:
        if not any(x["id"] == patch["remove"] for x in own):
            raise EjectionError("UNKNOWN_BAY", "no such bay of your own", "remove")
        new["own"] = own = [x for x in own if x["id"] != patch["remove"]]
    if "bay" in patch:
        key, vals = str(patch["bay"]), patch.get("values")
        mine = next((x for x in own if x["id"] == key), None)
        if vals is not None and not isinstance(vals, dict):
            raise EjectionError("BAD_PATCH", "values must be an object", "values")
        vals = _check(vals, "own" if mine is not None else "design") if vals is not None else None
        if mine is not None:
            if vals is None:
                for k in [k for k in mine if k not in ("id", "name", *REQUIRED)]:
                    mine.pop(k)
            elif any(k in vals and vals[k] is None for k in REQUIRED):
                raise EjectionError("BAD_VALUE", "a bay needs its inside diameter and its length", "diameter_m")
            else:
                mine.update(vals)
                for k in [k for k, v in mine.items() if v is None]:
                    mine.pop(k)
        else:
            bays = new.setdefault("bays", {})
            cur = {**(bays.get(key) or {}), **vals} if vals is not None else {}
            bays[key] = {k: v for k, v in cur.items() if v is not None}
            if not bays[key]:
                bays.pop(key)
    if "vents" in patch:
        v = patch["vents"]
        if v is None:
            new.pop("vents", None)
        else:
            if not isinstance(v, dict) or set(v) - {"bay", "diameter_m", "length_m", "ports"}:
                raise EjectionError("UNKNOWN_FIELD", "the vents have a bay, diameter_m, length_m and ports", "vents")
            ports, bay = v.get("ports"), v.get("bay")
            if ports is not None and (isinstance(ports, bool) or not isinstance(ports, int) or not 1 <= ports <= PORTS_MAX):
                raise EjectionError("BAD_VALUE", f"the number of holes is a whole number from 1 to {PORTS_MAX}", "ports")
            if bay is not None and (not isinstance(bay, str) or len(bay) > 64):
                raise EjectionError("BAD_VALUE", "bay is the id of a tube, or \"own\"", "bay")
            _check({k: v[k] for k in ("diameter_m", "length_m") if k in v}, "vents")
            cur = {**(new.get("vents") or {}), **v}
            if "bay" in v and v["bay"] != "own":
                cur.pop("diameter_m", None)
                cur.pop("length_m", None)
                cur.update({k: v[k] for k in ("diameter_m", "length_m") if k in v})
            new["vents"] = {k: x for k, x in cur.items() if x is not None}
    return {k: v for k, v in new.items() if v} or None


# ================================================================================ everything at once

def state(design: dict | None, recovery_inputs: dict | None, recovery_values: dict | None, stored: dict | None) -> dict:
    """What the Charge & vents tab and the packs show."""
    st, d = stored or {}, data()
    joints = (recovery_inputs or {}).get("joints") or {}
    solved = {j["tube_id"]: j for j in (recovery_values or {}).get("joints") or []}
    rows = []
    for b in bays_of(design, recovery_inputs, recovery_values):
        ji = joints.get(b["key"]) or {}
        jp = ji.get("pins") or {}
        base = {"diameter_m": b["diameter_m"], "length_m": b["length_m"], "hold_N": b["hold_N"], "pin_id": jp.get("pin_id") or ("none" if set(b["fired_by"]) <= {"motor", "never"} else None), "strength_N": jp.get("strength_N"), "count": jp.get("count"),
                "hold_factor": ji.get("hold_factor"), "sep_factor": ji.get("sep_factor")}
        rows.append({**{k: b[k] for k in ("key", "name", "devices", "fired_by")}, "source": "design", "design": {k: b[k] for k in ("diameter_m", "length_m", "hold_N")},
                     "entered": (st.get("bays") or {}).get(b["key"]) or {}, **_row({**base, **((st.get("bays") or {}).get(b["key"]) or {})}), "recovery": _in_recovery(solved.get(b["key"]))})
    for x in st.get("own") or []:
        rows.append({"key": x["id"], "name": x["name"], "devices": [], "fired_by": [], "source": "own", "design": None, "entered": {k: v for k, v in x.items() if k not in ("id", "name")}, **_row(x), "recovery": None})
    for r in rows:
        rec, same = r["recovery"], None
        if rec and r.get("bp_g") is not None and rec["bp_g"] is not None:
            pn = r["pins"]
            same = math.isclose(rec["bp_g"], r["bp_g"], rel_tol=1e-9) and (pn["pin_id"] == "none" or rec["pin_id"] == pn["pin_id"] and pn["count"] in (None, rec["count"]))
        r["same_as_recovery"] = same
    vb = vent_bays_of(design)
    sv = st.get("vents") or {}
    pick = sv.get("bay") if sv.get("bay") == "own" or any(x["key"] == sv.get("bay") for x in vb) else (vb[0]["key"] if vb else "own")
    at = next((x for x in vb if x["key"] == pick), None)
    dia, length = sv.get("diameter_m") or (at or {}).get("diameter_m"), sv.get("length_m") or (at or {}).get("length_m")
    ports = sv.get("ports") or d["vents"]["ports"]
    return {"label": label(), "read": d["read"], "sources": {"charge": d["charge"]["source"], "pins_at_least": d["charge"]["pins_source"], "ground_tests": d["ground_tests"]["source"]},
            "rule": {k: d["charge"][k] for k in ("what", "constants", "pins_at_least")} | {"pressure_Pa": d["charge"]["pressure_psi"] * charge.PSI, "force_N": d["charge"]["force_lbf"] * charge.LBF},
            "ground_tests": d["ground_tests"], "bays": rows, "own_left": OWN_MAX - len(st.get("own") or []),
            "pins": [{"id": p["id"], "label": p["label"], "strength_N": p["single_shear_N"]} for p in shearpins.load_pins()] + [{"id": "custom", "label": "Your own pin", "strength_N": None}, {"id": "none", "label": "No shear pins", "strength_N": None}],
            "vents": {"bays": vb, "bay": pick, "name": (at or {}).get("name") or "Your own numbers", "diameter_m": dia, "length_m": length, "ports": ports, "result": vents(dia, length, ports) if dia and length else None}}


def _row(b: dict) -> dict:
    """size_bay, or what is wrong with the numbers instead (a tube of the design may be too short for what the user said is packed in it)."""
    try:
        return {**size_bay(b), "error": None}
    except EjectionError as exc:
        return {"diameter_m": b["diameter_m"], "length_m": b["length_m"], "taken_m3": b.get("taken_m3") or 0.0, "bp_g": None, "error": {"message": exc.message, "field": exc.field, "fix": exc.fix}}


def _in_recovery(j: dict | None) -> dict | None:
    return None if j is None else {"pressure_Pa": j["charge"]["pressure_Pa"], "bp_g": j["charge"]["bp_g"], "kind": j["charge"].get("kind"), "pin_id": j["pins"].get("pin_id"), "count": j["pins"].get("count")}


def use(recovery_inputs: dict | None, row: dict) -> dict:
    """The recovery module's inputs with this bay's pressure, measures and pins (what the Recovery tab then solves)."""
    if row.get("source") != "design":
        raise EjectionError("NOT_IN_DESIGN", "this bay is not one of the rocket's", "bay", "only a bay of the design can be used in Recovery")
    if row.get("bp_g") is None:
        raise EjectionError("NO_VOLUME", (row.get("error") or {}).get("message") or "the bay has no charge yet", "bay")
    new = copy.deepcopy(recovery_inputs or {})
    j = new.setdefault("joints", {}).setdefault(row["key"], {})
    pn = row["pins"]
    j["charge"] = {**{k: v for k, v in (j.get("charge") or {}).items() if k != "bp_g"}, "pressure_Pa": row["pressure_Pa"], "kind": "bp"}
    if pn["pin_id"] != "none":
        j["pins"] = {k: v for k, v in {"pin_id": pn["pin_id"], "strength_N": pn["pin_N"] if pn["pin_id"] == "custom" else None, "count": pn["count"]}.items() if v is not None}
    for k, field, given in (("bay_length_m", "length_m", row["free_length_m"]), ("bay_diameter_m", "diameter_m", row["diameter_m"])):
        if field in row["entered"]:
            j[k] = given
    return new


# ================================================================================ the document

def section(doc: Any, s: dict) -> None:
    """The packs' "Ejection charges and vent holes": the calculator's own numbers, and empty lines for the ground tests."""
    from ..reports.kinds import T, count
    fmt = doc.fmt
    kpa = {"overrides": {"pressure": "kPa"}} if fmt.system == "SI" else None

    def gram(g: float, key: str, **more):                # powder is weighed in grams everywhere
        return fmt.q(g / 1000.0, "mass", key, {"unit": "g", **more})
    sec = doc.section("charges", "Ejection charges")
    sec.callout("warning", (s.get("label") or label()).capitalize() + ". Every charge here is calculated; fly only with a charge that opened this rocket on the ground.")
    rows = s.get("bays") or []
    words = {"ok": "Hold and shear", "two_pins_at_least": "Too few pins", "too_few_pins": "Too few pins", "too_many_pins": "Too many pins", "no_count_works": "No count works", "charge_too_small": "Charge too small"}
    out = []
    for i, r in enumerate(rows):
        k = f"ch.{i}"
        if r["bp_g"] is None:
            out.append([T(fmt, r["name"], f"{k}.name"), "—", "—", "—", "—", [r["error"]["message"]]])
            continue
        p = r["pins"]
        pin_text = [count(fmt, p["count"], f"{k}.count"), " × ", T(fmt, p["pin"], f"{k}.pin")] if p["count"] is not None else [T(fmt, p["pin"][:1].upper() + p["pin"][1:], f"{k}.pin")]
        out.append([T(fmt, r["name"], f"{k}.name"), [fmt.q(r["diameter_m"], "length", f"{k}.d"), " × ", fmt.q(r["length_m"], "length", f"{k}.L")], fmt.q(r["pressure_Pa"], "pressure", f"{k}.p", kpa),
                    fmt.q(r["force_N"], "thrust", f"{k}.F"), gram(r["bp_g"], f"{k}.bp"), [*pin_text, *([": ", words[p["verdict"]]] if p["verdict"] else []), *([". ", T(fmt, p["why"][:1].upper() + p["why"][1:], f"{k}.why")] if p["why"] else []),
                    *([". That takes ", fmt.q(p["pressure_needed_Pa"], "pressure", f"{k}.need", kpa)] if p["pressure_needed_Pa"] else [])]])
    if out:
        sec.table(["Bay", "Inside, length", "Pressure", "Force", "Black powder", "Shear pins"], out, [0.16, 0.2, 0.13, 0.12, 0.13, 0.26])
        if any(r["taken_m3"] for r in rows):
            sec.para("The volume of the packed parts is left out where it was entered.", style="small")
        if any(r["bp_g"] is not None and not r["pins"].get("hold_known") for r in rows):
            sec.para("The load on a joint in flight is known only for the bays of a solved recovery; for the others only the separation is checked.", style="small")
    else:
        sec.para("No bay with a parachute or streamer.")
    src = s["sources"]
    sec.para("Method: ideal gas, ", T(fmt, s["rule"]["constants"], "ch.constants"), "; ", T(fmt, s["rule"]["what"], "ch.rule"), ". Source: ", T(fmt, f"{src['charge']['author']}, {src['charge']['title']}, {src['charge']['url']}", "ch.source"), ".", style="small")
    t = s["ground_tests"]
    sec.para("Published ground tests, calculated and needed: ", *[x for i, (a, b) in enumerate(t["pairs_g"]) for x in ([", "] if i else []) + [gram(a, f"ch.t{i}.a", sig=2), " and ", gram(b, f"ch.t{i}.b", sig=2)]], ".", style="small")
    sec = doc.section("ground-tests", "Ground tests")
    sec.para("Fill in by hand: one line per test, until the bay opens cleanly every time.")
    sec.table(["Bay", "Date", "Black powder", "Pins", "Result"], [["", "", "", "", ""] for _ in range(max(4, 2 * len(out)))], [0.2, 0.16, 0.18, 0.12, 0.34])
    v = s["vents"]
    sec = doc.section("vents", "Vent holes of the altimeter bay")
    if not v["result"]:
        sec.para("No altimeter bay chosen on the Charge & vents tab.")
        return
    r = v["result"]
    sec.kv([("Bay", T(fmt, v["name"], "ch.v.name")), ("Inside, length", [fmt.q(r["diameter_m"], "length", "ch.v.d"), " × ", fmt.q(r["length_m"], "length", "ch.v.L")]), ("Holes", count(fmt, r["ports"], "ch.v.n"))], cols=2)
    sec.table(["Rule", "Each hole", "Drill", "Source"], [[T(fmt, m["title"], f"ch.v.{m['id']}.t"), fmt.q(m["hole_m"], "length", f"ch.v.{m['id']}.d"), [fmt.label(m["drill"]["inch"], f"ch.v.{m['id']}.in"), " in or ", fmt.n(m["drill"]["mm"], f"ch.v.{m['id']}.mm", 3), " mm"],
                                                              T(fmt, f"{m['source']['author']}, {m['source']['title']}", f"ch.v.{m['id']}.s")] for m in r["methods"]], [0.24, 0.16, 0.22, 0.38])
    sec.para(T(fmt, r["place"], "ch.v.place"), " ", (s.get("label") or label()).capitalize() + ".", style="small")
