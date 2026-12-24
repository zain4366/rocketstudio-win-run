"""DES-11 (T24): design aids (ADR-024 decision 5).

  fins(design, ml, target_cal)             the fin size that gives a wanted static margin at lift-off
  layout(motor, options)                   a complete vehicle around a chosen motor
  vehicle(motors, target_m, options)       motor and vehicle together for a wanted apogee: the smallest motors that do it

Every number an aid quotes is rocketstudio.design.live's for the design it returns: the same margin, rail-exit speed and apogee the strip under the
drawing shows. An aid changes nothing itself: it answers with a proposal, and the page applies it as one undo step. What cannot be reached is
refused (AidError) with the closest that can.

The proportions of `layout` are common ones for sport rockets, kept in PROPORTIONS and changed by its options: a tangent-ogive nose of 4
diameters, a motor section one motor plus 1.5 diameters long, fins of 2 diameters root chord whose span is solved for the margin. They are a start
for a design, not an optimum. The descent rates are the middle of the project's safety limits (rocketstudio.recovery.limits)."""

from __future__ import annotations

import copy
import math
from typing import Any, Callable

from . import live, massprops, model, mounts
from .materials import by_name

MARGIN_TOL = 1e-4                   # calibers, of the solver
APOGEE_TOL = 1e-3                   # share of the target, of the solver
SPAN_CAL = (0.05, 3.0)              # fin spans tried, in body diameters
SCALE = (0.2, 5.0)                  # fin sizes tried, as a share of today's
WAYS = ("span", "size")
# body tubes: (outer diameter, wall) in mm. Paper and fibreglass tubes as commonly sold for the 13 to 98 mm motor sizes
PAPER = ((24.8, 0.33), (33.7, 0.5), (41.6, 0.53), (56.3, 1.0), (66.0, 1.0), (78.7, 1.5), (101.6, 1.5), (141.0, 2.0), (193.0, 2.4))
GLASS = ((41.0, 1.4), (57.2, 1.5), (66.8, 1.5), (79.4, 1.6), (102.4, 1.6), (130.0, 2.0), (156.7, 2.5), (203.0, 3.0), (300.0, 4.0))
PAPER_UP_TO_NS = 1280.0             # up to J motors in paper and plywood, fibreglass above
PROPORTIONS = {"nose_cal": 4.0, "motor_extra_cal": 1.5, "recovery_cal": 5.0, "payload_cal": 1.5, "root_cal": 2.0, "tip_cal": 0.8, "sweep_cal": 1.0, "fin_thickness_cal": 0.035}
MOUNT_WALL_MM, MOUNT_GAP_MM, RING_MIN_MM = 1.0, 0.25, 2.0
BALLAST_SHARE = 0.45                # nose weight an answer may add, share of the lift-off mass
BALLAST_STEPS = (0.12, 0.25, 0.45)  # shares tried before the height is bracketed: a fast motor first gains height with weight, then loses it
CANDIDATES = 14                     # motor and tube pairs laid out in full
DUAL_ABOVE_M = 500.0                # drogue and main from this apogee on, a single parachute below


class AidError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", best: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.best = code, message, why, fix, field, best

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


# ================================================================================ fins for a margin

def _margin(design: dict, motors: dict | None) -> float:
    """The live numbers' margin (Mach 0.3, zero angle of attack, lift-off mass), without the flight."""
    from ..aero import barrowman as bm
    from ..aero import geometry as geo
    from ..aero import stability as st
    from ..aero.module import configuration
    stages, _ = configuration(design, None)
    r = massprops.compute(model.clone(design), motors, stages)
    m = geo.build(design, stages)
    return st.margin(bm.analyze(m, live.LIVE_MACH, 0.0)["cp_x_m"], (r.get("launch") or r["structure"])["cg_m"][0], m.ref_length)


def fin_sets(design: dict) -> list[dict]:
    return [c for c, _ in model.walk(design["rocket"]) if c["type"] in ("trapezoid_fins", "elliptical_fins", "freeform_fins")]


def _resized(design: dict, cid: str, way: str, k: float) -> dict:
    """The design with that fin set's span (or its whole outline) times k."""
    d = copy.deepcopy(design)
    c = model.find(d, cid)
    kx = k if way == "size" else 1.0
    if c["type"] == "freeform_fins":
        c["points"] = [[x * kx, y * k] for x, y in c["points"]]
    else:
        c["span_m"] *= k
        for f in ("root_chord_m", "tip_chord_m", "sweep_m"):
            if f in c:
                c[f] *= kx
    tab = c.get("tab")
    if way == "size" and tab and tab.get("length", 0) > 0:
        tab["length"] *= k
    return d


def _solve(f: Callable[[float], float], lo: float, hi: float, near: float, tol: float, samples: int = 17) -> tuple[float | None, list[tuple[float, float]]]:
    """A root of f in [lo, hi] (geometric samples, then bisection with secant steps), the one closest to `near`; and the samples."""
    if samples < 9 and lo < near < hi:                       # a start that is nearly right: a few secant steps settle it
        a, fa = near, f(near)
        b = near * 1.03
        for _ in range(6):
            if not math.isfinite(fa) or abs(fa) <= tol:
                break
            fb = f(b)
            if not math.isfinite(fb) or fb == fa:
                break
            a, fa, b = b, fb, min(max(b - fb * (b - a) / (fb - fa), b * 0.6), b * 1.7)
        if math.isfinite(fa) and abs(fa) <= tol and lo <= a <= hi:
            return a, [(a, fa)]
    xs = [lo * (hi / lo) ** (i / (samples - 1)) for i in range(samples)]
    if lo < near < hi:
        xs = sorted({*xs, near})
    pts = [(x, f(x)) for x in xs]
    found = []
    for (a, fa), (b, fb) in zip(pts, pts[1:]):
        if not (math.isfinite(fa) and math.isfinite(fb)):
            continue
        if fa == 0:
            found.append(a)
            continue
        if fa * fb > 0:
            continue
        x = b
        for i in range(80):
            x = a - fa * (b - a) / (fb - fa) if i % 3 and fb != fa else (a + b) / 2
            fx = f(x)
            if abs(fx) <= tol or b - a < 1e-12:
                break
            if fa * fx < 0:
                b, fb = x, fx
            else:
                a, fa = x, fx
        found.append(x)
    if pts and pts[-1][1] == 0:
        found.append(pts[-1][0])
    return (min(found, key=lambda x: abs(math.log(x / near))) if found else None), pts


def fins(design: dict, ml_values: dict | None, target_cal: float, fin_id: str | None = None, way: str = "span", samples: int = 17) -> dict[str, Any]:
    """The size of one fin set that gives `target_cal` calibers at lift-off. {"design", "commands", "before", "after", "fin", "scale", "motors"}."""
    if way not in WAYS:
        raise AidError("BAD_WAY", f"change the fins' {' or '.join(WAYS)}", field="way")
    if not math.isfinite(target_cal) or not -5.0 <= target_cal <= 20.0:
        raise AidError("BAD_TARGET", "the margin wanted must be between -5 and 20 calibers", fix="most rockets fly best with 1 to 2.5", field="target_cal")
    sets = fin_sets(design)
    if not sets:
        raise AidError("NO_FINS", "the rocket has no fins to size", "this aid changes the size of one fin set", "add a set of fins", "fin_id")
    if fin_id is None:                                       # the set that carries the most lift: the rearmost of the largest
        fin_id = max(sets, key=lambda c: massprops.fin_planform(c).area * c["fin_count"])["id"]
    fin = next((c for c in sets if c["id"] == fin_id), None)
    if fin is None:
        raise AidError("NOT_FINS", "choose a trapezoidal, elliptical or freeform fin set", field="fin_id")
    if fin.get("locked"):
        raise AidError("LOCKED", f"'{fin['name']}' is locked", "locked parts cannot be changed", "unlock it first (lock icon in the tree)", "fin_id")
    motors = mounts.link(design, ml_values)["motors"] or None
    from ..aero import geometry as geo
    dia = geo.build(design).ref_length
    span = massprops.fin_planform(fin).span
    if not span > 0 or not dia > 0:
        raise AidError("BAD_FINS", f"'{fin['name']}' has no span to change", "", "give it a span first", "fin_id")
    before = _margin(design, motors)
    lo, hi = SCALE if way == "size" else (SPAN_CAL[0] * dia / span, SPAN_CAL[1] * dia / span)
    k, pts = _solve(lambda s: _margin(_resized(design, fin_id, way, s), motors) - target_cal, min(lo, 1.0), max(hi, 1.0), 1.0, MARGIN_TOL, samples)
    ok = [(s, m + target_cal) for s, m in pts if math.isfinite(m)]
    if k is None:
        if not ok:
            raise AidError("NO_MARGIN", "the rocket has no static margin to size for", "its centre of pressure is not defined", "give it a nose cone and fins", "target_cal")
        s, m = min(ok, key=lambda p: abs(p[1] - target_cal))
        what = f"a span of {s * span * 1000:.0f} mm" if way == "span" else f"fins {s:.2f} times today's size"
        raise AidError("OUT_OF_REACH", f"a margin of {target_cal:.2f} calibers cannot be reached by changing '{fin['name']}' alone",
                       f"the closest is {m:.2f} calibers with {what}",
                       "add nose weight, move the fins aft, or add a fin set" if m < target_cal else "take nose weight off, or move the fins forward", "target_cal",
                       {"margin_cal": m, "scale": s})
    out = _resized(design, fin_id, way, k)
    c = model.find(out, fin_id)
    paths = ["points"] if c["type"] == "freeform_fins" else ["span_m", *(p for p in ("root_chord_m", "tip_chord_m", "sweep_m") if way == "size" and p in c)]
    if way == "size" and (c.get("tab") or {}).get("length", 0) > 0:
        paths.append("tab.length")
    cmds = [{"op": "set", "ids": [fin_id], "path": p, "value": c["tab"]["length"] if p == "tab.length" else copy.deepcopy(c[p])} for p in paths]
    return {"design": out, "commands": cmds, "fin": {"id": fin_id, "name": fin["name"]}, "scale": k, "way": way, "before": {"margin_cal": before, "span_m": span},
            "after": {"margin_cal": _margin(out, motors), "span_m": massprops.fin_planform(c).span}, "motors": bool(motors), "target_cal": target_cal}


# ================================================================================ a vehicle around a motor

def options(raw: dict | None = None, limits: dict | None = None) -> dict[str, Any]:
    """The aids' options with their defaults; AidError names a bad one. `limits`: the project's safety limits (recovery.limits.resolve)."""
    from ..recovery.limits import DEFAULTS
    lim = limits or DEFAULTS
    st = lim["stability"]
    o: dict[str, Any] = {"margin_cal": min(max(1.5, st["min_cal"]), st["max_cal"]), "payload_kg": 0.0, "payload_length_m": 0.0, "diameter_m": None, "fin_count": 3,
                         "material": "auto", "recovery": "auto", "main_altitude_m": 200.0, "rail_length_m": 1.5, "elevation_m": 0.0, "inclination_deg": 90.0,
                         "heading_deg": 0.0, "ballast_kg": 0.0, "electronics_kg": 0.0}
    rng = {"margin_cal": (0.5, 5.0), "payload_kg": (0.0, 200.0), "payload_length_m": (0.0, 5.0), "diameter_m": (0.01, 1.0), "fin_count": (3, 6),
           "main_altitude_m": (50.0, 1500.0), "rail_length_m": (0.3, 30.0), "elevation_m": (-430.0, 9000.0), "inclination_deg": (60.0, 90.0), "heading_deg": (0.0, 360.0),
           "ballast_kg": (0.0, 200.0), "electronics_kg": (0.0, 50.0)}
    for k, v in (raw or {}).items():
        if k not in o:
            raise AidError("BAD_OPTION", f"unknown option {str(k)[:40]!r}", field=str(k)[:40])
        if v is None:
            continue
        if k in rng:
            lo, hi = rng[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise AidError("BAD_OPTION", f"{k.rsplit('_', 1)[0].replace('_', ' ')} must be between {lo:g} and {hi:g}", field=k)
        elif k == "material" and v not in ("auto", "paper", "glass") or k == "recovery" and v not in ("auto", "single", "dual"):
            raise AidError("BAD_OPTION", f"unknown {k} {str(v)[:30]!r}", field=k)
        o[k] = int(v) if k == "fin_count" else v
    o["min_rail_exit_m_s"] = lim["rail_exit"]["min_m_s"] if lim["rail_exit"].get("enabled", True) else 0.0
    m, d = lim["main_descent"], lim["drogue_descent"]
    o["main_rate_m_s"] = (m["min_m_s"] + m["max_m_s"]) / 2
    o["drogue_rate_m_s"] = (d["min_m_s"] + d["max_m_s"]) / 2
    return o


def motor_info(rec: dict) -> dict[str, Any]:
    """What an aid needs of a motor library record; AidError when the file does not say it."""
    st = rec.get("stats") or {}
    for k in ("diameter_m", "length_m", "total_mass_kg", "propellant_mass_kg"):
        if not isinstance(rec.get(k), (int, float)) or not rec[k] > 0:
            raise AidError("MOTOR_DATA", f"{rec.get('designation')}: the motor's file does not give its {k.rsplit('_', 1)[0].replace('_', ' ')}", "a vehicle cannot be sized without it",
                           "choose another motor", "motor")
    return {"key": rec["key"], "designation": rec["designation"], "manufacturer": rec.get("manufacturer", ""), "class": st.get("class"), "diameter_m": rec["diameter_m"],
            "length_m": rec["length_m"], "total_mass_kg": rec["total_mass_kg"], "propellant_mass_kg": rec["propellant_mass_kg"], "impulse_Ns": st["total_impulse_Ns"],
            "burn_s": st["burn_time_s"], "thrust_N": st["average_thrust_N"]}


def motor_values(rec: dict, mount_id: str) -> dict:
    """The solved motor configuration of one motor in one mount, as the live numbers read it (mounts.link)."""
    st = rec["stats"]
    return {"active": "default", "configurations": [{"id": "default", "name": "Default", "class": st.get("class"), "total_impulse_Ns": st["total_impulse_Ns"], "stages": [{"mounts": [
        {"name": mount_id, "count": 1, "designation": rec["designation"], "class_designation": st.get("designation"), "total_mass_kg": rec["total_mass_kg"],
         "propellant_mass_kg": rec["propellant_mass_kg"], "length_m": rec["length_m"], "diameter_m": rec["diameter_m"], "thrust_curve": rec["points"], "ignition_delay_s": 0.0}]}]}]}


def _bore(mi: dict) -> float:
    """The smallest inside diameter a tube needs: motor, its tube and a ring that can be glued."""
    return mi["diameter_m"] + 2 * (MOUNT_WALL_MM + MOUNT_GAP_MM + RING_MIN_MM) / 1000


def tube_sizes(mi: dict, o: dict) -> list[tuple[float, float, str]]:
    """(outer diameter, wall, material) of the tubes a motor fits in, smallest first; the diameter asked for alone when one was."""
    kind = o["material"] if o["material"] != "auto" else ("paper" if mi["impulse_Ns"] <= PAPER_UP_TO_NS else "glass")
    table = PAPER if kind == "paper" else GLASS
    need = _bore(mi)
    if o["diameter_m"] is not None:
        d = o["diameter_m"]
        wall = min(table, key=lambda t: abs(t[0] / 1000 - d))[1] / 1000
        if d - 2 * wall < need - 1e-9:
            raise AidError("MOTOR_TOO_WIDE", f"{mi['designation']} does not fit in a tube of {d * 1000:.0f} mm", f"with its mount it needs {(need + 2 * wall) * 1000:.0f} mm",
                           "choose a wider body or a slimmer motor", "diameter_m")
        return [(d, wall, kind)]
    out = [(d / 1000, w / 1000, kind) for d, w in table if (d - 2 * w) / 1000 >= need]
    if not out:                                              # wider than any tube in the table: one made to fit
        d = need + 0.02
        out = [(d, 0.004, kind)]
    return out


def _r(x: float, step: float = 0.001) -> float:
    """Up to a whole millimetre, so the numbers of a proposal can be cut with a ruler."""
    return round(math.ceil(round(x / step, 9)) * step, 9)


def _tree(mi: dict, o: dict, tube: tuple[float, float, str], apogee_m: float, burnout_kg: float) -> tuple[dict, str, str]:
    """(design, mount id, fin set id) for one motor in one tube; burnout_kg sizes the parachutes."""
    from ..recovery.descent import diameter_for_rate
    p = PROPORTIONS
    D, wall, kind = tube
    R, ri = D / 2, D / 2 - wall
    paper = kind == "paper"
    body_mat = by_name("Cardboard, 0.689 g/cm3, bulk" if paper else "Fiberglass, G12, filament wound tube, bulk")
    nose_mat = by_name("Polystyrene, cast, bulk" if paper else "Fiberglass, G12, filament wound generic, bulk")
    ply = by_name("Plywood, Baltic birch, bulk")
    fin_mat = ply if paper else by_name("Fiberglass, G10, bulk")
    dual = o["recovery"] == "dual" or o["recovery"] == "auto" and apogee_m > DUAL_ABOVE_M
    t_mount = MOUNT_WALL_MM / 1000
    r_mount = mi["diameter_m"] / 2 + MOUNT_GAP_MM / 1000 + t_mount
    mount_L = _r(mi["length_m"])
    ring_t = 0.003 if D < 0.06 else 0.006
    rho = 1.225 * math.exp(-o["elevation_m"] / 8500.0)
    chute = diameter_for_rate(burnout_kg, o["main_rate_m_s"], 0.8, rho)
    pack = lambda d: min(max(2.2e-4 * math.pi * d * d / 4 / (math.pi * (0.8 * ri) ** 2), 0.5 * ri), 3.0 * D)        # noqa: E731 - cloth and lines, loosely folded

    def c(type_: str, name: str, **f) -> dict:
        return {"id": model.new_id(), "type": type_, "name": name, "children": [], **f}

    def at(method: str, offset: float) -> dict:
        return {"method": method, "offset": offset}
    nose = c("nose_cone", "Nose cone", length_m=_r(p["nose_cal"] * D), shape="ogive", shape_param=1.0, aft_radius_m=R, thickness_m=max(0.002, D / 50), material=nose_mat,
             aft_shoulder={"radius": ri - 0.0003, "length": _r(D), "thickness": max(0.0015, D / 60), "capped": True})
    if o["ballast_kg"] > 0:                                    # in the shoulder, against its cap, where an eye bolt holds it
        nose["children"].append(c("mass_component", "Nose weight", mass_kg=o["ballast_kg"], packed_length_m=0.02, packed_radius_m=0.6 * ri, position=at("bottom", 0.0)))
    pay_L = max(o["payload_length_m"], p["payload_cal"] * D if o["payload_kg"] > 0 else 0.0)
    rec_L = max(p["recovery_cal"] * D, pack(chute) + (0.6 * D if dual else 0.0) + 2.0 * D)
    front = c("body_tube", "Upper tube" if dual else "Body tube", outer_radius_m=R, thickness_m=wall, material=body_mat, length_m=0.0)
    aft = front
    cord = by_name("Nylon Cord, tubular, 9/16 in., 1500 lb" if D > 0.07 else "Nylon Paracord, 550 lb, 4 mm dia.")
    silk = by_name("Ripstop nylon")

    def para(name: str, d: float, off: float, dep: dict) -> dict:
        return c("parachute", name, diameter_m=round(d, 3), cd=0.8, cd_auto=False, material=silk, line_count=8, line_length_m=round(1.2 * d, 3), line_material=by_name("Nylon Paracord, 110 lb, 1/16 in. dia."),
                 packed_length_m=pack(d), packed_radius_m=0.8 * ri, position=at("top", off), deploy=dep)
    x = _r(D) + 0.005                                           # behind the nose's shoulder
    if o["payload_kg"] > 0:
        front["children"].append(c("mass_component", "Payload", kind="payload", mass_kg=o["payload_kg"], packed_length_m=pay_L, packed_radius_m=0.8 * ri, position=at("top", x)))
        x += pay_L + 0.005
    if dual:
        front["children"].append(para("Main parachute", chute, x, {"event": "altitude", "altitude_m": o["main_altitude_m"], "delay_s": 0.0}))
        front["children"].append(c("shock_cord", "Shock cord, main", cord_length_m=round(max(3 * p["nose_cal"] * D, 2.0), 2), material=cord, packed_length_m=0.5 * D, packed_radius_m=0.7 * ri,
                                   position=at("top", x + pack(chute))))
        bay = _r(max(3.0 * D, 0.15))
        front["length_m"] = _r(x + pack(chute) + 0.5 * D + bay / 2 + 0.01)
        aft = c("body_tube", "Motor tube", outer_radius_m=R, thickness_m=wall, material=body_mat, length_m=0.0)
        drogue = diameter_for_rate(burnout_kg, o["drogue_rate_m_s"], 0.8, rho)
        coupler = c("tube_coupler", "Electronics bay", outer_radius_m=ri, outer_radius_auto=True, thickness_m=max(wall, 0.001), length_m=bay, material=body_mat, position=at("bottom", bay / 2))
        coupler["children"] += [c("mass_component", "Altimeter and battery", kind="altimeter", mass_kg=o["electronics_kg"] or 0.12 + 1.2 * D, packed_length_m=0.6 * bay, packed_radius_m=0.5 * ri,
                                  position=at("middle", 0.0))]
        front["children"].append(coupler)
        front["children"] += [c("bulkhead", "Bay lid, front", outer_radius_m=ri, outer_radius_auto=True, length_m=ring_t, material=ply, position=at("bottom", -bay / 2)),
                              ]
        x = bay / 2 + ring_t + 0.005
        aft["children"].append(c("bulkhead", "Bay lid, rear", outer_radius_m=ri, outer_radius_auto=True, length_m=ring_t, material=ply, position=at("top", bay / 2)))
        aft["children"].append(para("Drogue", max(drogue, 0.15), x, {"event": "apogee", "altitude_m": 0.0, "delay_s": 0.0}))
        aft["children"].append(c("shock_cord", "Shock cord, drogue", cord_length_m=round(max(5 * p["nose_cal"] * D, 3.0), 2), material=cord, packed_length_m=0.5 * D, packed_radius_m=0.7 * ri,
                                 position=at("top", x + pack(max(drogue, 0.15)))))
        aft["length_m"] = _r(x + pack(max(drogue, 0.15)) + 0.5 * D + p["motor_extra_cal"] * D + mount_L)
    else:
        front["children"].append(para("Parachute", chute, x, {"event": "ejection" if o["electronics_kg"] <= 0 else "apogee", "altitude_m": 200.0, "delay_s": 0.0}))
        front["children"].append(c("shock_cord", "Shock cord", cord_length_m=round(max(3 * p["nose_cal"] * D, 1.0), 2), material=cord, packed_length_m=0.5 * D, packed_radius_m=0.7 * ri,
                                   position=at("top", x + pack(chute))))
        if o["electronics_kg"] > 0:
            front["children"].append(c("mass_component", "Altimeter and battery", kind="altimeter", mass_kg=o["electronics_kg"], packed_length_m=0.5 * D, packed_radius_m=0.5 * ri,
                                       position=at("top", x + pack(chute) + 0.5 * D)))
        front["length_m"] = _r(x + rec_L + p["motor_extra_cal"] * D + mount_L)
    mount = c("inner_tube", "Motor mount", length_m=mount_L, outer_radius_m=r_mount, thickness_m=t_mount, material=body_mat, position=at("bottom", 0.0),
              motor_mount=copy.deepcopy(model.MOTOR_MOUNT))
    aft["children"].append(mount)
    n_ring = 2 if mount_L < 0.35 else 3
    for i in range(n_ring):                                     # clear of the fins' root: at the front, the rear and, for a long mount, the middle
        off = -(0.006 + i * (mount_L - 0.012 - ring_t) / (n_ring - 1))
        aft["children"].append(c("centering_ring", f"Centering ring {i + 1}", outer_radius_m=ri, outer_radius_auto=True, inner_radius_m=r_mount, inner_radius_auto=True, length_m=ring_t,
                                 material=ply, position=at("bottom", off)))
    root, tip, sweep = _r(p["root_cal"] * D), _r(p["tip_cal"] * D), _r(p["sweep_cal"] * D)
    fin = c("trapezoid_fins", "Fins", fin_count=o["fin_count"], root_chord_m=root, tip_chord_m=tip, sweep_m=sweep, span_m=_r(D), thickness_m=max(_r(p["fin_thickness_cal"] * D, 0.0005), 0.002),
            cross_section="rounded" if paper else "airfoil", material=fin_mat, position=at("bottom", -0.005))
    aft["children"].append(fin)
    if paper and D < 0.06:
        aft["children"].append(c("launch_lug", "Launch lug", length_m=_r(1.2 * D), outer_radius_m=0.0045, thickness_m=0.0005, material=body_mat, angle_offset_rad=math.pi / o["fin_count"], position=at("middle", 0.0)))
    else:
        sep = _r(max(aft["length_m"] / 2, 2 * D))
        aft["children"].append(c("rail_button", "Rail buttons", outer_diameter_m=0.0111, inner_diameter_m=0.0064, height_m=0.0095, base_height_m=0.002, flange_height_m=0.0024, instance_count=2,
                                 instance_separation_m=sep, material=by_name("Nylon, bulk"), angle_offset_rad=math.pi / o["fin_count"],
                                 position=at("top", aft["length_m"] - sep - 0.02)))
    st = c("stage", "Sustainer")
    st["children"] = [nose, front] + ([aft] if aft is not front else [])
    rocket = c("rocket", f"{mi['designation']} rocket"[:60])
    rocket["children"] = [st]
    return {"schema": model.SCHEMA, "rocket": model.normalize(rocket), "configurations": [], "source": {"kind": "new"}}, mount["id"], fin["id"]


def _launch(o: dict) -> dict:
    return {"rail_length_m": o["rail_length_m"], "inclination_deg": o["inclination_deg"], "heading_deg": o["heading_deg"], "elevation_m": o["elevation_m"]}


def _lay(rec: dict, mi: dict, o: dict, tube: tuple[float, float, str], start: dict | None = None) -> dict[str, Any]:
    """One full layout: parachutes sized for its own burnout mass, the fins' span solved for the margin (then up to a whole millimetre).
    `start`: a layout of the same motor and body to begin from."""
    ref = None
    apogee, burnout = 2 * DUAL_ABOVE_M, mi["total_mass_kg"] * 2 + o["payload_kg"]
    if start is not None:
        ref = model.find(start["design"], start["fin_id"])["span_m"]
        apogee, burnout = start["live"]["apogee"]["apogee_m"], start["live"]["mass"]["launch_kg"] - mi["propellant_mass_kg"] + o["ballast_kg"] - start["options"]["ballast_kg"]
    single = False
    for _ in range(6):                                         # the parachutes and the kind of recovery follow the flight, which follows them
        d, mount, fin = _tree(mi, o, tube, apogee, burnout)
        ml = motor_values(rec, mount)
        if ref is not None:
            model.find(d, fin)["span_m"] = ref
        a = fins(d, ml, o["margin_cal"], fin, "span", 17 if ref is None else 5)
        d = a["design"]
        f = model.find(d, fin)
        f["span_m"] = max(_r(f["span_m"]), 0.005)
        r = live.compute(d, ml, launch=_launch(o))
        new = float(r["mass"]["launch_kg"]) - mi["propellant_mass_kg"]
        low = single or r["apogee"]["apogee_m"] <= DUAL_ABOVE_M   # once single, single: a second parachute's weight could turn it back again
        same = abs(new - burnout) < 1e-3 * new and low == (apogee <= DUAL_ABOVE_M)
        single, apogee, burnout, ref = low, DUAL_ABOVE_M if low else r["apogee"]["apogee_m"], new, f["span_m"]
        if same:
            break
    return {"design": d, "mount_id": mount, "fin_id": fin, "live": r, "ml": ml, "tube": tube, "motor": mi, "options": o}


def checks(x: dict) -> dict[str, bool]:
    """Does the motor go in, is it stable, is it fast enough at the end of the rail (the project's limits)?"""
    d, mi, o, r = x["design"], x["motor"], x["options"], x["live"]
    mount = model.find(d, x["mount_id"])
    parent = next(p for c, p in model.walk(d["rocket"]) if c["id"] == x["mount_id"])
    from .checks import check
    warn = [w for w in check(model.clone(d)) if w["code"] in ("INNER_TOO_WIDE", "OUTSIDE_PARENT", "FINS_PAST_END", "SHOULDER_FIT", "RADIUS_STEP", "ZERO_SIZE", "RING_NO_WIDTH")]
    return {"motor_fits": massprops.inner_radius(mount) * 2 >= mi["diameter_m"] and mount["length_m"] <= parent["length_m"] and not warn,
            "stable": r["margin_cal"] is not None and r["margin_cal"] >= min(o["margin_cal"], 1.0) - 1e-9, "rail_exit_ok": r["apogee"]["rail_exit_speed_m_s"] >= o["min_rail_exit_m_s"]}


def _summary(x: dict) -> dict[str, Any]:
    r, o, mi = x["live"], x["options"], x["motor"]
    d = x["design"]
    chutes = [{"name": c["name"], "diameter_m": c["diameter_m"]} for c, _ in model.walk(d["rocket"]) if c["type"] == "parachute"]
    fin = model.find(d, x["fin_id"])
    return {"motor": {k: mi[k] for k in ("key", "designation", "manufacturer", "class", "diameter_m", "length_m", "impulse_Ns")}, "diameter_m": r["diameter_m"], "length_m": r["length_m"],
            "launch_mass_kg": float(r["mass"]["launch_kg"]), "margin_cal": r["margin_cal"], "apogee_m": r["apogee"]["apogee_m"], "max_mach": r["apogee"]["max_mach"],
            "rail_exit_m_s": r["apogee"]["rail_exit_speed_m_s"], "thrust_to_weight": float(mi["thrust_N"] / (r["mass"]["launch_kg"] * 9.80665)), "ballast_kg": o["ballast_kg"],
            "span_m": fin["span_m"], "material": x["tube"][2], "parachutes": chutes, "checks": checks(x)}


def _why_not(x: dict) -> AidError | None:
    ck, r, o, mi = checks(x), x["live"], x["options"], x["motor"]
    if not ck["motor_fits"]:
        return AidError("NO_FIT", f"{mi['designation']} could not be fitted", "its parts do not go together at this diameter", "choose a wider body", "diameter_m")
    if not ck["rail_exit_ok"]:
        v, need = r["apogee"]["rail_exit_speed_m_s"], o["min_rail_exit_m_s"]
        L = o["rail_length_m"] * (need / max(v, 0.1)) ** 2
        return AidError("SLOW_OFF_THE_RAIL", f"{mi['designation']} leaves the rail at {v:.1f} m/s; the limit is {need:.1f} m/s", f"the vehicle weighs {r['mass']['launch_kg']:.2f} kg at lift-off",
                        f"use a rail of about {L:.1f} m, a lighter payload, or a motor with more thrust" if L <= 8 else "take a lighter payload or a motor with more thrust", "motor", _summary(x))
    if not ck["stable"]:
        return AidError("UNSTABLE", f"the margin stays at {r['margin_cal']:.2f} calibers", "", "ask for a smaller margin or a longer vehicle", "margin_cal", _summary(x))
    return None


def layout(rec: dict, raw: dict | None = None, limits: dict | None = None) -> dict[str, Any]:
    """A vehicle around one motor: {"design", "mount_id", "motor_key", "summary"}; refused when the rocket cannot leave the rail fast enough."""
    o = options(raw, limits)
    mi = motor_info(rec)
    x = _lay(rec, mi, o, tube_sizes(mi, o)[0])
    bad = _why_not(x)
    if bad is not None:
        raise bad
    return {"design": x["design"], "mount_id": x["mount_id"], "motor_key": mi["key"], "summary": _summary(x)}


# ================================================================================ motor and vehicle for an apogee

def guess(mi: dict, o: dict, tube: tuple[float, float, str]) -> tuple[float, float]:
    """(apogee, lift-off mass) from the closed-form boost and coast of constant thrust, drag and mass (Fehskens-Malewicki). Used only to choose which
    pairs to lay out in full."""
    D, wall, kind = tube
    L = PROPORTIONS["nose_cal"] * D + 11 * D + mi["length_m"]
    rho_w = 700.0 if kind == "paper" else 1850.0
    m0 = mi["total_mass_kg"] + o["payload_kg"] + o["ballast_kg"] + math.pi * D * wall * L * rho_w * 1.7 + 0.15 * D / 0.05 * (1 if kind == "paper" else 1.6)
    g, k = 9.80665, 0.5 * 1.2 * 0.55 * math.pi * D * D / 4
    m = m0 - mi["propellant_mass_kg"] / 2
    a = mi["impulse_Ns"] / mi["burn_s"] - m * g
    if a <= 0:
        return 0.0, m0
    q = math.sqrt(a / k)
    v = q * math.tanh(k * q * mi["burn_s"] / m)
    y1 = -m / (2 * k) * math.log(max((a - k * v * v) / a, 1e-300))
    mc = m0 - mi["propellant_mass_kg"]
    return y1 + mc / (2 * k) * math.log1p(k * v * v / (mc * g)), m0


def vehicle(motors: list[dict], target_m: float, raw: dict | None = None, limits: dict | None = None, answers: int = 3, progress: Callable[[float, str], None] | None = None,
            cancelled: Callable[[], bool] | None = None) -> dict[str, Any]:
    """The smallest motors, each with a vehicle, that reach `target_m`: {"answers": [{"design", "mount_id", "motor_key", "summary"}], "tried", "motors"}.
    Each answer is laid out in full; nose weight trims its apogee to the target."""
    if not isinstance(target_m, (int, float)) or not math.isfinite(target_m) or not 20.0 <= target_m <= 60000.0:
        raise AidError("BAD_TARGET", "the apogee wanted must be between 20 m and 60 km", fix="type the height above the launch site", field="target_m")
    o = options(raw, limits)
    pairs, usable, too_wide = [], 0, 0
    for rec in motors:
        try:
            mi = motor_info(rec)
            sizes = tube_sizes(mi, o)[:3]
        except AidError as exc:
            too_wide += exc.code == "MOTOR_TOO_WIDE"
            continue
        usable += 1
        for t in sizes:
            h, m = guess(mi, o, t)
            if mi["thrust_N"] / (m * 9.80665) >= 2.0:
                pairs.append((h, mi["impulse_Ns"], t[0], rec, mi, t))
    if not usable:
        raise AidError("NO_MOTORS", "no motor to choose from" + (" fits this body" if too_wide else ""), "each needs a file with its size and masses", "widen the motor filter or the body", "motors")
    # smallest impulse first. The closed form is rough: its ratio to the full flight is learned from each pair laid out, and pairs it then puts too low
    # are passed over
    order = sorted((p for p in pairs if 0.5 * target_m <= p[0] <= 8.0 * target_m), key=lambda p: (p[1], p[2])) or sorted(pairs, key=lambda p: abs(math.log(max(p[0], 1.0) / target_m)))[:4]
    if o["recovery"] == "auto":
        o["recovery"] = "dual" if target_m > DUAL_ABOVE_M else "single"
    out: list[dict] = []
    closest: tuple[float, dict] | None = None
    tried, last_bad = 0, None
    seen: set[str] = set()
    ratios: list[float] = []
    for h, _, _, rec, mi, t in order:
        if cancelled and cancelled():
            raise AidError("CANCELLED", "stopped")
        if mi["key"] in seen:                                   # one body per motor: its smallest that works
            continue
        ratio = sorted(ratios)[len(ratios) // 2] if ratios else 1.0
        if ratios and tried >= 3 and h * ratio < 0.85 * target_m:
            continue
        if tried >= CANDIDATES:
            break
        if progress:
            progress(tried / CANDIDATES, f"{mi['designation']} in a {t[0] * 1000:.0f} mm body")
        tried += 1
        try:
            x = _trim(rec, mi, o, t, target_m, lambda real, h=h: ratios.append(real / max(h, 1.0)))
        except AidError as exc:
            last_bad = exc
            if exc.best and exc.best.get("apogee_m") and exc.code in ("TOO_LOW", "TOO_HIGH", "NO_TRIM"):
                gap = abs(math.log(exc.best["apogee_m"] / target_m))
                if closest is None or gap < closest[0]:
                    closest = (gap, exc.best)
            continue
        seen.add(mi["key"])
        out.append({"design": x["design"], "mount_id": x["mount_id"], "motor_key": mi["key"], "summary": _summary(x)})
        if len(out) >= answers:
            break
    if not out:
        why = ""
        if closest is not None:
            b = closest[1]
            why = f"the closest is {b['apogee_m']:.0f} m with {b['motor']['designation']} in a {b['diameter_m'] * 1000:.0f} mm body"
        elif last_bad is not None:
            why = last_bad.message
        elif pairs:
            why = f"the motors to choose from reach {min(p[0] for p in pairs):.0f} to {max(p[0] for p in pairs):.0f} m by a first estimate"
        raise AidError("OUT_OF_REACH", f"no motor to choose from takes this vehicle to {target_m:.0f} m", why,
                       "take in more motors, change the payload or the body diameter, or aim for another height", "target_m", closest[1] if closest else None)
    return {"answers": out, "tried": tried, "motors": usable, "target_m": target_m}


def _trim(rec: dict, mi: dict, o: dict, tube: tuple, target_m: float, learn: Callable[[float], None]) -> dict:
    """The layout whose apogee is the target, by nose weight between none and BALLAST_SHARE of the lift-off mass."""
    def h_of(x: dict) -> float:
        return x["live"]["apogee"]["apogee_m"]

    def at(b: float, near: dict | None) -> dict:
        return _lay(rec, mi, {**o, "ballast_kg": round(float(o["ballast_kg"] + b), 4)}, tube, near)
    x0 = at(0.0, None)
    learn(h_of(x0))
    bad = _why_not(x0)
    if bad is not None:
        raise bad
    if abs(h_of(x0) / target_m - 1) <= APOGEE_TOL:
        return x0
    m0 = float(x0["live"]["mass"]["launch_kg"])
    tried = [(0.0, x0)]
    pair = None
    for share in BALLAST_STEPS:
        x = at(m0 * share / (1 - share), tried[-1][1])
        tried.append((m0 * share / (1 - share), x))
        if (h_of(tried[-2][1]) - target_m) * (h_of(x) - target_m) <= 0:
            pair = tried[-2:]
            break
        if h_of(x) < h_of(tried[-2][1]) and h_of(x) < target_m:      # past the best weight, and too low
            break
        if _why_not(x) is not None:
            break
    if pair is None:
        near = min(tried, key=lambda p: abs(math.log(h_of(p[1]) / target_m)))
        code = "TOO_LOW" if h_of(near[1]) < target_m else "TOO_HIGH"
        raise AidError(code, f"{mi['designation']} reaches {h_of(near[1]):.0f} m" + (f" with {near[0]:.2f} kg of nose weight" if near[0] else ""), best=_summary(near[1]))
    (a, xa), (b, xb) = pair
    x = xa if abs(h_of(xa) - target_m) < abs(h_of(xb) - target_m) else xb
    fa, fb = h_of(xa) - target_m, h_of(xb) - target_m
    for i in range(30):
        if abs(h_of(x) / target_m - 1) <= APOGEE_TOL or b - a < 2e-4:
            break
        s = a - fa * (b - a) / (fb - fa) if i % 3 != 2 else (a + b) / 2
        x = at(s, x)
        f = h_of(x) - target_m
        if f * fa > 0:
            a, fa = s, f
        else:
            b, fb = s, f
    if abs(h_of(x) / target_m - 1) > 0.01:
        raise AidError("NO_TRIM", f"{mi['designation']}: no nose weight gives the height", best=_summary(x))
    bad = _why_not(x)
    if bad is not None:
        raise bad
    return x
