"""Shared helpers for the T23 tests and tools/run_T23.py (engine stage): rockets with stages, boosters and pods, motors with a constant
thrust (closed forms), and a project that flies them."""

from __future__ import annotations

import copy

from t14_helpers import env_inputs
from t15_helpers import WIND, flight_project, solve_flight, upstream  # noqa: F401  (re-exported for run_T23)


def motor(thrust_n: float, burn_s: float, prop_kg: float, case_kg: float, diameter_m: float = 0.029, length_m: float = 0.12, points=None) -> dict:
    """A made-up motor; constant thrust unless `points` are given."""
    return {"designation": f"T{thrust_n:g}", "manufacturer": "Test", "diameter_m": diameter_m, "length_m": length_m, "total_mass_kg": prop_kg + case_kg,
            "propellant_mass_kg": prop_kg, "delays": "", "points": points or [[0.0, thrust_n], [burn_s, thrust_n]], "origin": "user", "licence": "app",
            "source": "made up for a test"}


def stack(stages: list[dict], boosters: dict | None = None, pods: dict | None = None) -> tuple[dict, dict]:
    """(design, motor_library inputs). `stages` from the top: {name, r, length, motor, delay (ejection), ignition (event, delay_s), separation
    (event, delay_s), chute (event), fins (span)}; `boosters` {n, r, length, motor, separation, ignition}; `pods` {n, r, length, motor, fins}."""
    from rocketstudio.design import model
    comp = model.component
    rows: list[tuple[int, str, dict]] = []
    motors: dict[str, dict] = {}
    n_st = len(stages)

    def mount(spec, key, si, count=1):
        if not spec.get("motor"):
            return []
        m = spec["motor"]
        ev, dl = spec.get("ignition") or ("automatic", 0.0)
        t = comp("inner_tube", f"{key} mount", outer_radius_m=m["diameter_m"] / 2 + 0.0005, length_m=m["length_m"], thickness_m=0.0005,
                 position={"method": "bottom", "offset": 0.0},
                 motor_mount={"overhang_m": 0.0, "ignition_event": ev, "ignition_delay_s": dl, "motors": {}})
        motors[key] = copy.deepcopy(m)
        rows.append((si, key, {"motor": key, "count": count, "ejection_delay": spec.get("delay"), "ignition_delay_s": 0.0, "name": t["id"]}))
        return [t]

    def fins(spec, r):
        if not spec.get("fins"):
            return []
        c = spec.get("chord", 0.08)
        return [comp("trapezoid_fins", "Fins", fin_count=spec.get("fin_count", 4), root_chord_m=c, tip_chord_m=c / 2, sweep_m=c / 2, span_m=spec["fins"],
                     thickness_m=0.003, material={"name": "Plywood", "type": "bulk", "density": 630.0, "source": ""})]
    card = {"name": "Cardboard", "type": "bulk", "density": 700.0, "source": ""}
    children = []
    for i, st in enumerate(stages):
        r, inside = st["r"], mount(st, f"m{i}", n_st - 1 - i) + fins(st, st["r"])
        if st.get("chute"):
            inside.append(comp("parachute", f"{st['name']} chute", diameter_m=st.get("chute_d", 0.5), cd=0.8, cd_auto=False,
                               deploy={"event": st["chute"], "altitude_m": 100.0, "delay_s": 0.0}))
        if st.get("ballast"):
            inside.append(comp("mass_component", "Ballast", mass_kg=st["ballast"], packed_length_m=0.05, packed_radius_m=0.01))
        if i == n_st - 1:
            inside += [comp("rail_button", "Button A", position={"method": "top", "offset": 0.05}),
                       comp("rail_button", "Button B", position={"method": "bottom", "offset": -0.02})]
        if i == n_st - 1 and boosters:
            b = boosters
            bt = comp("body_tube", "Booster tube", mount(b, "b", 0, b["n"]) + fins(b, b["r"]), outer_radius_m=b["r"], length_m=b["length"], thickness_m=0.001, material=card)
            ev, dl = b.get("separation") or ("burnout", 0.0)
            inside.append(comp("booster", "Boosters", [comp("nose_cone", "Booster nose", length_m=0.05, aft_radius_m=b["r"], material=card), bt],
                               instance_count=b["n"], separation={"event": ev, "delay_s": dl}, position={"method": "bottom", "offset": 0.0}))
        if i == 0 and pods:
            b = pods
            bt = comp("body_tube", "Pod tube", mount(b, "p", n_st - 1, b["n"]) + fins(b, b["r"]), outer_radius_m=b["r"], length_m=b["length"], thickness_m=0.001, material=card)
            inside.append(comp("pod_set", "Pods", [comp("nose_cone", "Pod nose", length_m=0.05, aft_radius_m=b["r"], material=card), bt],
                               instance_count=b["n"], position={"method": "bottom", "offset": 0.0}))
        tube = comp("body_tube", f"{st['name']} tube", inside, outer_radius_m=r, length_m=st["length"], thickness_m=0.001, material=card)
        body = ([comp("nose_cone", "Nose", length_m=4 * r, aft_radius_m=r, material=card)] if i == 0 else []) + [tube]
        ev, dl = st.get("separation") or ("upperignition", 0.0)
        children.append(comp("stage", st["name"], body, separation={"event": ev, "delay_s": dl}))
    rocket = comp("rocket", "Test rocket", children)
    d = model.normalize_design({"schema": model.SCHEMA, "rocket": rocket, "configurations": [], "source": {"kind": "new"}})
    conf = [{"name": f"Stage {k + 1}", "mounts": [m for si, _, m in rows if si == k]} for k in range(n_st)]
    return d, {"motors": motors, "configurations": [{"id": "c1", "name": "Test", "stages": conf}], "active": "c1"}


def three_stage(**kw) -> tuple[dict, dict]:
    """A small three-stage rocket that flies well: each stage with its own fins, the sustainer with a parachute at apogee."""
    m = [motor(60.0, 0.8, 0.028, 0.035), motor(80.0, 0.8, 0.036, 0.04), motor(110.0, 0.8, 0.05, 0.05)]
    base = [{"name": "Sustainer", "r": 0.02, "length": 0.45, "motor": m[0], "delay": 5.0, "fins": 0.035, "chute": "apogee"},
            {"name": "Middle", "r": 0.02, "length": 0.2, "motor": m[1], "delay": 0.0, "fins": 0.055},
            {"name": "First", "r": 0.02, "length": 0.2, "motor": m[2], "delay": 0.0, "fins": 0.08, "chord": 0.1}]
    for i, more in (kw.get("stages") or {}).items():
        base[i].update(more)
    return stack(base, kw.get("boosters"), kw.get("pods"))


def staged_project(design: dict, ml: dict, wind=None, flight: dict | None = None, incl: float = 88.0):
    return flight_project(design, env=env_inputs(levels=wind if wind is not None else WIND, rail_m=2.0, inclination_deg=incl), flight=flight, ml=ml)


# ----------------------------------------------------------------------------- closed forms (verify_T23 S1)

G = 9.80665


def climb(segments: list[tuple]) -> dict:
    """A rocket going straight up without drag in constant gravity: segments (seconds, thrust N, mass flow kg/s, mass at its start kg), then a
    coast to the top. Closed form: dv = u ln(m0/m1) - g T, dh = v0 T - g T^2/2 + u (T - m1/mdot ln(m0/m1)), u = F/mdot."""
    import math
    v = h = t = vmax = 0.0
    for T, F, mdot, m0 in segments:
        if mdot > 0:
            u, m1 = F / mdot, m0 - mdot * T
            ln = math.log(m0 / m1)
            h += v * T - 0.5 * G * T * T + u * (T - m1 / mdot * ln)
            v += u * ln - G * T
        else:
            h, v = h + v * T - 0.5 * G * T * T, v - G * T
        t += T
        vmax = max(vmax, v)
    return {"apogee": h + v * v / (2 * G), "apogee_t": t + v / G, "burnout_speed": v}


def _bare(design: dict) -> list[float]:
    """Structure mass of each stage (or booster set) alone, in tree order from the top: with it less without it."""
    from rocketstudio.design import massprops as mp
    ns = sorted(set(mp.stage_numbers(design["rocket"]).values()))
    m = lambda k: float(mp.structure(copy.deepcopy(design), ns[:k])["body"].m) if k else 0.0  # noqa: E731
    return [m(k + 1) - m(k) for k in range(len(ns))]


def analytic_cases() -> list[dict]:
    """Rockets whose no-drag vertical flight has a closed form, with the segments written out by hand."""
    def st(name, F, tb, mp, mc, **kw):
        return {"name": name, "r": 0.02, "length": kw.pop("length", 0.2), "motor": motor(F, tb, mp, mc), "fins": kw.pop("fins", 0.05), **kw}
    out = []
    top, low = st("Upper", 60.0, 0.8, 0.028, 0.035, length=0.4), st("Lower", 110.0, 0.7, 0.05, 0.05, fins=0.08, delay=0.0)
    d, ml = stack([top, low])
    s = _bare(d)
    up = s[0] + 0.063
    out.append({"id": "two_stage", "features": ["two_stage"], "design": d, "ml": ml, "exact": climb([(0.7, 110, 0.05 / 0.7, up + s[1] + 0.1), (0.8, 60, 0.028 / 0.8, up)])})
    mid = st("Middle", 80.0, 0.8, 0.036, 0.04, fins=0.06, delay=0.0)
    d, ml = stack([top, mid, low])
    s = _bare(d)
    a, b = s[0] + 0.063, s[1] + 0.076
    out.append({"id": "three_stage", "features": ["three_stage"], "design": d, "ml": ml,
                "exact": climb([(0.7, 110, 0.05 / 0.7, a + b + s[2] + 0.1), (0.8, 80, 0.036 / 0.8, a + b), (0.8, 60, 0.028 / 0.8, a)])})
    # separation 0.3 s after burnout, the upper motor lit 1.0 s after burnout (an electronic air start)
    d, ml = stack([dict(top, ignition=("burnout", 1.0)), dict(low, separation=("burnout", 0.3))])
    s = _bare(d)
    up = s[0] + 0.063
    out.append({"id": "coast_then_air_start", "features": ["two_stage", "delay"], "design": d, "ml": ml,
                "exact": climb([(0.7, 110, 0.05 / 0.7, up + s[1] + 0.1), (0.3, 0, 0, up + s[1] + 0.05), (0.7, 0, 0, up), (0.8, 60, 0.028 / 0.8, up)])})
    # two boosters that burn out and leave while the core still burns
    core = st("Core", 60.0, 2.0, 0.07, 0.05, length=0.6, fins=0.07)
    d, ml = stack([core], boosters={"n": 2, "r": 0.016, "length": 0.25, "motor": motor(50.0, 0.8, 0.022, 0.03), "separation": ("burnout", 0.0)})
    s = _bare(d)
    c, bo = s[0] + 0.12, s[1] + 2 * 0.052
    out.append({"id": "two_boosters", "features": ["boosters"], "design": d, "ml": ml,
                "exact": climb([(0.8, 160, 0.07 / 2 + 0.044 / 0.8, c + bo), (1.2, 60, 0.07 / 2, c - 0.028)])})
    return out


def fly_vertical(design: dict, ml: dict, engine: str = "6dof"):
    """The staged flight engines without drag, straight up, constant gravity: {apogee, apogee_t, burnout_speed}, and the flight."""
    from rocketstudio.flight import module as fm
    from rocketstudio.flight import project_adapter as pa
    from rocketstudio.flight import staging
    env = env_inputs(rail_m=2.0)
    env["site"]["gravity_m_s2"] = G
    p = flight_project(design, env=env, flight={}, ml=ml)
    up = upstream(p)
    a = (up["design"]["design"], up["motor_library"], up["aero"], up["environment"], fm.FlightInputs())
    var = pa.Variant(devices=[], drag_scale=0.0)
    if engine == "3dof":
        r = staging.fly_3dof(*a, var)
        return {"apogee": r["apogee_agl_m"], "apogee_t": r["apogee_t_s"], "burnout_speed": r["max_speed_m_s"]}, r
    fl, built, _ = staging.fly_6dof(*a, var, None, {"inclination": 90.0, "terminate_on_apogee": True})
    tb = max(b.t_end for b in fl.plan.burns)
    return {"apogee": fl.apogee - built.environment.elevation, "apogee_t": fl.apogee_time, "burnout_speed": float(fl.speed(tb))}, fl
