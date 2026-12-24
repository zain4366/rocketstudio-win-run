"""Solid motor, grain definition mode (SOL-01 to SOL-08, SOL-11): one call from validated inputs
to the result values stored in the project.

Steps
  1 burnback tables of the segments (burnback.py; cancellable, progress reported)
  2 burn-rate law from the library or the project (burnrate.py)
  3 combustion properties through the T7 fallback chain (thermo_link.py) at the burn-average
    chamber pressure: a first pass at propellant.thermo_pressure_Pa (or 5 MPa) gives the average
    of the classic quasi-steady curve, the chain is asked again there, and once more if the
    average moved by more than 2 %. If the answering source does not cover the average pressure
    the last good evaluation is kept and the result says at which pressure it was made.
  4 ballistics at nominal, hot and cold grain temperature (ballistics.py; SOL-11: 293 K +/- 25 K
    by default, PLAN 8.4). Without a temperature sensitivity the hot and cold curves are not
    computed and the result says so.
  5 erosive screening on the nominal burn (erosive.py), only with a viscosity
  6 case check at the hot-case peak pressure, retention screening (case.py)
  7 delivered-performance build-up (PRP-08, rocketstudio.propellants.losses) from the motor's own
    throat diameter, half angle, burn time and L*
  8 what every segment does, with the core Mach number at its aft end (bore.py; SOL-14, SOL-15)
A motor whose segments hold different propellants (SOL-14) takes the same steps with stack.py as
its ballistics: steps 2 and 3 for each propellant, all at the motor's one average pressure.
Every result names its thermo source and its burn-rate source, and is an ESTIMATE whenever a
table or screening value was used (PLAN 8.13); the ballistics method itself has no validation
case against firing data yet, so the motor result as a whole is an ESTIMATE in v0.1.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Mapping

import numpy as np

from ..core import credibility as cr
from . import ballistics, bore, burnback, burnrate, case as case_mod, erosive, fmm, grains, stack, thermo_link

METHOD_ID = "solid.ballistics.quasi_steady"
THERMO_P_DEFAULT = 5.0e6
THERMO_ITERATIONS = 3
THERMO_RTOL = 0.02
CURVE_SIG = 9
CURVE_POINTS = 300
STORED_CHANNELS = ballistics.CHANNELS
SIDE_CHANNELS = ("t_s", "pc_Pa", "thrust_amb_N")
SETTINGS = {"map_size": burnback.MAP_DEFAULT, "web_steps": burnback.WEB_STEPS_DEFAULT, "transients": True,
            "fmm_backend": "auto", "ignition_fraction": ballistics.IGNITION_FRACTION,
            "burn_end_fraction": ballistics.BURN_END_FRACTION, "separation_ratio": ballistics.SEPARATION_RATIO,
            "thermo_sources": None, "contour_levels": burnback.CONTOUR_LEVELS_DEFAULT}


class MotorError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


def settings_in_force(settings: Mapping[str, Any] | None) -> dict[str, Any]:
    s = dict(SETTINGS)
    for k, v in (settings or {}).items():
        if k in s and v is not None:
            s[k] = v
    if not (isinstance(s["map_size"], int) and burnback.MAP_MIN <= s["map_size"] <= burnback.MAP_MAX):
        raise MotorError("BAD_SETTING", f"map_size must be a whole number from {burnback.MAP_MIN} to {burnback.MAP_MAX}",
                         field="map_size")
    if not (isinstance(s["web_steps"], int) and burnback.WEB_MIN <= s["web_steps"] <= burnback.WEB_MAX):
        raise MotorError("BAD_SETTING", f"web_steps must be a whole number from {burnback.WEB_MIN} to {burnback.WEB_MAX}",
                         field="web_steps")
    cl = s["contour_levels"]
    if isinstance(cl, bool) or not (isinstance(cl, int) and burnback.CONTOUR_LEVELS_MIN <= cl <= burnback.CONTOUR_LEVELS_MAX):
        raise MotorError("BAD_SETTING", f"contour_levels must be a whole number from {burnback.CONTOUR_LEVELS_MIN} to "
                         f"{burnback.CONTOUR_LEVELS_MAX}", field="contour_levels")
    for k, lo, hi in (("ignition_fraction", 0.5, 0.99), ("burn_end_fraction", 0.001, 0.5), ("separation_ratio", 0.05, 1.0)):
        if not (isinstance(s[k], (int, float)) and lo <= float(s[k]) <= hi):
            raise MotorError("BAD_SETTING", f"{k} must be from {lo:g} to {hi:g}", field=k)
    return s


def _ctx(ctx: Any) -> tuple[Callable[[], None] | None, Callable[[float, str], None] | None]:
    if ctx is None:
        return None, None
    return getattr(ctx, "check_cancelled", None), getattr(ctx, "progress", None)


def make_law(prop: Mapping[str, Any]) -> burnrate.BurnRateLaw:
    br = prop["burn_rate"]
    if br.get("library_id"):
        return burnrate.from_library(br["library_id"], sigma_p=br.get("sigma_p_per_K"), T_ref=br.get("T_ref_K"))
    return burnrate.make_law(br["ranges"], sigma_p=br.get("sigma_p_per_K"), T_ref=br.get("T_ref_K"),
                             source=br.get("source", ""), law_id="project")


def _burns(prop: Mapping[str, Any]) -> dict[str, Any]:
    """What decides how a propellant burns: its inputs without the names and the source texts."""
    out = {k: v for k, v in prop.items() if k not in ("key", "name")}
    for k in ("reference", "burn_rate"):
        if out.get(k):
            out[k] = {a: b for a, b in out[k].items() if a != "source"}
    return out


def propellant_groups(d: Mapping[str, Any]) -> tuple[list[Mapping[str, Any]], list[int]]:
    """SOL-14: the different propellants in the grain, forward to aft, and which one each segment holds. Propellants that differ only in name or
    source text are one, so such a motor is solved as a motor of one propellant; a propellant that no segment holds plays no part."""
    named = {p["key"]: p for p in d.get("more_propellants") or []}
    props: list[Mapping[str, Any]] = []
    index = []
    for s in d["segments"]:
        key = s.get("propellant_key")
        p = d["propellant"] if key is None else named[key]
        same = next((i for i, q in enumerate(props) if q is p or _burns(q) == _burns(p)), None)
        if same is None:
            same = len(props)
            props.append(p)
        index.append(same)
    return props, index


def propellant_name(prop: Mapping[str, Any]) -> str:
    return str(prop.get("name") or prop.get("library_id") or prop.get("key") or "Motor propellant")


def _stream(prop: Mapping[str, Any], law: burnrate.BurnRateLaw, gas: thermo_link.Gas) -> stack.Stream:
    return stack.Stream(law, gas, float(prop["density_kg_m3"]), float(prop.get("combustion_efficiency", 1.0)), prop.get("key"), propellant_name(prop))


def make_nozzle(nz: Mapping[str, Any]) -> ballistics.Nozzle:
    return ballistics.Nozzle(float(nz["throat_diameter_m"]), float(nz["exit_diameter_m"]),
                             float(nz.get("half_angle_rad", math.radians(15.0))), float(nz.get("efficiency", 1.0)))


def burn_average_gas(prop: Mapping[str, Any], geo: burnback.MotorGeometry, law: burnrate.BurnRateLaw,
                     nozzle: ballistics.Nozzle, pa: float, order: Any, kw: Mapping[str, Any],
                     cancel: Callable[[], None] | None = None) -> tuple[thermo_link.Gas, list[str]]:
    """Combustion properties at the burn-average pressure (step 3 of the module text)."""
    notes: list[str] = []
    fixed = prop.get("thermo_pressure_Pa")
    p = float(fixed or THERMO_P_DEFAULT)
    gas = thermo_link.evaluate(prop, p, nozzle.eps, pa, order)
    if fixed:
        return gas, notes
    for _ in range(THERMO_ITERATIONS):
        if cancel is not None:
            cancel()
        quick = ballistics.simulate(geo, law, gas, float(prop["density_kg_m3"]), nozzle, ambient_p=pa, transients=False,
                                    combustion_efficiency=float(prop.get("combustion_efficiency", 1.0)),
                                    burn_end_fraction=kw["burn_end_fraction"], cancel=cancel)
        p_avg = quick.summary["pc_average_Pa"]
        if abs(p_avg - gas.pc_eval) <= THERMO_RTOL * gas.pc_eval:
            break
        try:
            gas = thermo_link.evaluate(prop, p_avg, nozzle.eps, pa, order)
        except thermo_link.ThermoLinkError as exc:
            if exc.code != "NO_DATA_SOURCE":
                raise
            notes.append(f"combustion properties were evaluated at {gas.pc_eval / 1e6:.3g} MPa: the data source does not "
                         f"cover the burn-average pressure of {p_avg / 1e6:.3g} MPa ({exc.why[:160]})")
            break
    return gas, notes


def burn_average_streams(props: list[Mapping[str, Any]], of_segment: list[int], geo: burnback.MotorGeometry, laws: list[burnrate.BurnRateLaw],
                         nozzle: ballistics.Nozzle, pa: float, order: Any, kw: Mapping[str, Any],
                         cancel: Callable[[], None] | None = None) -> tuple[list[stack.Stream], list[str]]:
    """burn_average_gas for several propellants: each at the burn-average pressure of the whole motor (or at its own thermo_pressure_Pa)."""
    notes: list[str] = []
    streams = [_stream(p, law, thermo_link.evaluate(p, float(p.get("thermo_pressure_Pa") or THERMO_P_DEFAULT), nozzle.eps, pa, order))
               for p, law in zip(props, laws)]
    follow = [i for i, p in enumerate(props) if not p.get("thermo_pressure_Pa")]
    for _ in range(THERMO_ITERATIONS):
        if not follow:
            break
        if cancel is not None:
            cancel()
        p_avg = stack.simulate(geo, streams, of_segment, nozzle, ambient_p=pa, transients=False, burn_end_fraction=kw["burn_end_fraction"],
                               cancel=cancel).summary["pc_average_Pa"]
        moved = [i for i in follow if abs(p_avg - streams[i].gas.pc_eval) > THERMO_RTOL * streams[i].gas.pc_eval]
        if not moved:
            break
        for i in moved:
            try:
                streams[i] = _stream(props[i], laws[i], thermo_link.evaluate(props[i], p_avg, nozzle.eps, pa, order))
            except thermo_link.ThermoLinkError as exc:
                if exc.code != "NO_DATA_SOURCE":
                    raise
                notes.append(f"combustion properties of {streams[i].name} were evaluated at {streams[i].gas.pc_eval / 1e6:.3g} MPa: the data source does "
                             f"not cover the burn-average pressure of {p_avg / 1e6:.3g} MPa ({exc.why[:160]})")
                follow.remove(i)
    return streams, notes


def _keep(n: int, must: tuple[int, ...] = ()) -> np.ndarray:
    """Indices of at most CURVE_POINTS (+ the must-keep ones) of n points, ends always kept."""
    if n <= CURVE_POINTS:
        return np.arange(n)
    idx = set(np.round(np.linspace(0, n - 1, CURVE_POINTS)).astype(int).tolist())
    idx.update(i for i in must if 0 <= i < n)
    return np.array(sorted(idx))


def _sig(a) -> list:
    return [None if not math.isfinite(x) else float(f"{x:.{CURVE_SIG}g}") for x in np.asarray(a, dtype=float).tolist()]


def _curves(res: ballistics.Result, names: tuple[str, ...]) -> dict[str, list]:
    """Stored curves: at most CURVE_POINTS points, the pressure and thrust peaks, the end of
    ignition and web burnout always among them (the summary holds the exact totals)."""
    c = res.channels
    t = c["t_s"]
    must = (int(c["pc_Pa"].argmax()), int(c["thrust_amb_N"].argmax()),
            int(np.searchsorted(t, res.summary["t_ignition_s"])), int(np.searchsorted(t, res.summary["t_web_burnout_s"])),
            1, len(t) - 2)
    idx = _keep(len(t), must)
    return {k: _sig(c[k][idx]) for k in names}


def _segment_rows(geo: burnback.MotorGeometry, At: float) -> list[dict]:
    rows = []
    for t in geo.segments:
        s = t.seg
        rows.append({
            "shape": s["shape"], "outer_diameter_m": s["outer_diameter_m"], "length_m": s["length_m"],
            "inhibited": dict(s["inhibited"]), "burnback": t.cs.path, "fmm_backend": t.cs.backend or None,
            "web_m": t.web_burnout, "volume_m3": t.volume0, "burning_area_initial_m2": float(t.burning_area(0.0)),
            "port_area_initial_m2": None if t.cs.path == "end-face" else float(t.cs.port_area0),
            "port_to_throat_initial": None if t.cs.path == "end-face" else float(t.cs.port_area0 / At),
            "map_closure": t.cs.closure if t.cs.path == "fast-marching" else None,
        })
    return rows


def _burnback_curves(geo: burnback.MotorGeometry, At: float) -> dict[str, list]:
    """Burning area and Kn against web for the Burnback page; steps in burning area are kept."""
    ab = geo.burning_area
    jumps = np.flatnonzero(np.diff(geo.w) <= 2.0 * burnback.JUMP_EPS * geo.web_end)
    idx = _keep(len(geo.w), (int(ab.argmax()), *jumps.tolist(), *(jumps + 1).tolist()))
    return {"web_m": _sig(geo.w[idx]), "burning_area_m2": _sig(ab[idx]), "kn": _sig(ab[idx] / At)}


def hardware_block(d: Mapping[str, Any], geo: burnback.MotorGeometry, m_prop: float) -> dict[str, Any]:
    """Diameter, length and masses for the motor files (SOL-10)."""
    hw = dict(d.get("hardware") or {})
    case = d.get("case") or {}
    od_grain = max(t.seg["outer_diameter_m"] for t in geo.segments)
    od = hw.get("outer_diameter_m") or ((case["inner_diameter_m"] + 2.0 * case["wall_thickness_m"]) if case else od_grain)
    length = hw.get("length_m") or sum(t.length0 for t in geo.segments)
    dry, how = hw.get("dry_mass_kg"), "entered"
    if dry is None and case and case.get("density_kg_m3"):
        ri, ro = 0.5 * case["inner_diameter_m"], 0.5 * case["inner_diameter_m"] + case["wall_thickness_m"]
        dry, how = math.pi * (ro * ro - ri * ri) * length * case["density_kg_m3"], "case tube only (wall x length x density); closures and nozzle not included"
    if dry is None:
        dry, how = 0.0, "not given: the motor files carry the propellant mass only"
    return {"outer_diameter_m": float(od), "length_m": float(length), "dry_mass_kg": float(dry), "dry_mass_from": how,
            "propellant_mass_kg": m_prop, "loaded_mass_kg": float(dry) + m_prop,
            "designation": hw.get("designation") or "", "manufacturer": hw.get("manufacturer") or "",
            "length_from": "entered" if hw.get("length_m") else "sum of the segment lengths"}


def delivered_block(gas: thermo_link.Gas, nozzle: ballistics.Nozzle, nominal: Mapping[str, Any], pa: float,
                    extras: Mapping[str, Any]) -> tuple[dict, dict | None, list[str]]:
    """Loss inputs taken from the motor (T7 carry-over) and the PRP-08 build-up from them."""
    from ..propellants import losses
    li = {"from": "project", "throat_diameter_m": nozzle.throat_diameter,
          "throat_diameter_mean_m": float(extras.get("throat_diameter_mean_m") or nozzle.throat_diameter),
          "half_angle_rad": nozzle.half_angle, "time_s": nominal["burn_time_s"], "lstar_m": nominal["lstar_mean_m"],
          "isp_frozen_s": extras.get("isp_frozen_s"), "condensed_mol_per_100g": extras.get("condensed_mol_per_100g"),
          "sources": {"throat_diameter_m": "solid.inputs.nozzle.throat_diameter_m", "half_angle_rad": "solid.inputs.nozzle.half_angle_rad",
                      "time_s": "solid result, nominal burn time", "lstar_m": "solid result, burn-average free volume / throat area"}}
    cf_mom = gas.cf_vac - gas.pe_over_pc * nozzle.eps
    ideal = {"Isp_vac_s": gas.cf_vac * gas.cstar / ballistics.G0, "c_e_m_s": cf_mom * gas.cstar, "c_vac_m_s": gas.cf_vac * gas.cstar,
             "cstar_m_s": gas.cstar, "eps": nozzle.eps, "gamma": gas.gamma, "pc_Pa": nominal["pc_average_Pa"], "ambient_p_Pa": pa}
    inputs: dict[str, dict] = {
        "divergence": {"half_angle_rad": li["half_angle_rad"]},
        "boundary_layer": {"throat_diameter_m": li["throat_diameter_m"], "time_s": li["time_s"]},
        "two_phase": {"lstar_m": li["lstar_m"], "throat_diameter_m": li["throat_diameter_m"],
                      "condensed_mol_per_100g": li["condensed_mol_per_100g"] or 0.0},
        "erosion": {"throat_diameter_m": li["throat_diameter_m"],
                    "throat_diameter_mean_m": max(li["throat_diameter_m"], li["throat_diameter_mean_m"])}}
    if li["isp_frozen_s"]:
        inputs["kinetic"] = {"isp_frozen_s": li["isp_frozen_s"]}
    try:
        out = losses.build_up(ideal, inputs)
    except losses.LossError as exc:
        return li, None, [f"delivered-performance build-up not computed: {exc.message}"]
    notes = []
    if li["condensed_mol_per_100g"] is None:
        notes.append("delivered performance: no condensed-phase amount given (losses.condensed_mol_per_100g), so the "
                     "two-phase loss is taken as 0")
    return li, out, notes


def simulate_all(d: Mapping[str, Any], geo: burnback.MotorGeometry, s: Mapping[str, Any], cancel=None, progress=None,
                 gas: thermo_link.Gas | None = None) -> dict[str, Any]:
    """Steps 2 to 4: law, thermo, nominal/hot/cold ballistics. Returns the pieces `run` assembles
    (sizing.py uses this too). Of a motor with several propellants (SOL-14) `streams` has them all, `law` and
    `density` are the forward segment's and `gas` is the whole charge mixed by mass; `gas` given: a motor of one propellant only."""
    props, of_segment = propellant_groups(d)
    mixed = len(props) > 1
    prop = props[0]
    nozzle = make_nozzle(d["nozzle"])
    pa = float(d.get("ambient_p_Pa", 101325.0))
    laws = [make_law(p) for p in props]
    law = laws[0]
    notes: list[str] = []
    if mixed:
        streams, notes = burn_average_streams(props, of_segment, geo, laws, nozzle, pa, s.get("thermo_sources"), s, cancel)
        gas = stack.mean_gas(streams, stack.charge(geo, streams, of_segment), nozzle)
    else:
        if gas is None:
            gas, notes = burn_average_gas(prop, geo, law, nozzle, pa, s.get("thermo_sources"), s, cancel)
        streams = [_stream(prop, law, gas)]
    gt = d.get("grain_temperature") or {}
    T_nom, dT = float(gt.get("nominal_K", 293.0)), float(gt.get("delta_K", 25.0))
    ign = d.get("igniter") or {}
    kw = dict(ambient_p=pa, transients=bool(s["transients"]), combustion_efficiency=float(prop.get("combustion_efficiency", 1.0)),
              ignition_fraction=float(s["ignition_fraction"]), burn_end_fraction=float(s["burn_end_fraction"]),
              separation_ratio=float(s["separation_ratio"]), igniter_mass=float(ign.get("mass_kg", 0.0)),
              igniter_time=float(ign.get("burn_time_s", 0.05)), cancel=cancel)
    if d["nozzle"].get("throat_erosion"):
        kw["erosion"] = dict(d["nozzle"]["throat_erosion"])      # SOL-12 (T21); absent: kw as before
    rho = float(prop["density_kg_m3"])
    if mixed:
        kw.pop("combustion_efficiency")                          # each stream has its own

    def burn(T: float) -> ballistics.Result:
        if mixed:
            return stack.simulate(geo, streams, of_segment, nozzle, grain_T=T, **kw)
        return ballistics.simulate(geo, law, gas, rho, nozzle, grain_T=T, **kw)
    runs: dict[str, ballistics.Result] = {}
    if progress is not None:
        progress(0.6, "ballistics, nominal grain temperature")
    runs["nominal"] = burn(T_nom)
    if any(x.sigma_given for x in laws) and dT > 0:
        for i, (name, T) in enumerate((("hot", T_nom + dT), ("cold", T_nom - dT))):
            if cancel is not None:
                cancel()
            if progress is not None:
                progress(0.75 + 0.1 * i, f"ballistics, {name} grain")
            runs[name] = burn(T)
        notes += [f"{st.name} has no temperature sensitivity of burn rate (sigma_p): it burns the same in the hot and cold curves"
                  for st in streams if not st.law.sigma_given]
    return {"law": law, "gas": gas, "nozzle": nozzle, "runs": runs, "T_nominal_K": T_nom, "delta_K": dT, "notes": notes,
            "ambient_p_Pa": pa, "density": rho, "streams": streams, "of_segment": of_segment}


def _law_source(law: burnrate.BurnRateLaw) -> str:
    return (f"data/propellants/burn_rates.json, {law.law_id}: " if law.law_id and law.law_id != "project" else "project inputs: ") + law.source[:300]


def credibility_records(streams: list[stack.Stream]) -> list[cr.CredibilityRecord]:
    src: dict[str, str] = {}
    for st in streams:
        of = f" of {st.name}" if len(streams) > 1 else ""
        src.update({k + of: v for k, v in st.gas.input_sources.items()})
        src["burn rate" + of] = _law_source(st.law)
    src["density"] = "user input"
    src["geometry"] = "user input (segments, nozzle)"
    m = cr.load_methods().get(METHOD_ID)
    if m is None:
        m = cr.MethodRecord(method_id=METHOD_ID, title="Quasi-steady internal ballistics on fast-marching burnback",
                            module="solid", kind="estimate", reference="rocketstudio.solid (no method record)")
    own = cr.evaluate(m, {}, src)
    out = [own]
    out += [st.gas.credibility for st in streams if st.gas.credibility is not None]
    return out


def _temperature_sensitivity(streams: list[stack.Stream], masses: list[float], p: float) -> tuple[float | None, float | None]:
    """(sigma_p, pi_K) of the motor. Several propellants: by mass, pi_K = sum(y sigma) / (1 - sum(y n)) of one common pressure."""
    if not any(st.law.sigma_given for st in streams):
        return None, None
    if len(streams) == 1:
        return streams[0].law.sigma_p, streams[0].law.pi_k(p)
    y = [m / sum(masses) for m in masses]
    sigma = sum(a * st.law.sigma_p for a, st in zip(y, streams))
    return sigma, sigma / (1.0 - sum(a * st.law.exponent(p) for a, st in zip(y, streams)))


def _burnback_history(nominal: ballistics.Result) -> dict[str, Any]:
    """SOL-14: the webs of several propellants grow at different speeds, so burning area and Kn follow the simulated burn; web is the deepest one."""
    c = nominal.channels
    last = int(np.searchsorted(c["t_s"], nominal.summary["t_web_burnout_s"], side="right"))
    idx = _keep(last, (int(c["burning_area_m2"].argmax()),))
    return {"web_m": _sig(c["web_m"][idx]), "burning_area_m2": _sig(c["burning_area_m2"][idx]), "kn": _sig(c["kn"][idx]), "t_s": _sig(c["t_s"][idx]),
            "from": "the simulated burn: the propellants burn at different rates, web is the deepest of them"}


def run(d: Mapping[str, Any], settings: Mapping[str, Any] | None = None, ctx: Any = None,
        gas: thermo_link.Gas | None = None) -> tuple[dict, list[str], list]:
    """Grain definition mode: (values, warnings, credibility records). `d` is the dumped
    SolidInputs with `segments` as geometry dicts."""
    s = settings_in_force(settings)
    cancel, progress = _ctx(ctx)
    geo = burnback.motor_geometry(d["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"],
                                  free_volume=float(d.get("free_volume_m3", 0.0)), cancel=cancel, contour_levels=s["contour_levels"],
                                  progress=(lambda f, m: progress(0.5 * f, m)) if progress else None)
    sim = simulate_all(d, geo, s, cancel, progress, gas)
    law, gas, nozzle, runs = sim["law"], sim["gas"], sim["nozzle"], sim["runs"]
    streams, of_segment = sim["streams"], sim["of_segment"]
    mixed = len(streams) > 1                                      # SOL-14 (T21a)
    nominal = runs["nominal"]
    sigma, pi_k = _temperature_sensitivity(streams, stack.charge(geo, streams, of_segment), nominal.summary["pc_average_Pa"])
    warnings: list[str] = list(sim["notes"])
    for w in nominal.warnings + list(gas.warnings):
        if w not in warnings:
            warnings.append(w)

    values: dict[str, Any] = {"mode": "grain", "source": gas.label, "source_kind": gas.kind, "badge": cr.ESTIMATE,
                              "thermo": gas.as_dict(), "burn_rate": dict(law.as_dict(), pi_K_per_K=law.pi_k(nominal.summary["pc_average_Pa"]) if law.sigma_given else None),
                              "thermo_note": f"combustion properties evaluated at {gas.pc_eval / 1e6:.4g} MPa and held constant over the burn"}
    if mixed:
        values["burn_rate"]["propellant"] = streams[0].name       # the forward segment's; every propellant is in by_segment
        values["thermo_note"] = ("combustion properties of each propellant evaluated at " + ", ".join(
            f"{x / 1e6:.4g} MPa" for x in sorted({st.gas.pc_eval for st in streams})) + " and held constant over the burn; the gases mix by mass flow")
    values["geometry"] = {
        "map_size": geo.map_size, "web_steps": geo.web_steps,
        "fmm_backend": geo.backend or None, "web_end_m": geo.web_end, "chamber_volume_m3": geo.chamber_volume,
        "propellant_volume_m3": geo.volume0, "segments": _segment_rows(geo, nozzle.At),
        "burnback": _burnback_history(nominal) if mixed else _burnback_curves(geo, nozzle.At)}
    sets, index = burnback.front_sets(geo.segments, s["contour_levels"])
    for row, k in zip(values["geometry"]["segments"], index):
        row["contour_set"] = k
    values["geometry"]["contours"] = {"levels": s["contour_levels"], "sets": sets,
                                      "note": "burning fronts at equal web steps, from the solver's own burnback"}
    values["nozzle"] = {"throat_diameter_m": nozzle.throat_diameter, "exit_diameter_m": float(d["nozzle"]["exit_diameter_m"]),
                        "half_angle_rad": nozzle.half_angle, "efficiency": float(d["nozzle"].get("efficiency", 1.0)),
                        "inlet_diameter_m": max(t.seg["outer_diameter_m"] for t in geo.segments)}
    if "throat_erosion" in nominal.summary:                       # SOL-12 (T21)
        values["nozzle"]["throat_erosion"] = dict(nominal.summary["throat_erosion"])
    erosion_ch = ("throat_diameter_m", "throat_area_m2") if "throat_diameter_m" in nominal.channels else ()   # SOL-12 (T21)
    values["nominal"] = dict(nominal.summary, curves=_curves(nominal, STORED_CHANNELS + erosion_ch))
    temp: dict[str, Any] = {"T_nominal_K": sim["T_nominal_K"], "delta_K": sim["delta_K"],
                            "sigma_p_per_K": sigma, "pi_K_per_K": pi_k,
                            "peak_pc_Pa": {"nominal": nominal.summary["pc_max_Pa"]}}
    if "hot" in runs:
        for name in ("hot", "cold"):
            values[name] = dict(runs[name].summary, curves=_curves(runs[name], SIDE_CHANNELS))
            temp["peak_pc_Pa"][name] = runs[name].summary["pc_max_Pa"]
        temp["case_check_uses"] = "hot"
    else:
        temp["case_check_uses"] = "nominal"
        temp["note"] = ("no temperature sensitivity of burn rate (sigma_p) is given for this propellant, so hot and cold "
                        "curves were not computed and the case check uses the nominal peak pressure")
        warnings.append(temp["note"])
    values["temperature"] = temp
    design = runs.get("hot", nominal)
    if mixed:
        values["erosive"] = erosive.screen_streams(geo, nominal, streams, of_segment, nominal.summary["t_ignition_s"])
    else:
        values["erosive"] = erosive.screen(geo, nominal.channels, sim["density"], gas.mu, nominal.summary["t_ignition_s"])
    if values["erosive"]["status"] == "skipped":
        warnings.append("erosive-burning screening skipped: " + values["erosive"]["reason"])
    elif values["erosive"]["erosive"]:
        warnings.append(f"erosive burning likely (screening, ESTIMATE): r/r0 up to {values['erosive']['max_ratio']:.2f} at the aft "
                        f"end of segment {values['erosive']['at']['segment']}; chamber pressure is not corrected for it")
    values["case"] = None
    if d.get("case"):
        c = case_mod.check(d["case"], design.summary["pc_max_Pa"], temp["case_check_uses"])
        values["case"] = c
        if c["state"] != "ok":
            warnings.append(f"case safety factor {c['safety_factor_yield']:.2f} against yield at the {temp['case_check_uses']} "
                            f"peak pressure is below the {'warning level ' + format(c['sf_warn'], 'g') if c['state'] == 'warn' else 'target ' + format(c['sf_target'], 'g')}")
        r = c.get("retention")
        if r and r["state"] != "ok":
            warnings.append(f"retention ({r['type']}, screening): {r['governing']} has safety factor {r['safety_factor']:.2f}")
        grain_od = max(t.seg["outer_diameter_m"] for t in geo.segments)
        if grain_od > d["case"]["inner_diameter_m"] * (1 + 1e-9):
            warnings.append(f"grain outer diameter {grain_od * 1e3:.2f} mm is larger than the case inner diameter "
                            f"{d['case']['inner_diameter_m'] * 1e3:.2f} mm")
    extras = d.get("losses") or {}
    if "throat_erosion" in nominal.summary and not extras.get("throat_diameter_mean_m"):
        # SOL-12 (T21): the PRP-08 erosion term uses the solved throat history's mean diameter
        extras = dict(extras, throat_diameter_mean_m=nominal.summary["throat_erosion"]["throat_diameter_mean_m"])
    li, delivered, notes = delivered_block(gas, nozzle, nominal.summary, sim["ambient_p_Pa"], extras)
    values["loss_inputs"] = li
    values["delivered"] = delivered
    warnings += notes
    values["hardware"] = hardware_block(d, geo, nominal.summary["propellant_mass_kg"])
    pt = nominal.summary["port_to_throat_initial"]
    if pt is not None and pt < 2.0:
        warnings.append(f"initial port-to-throat area ratio {pt:.2f} is below 2: expect erosive burning at ignition")
    if nominal.summary["port_mach_max"] >= 0.7:
        warnings.append(f"port Mach number reaches {nominal.summary['port_mach_max']:.2f}")
    values["by_segment"] = bore.block(geo, nominal, streams, of_segment, nozzle)      # SOL-14, SOL-15 (T21a)
    if progress is not None:
        progress(1.0, "done")
    return values, warnings, credibility_records(streams)
