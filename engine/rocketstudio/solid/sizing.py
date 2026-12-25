"""SOL-01 sizing mode: from targets (total impulse, burn time, maximum chamber pressure, grain
outer diameter) to a proposed motor (BATES segments, throat, expansion ratio), simulated with the
same solver as grain definition mode and compared with every target.

Method (each step is a closed-form first guess, then the full simulation corrects it)
  1 design pressures   nominal peak aimed at p_pk = (1 - pressure_margin) x max_pc; mean pressure
                       first taken as p_pk / 1.05 (a neutral BATES profile)
  2 expansion ratio    optimum expansion from the mean pressure to ambient (or to the given exit
                       pressure) with the propellant's gamma; kept at or above 1.5
  3 web and core       web = r(mean pressure) x burn time; core diameter = OD - 2 web, not below
                       the diameter that gives the minimum port-to-throat ratio
  4 propellant mass    total impulse / (c* x C_F at the mean pressure); volume = mass / density
  5 segments           neutral BATES length L = (3 D + d) / 2 (start and end burning areas equal;
                       R. Nakka, "Rocket Motor Design Charts - Chamber Pressure", BATES grain,
                       symmetric profile); number of segments = volume / segment volume rounded,
                       then the length is adjusted to hold the volume exactly
  6 throat             A_t = largest burning area / Kn(p_pk), Kn(p) = p^(1-n) / (rho a c*)
  7 correction         simulate; scale the throat by (peak found / peak aimed)^(1 - n), the grain
                       length by impulse aimed / found, the web by burn time aimed / found; repeat
                       (at most 6 times) until all three are within 0.5 %
  8 hot check          the full run (nominal, hot, cold). If the hot-grain peak exceeds max_pc
                       the throat is opened by (hot peak / max_pc)^(1 - n) and step 8 repeats (at
                       most 3 times). Without a temperature sensitivity the nominal peak is used
                       and the result says so.
The comparison table holds every target with the simulated value, the deviation and whether it
is met (total impulse within 2 %, burn time within 5 %, peak pressure not above the limit, grain
OD as given). A target that cannot be met with a BATES grain of this diameter (for example a burn
time that needs more web than the diameter holds) is reported as not met with the reason; the
closest motor is still proposed.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from . import ballistics, burnback, motor, thermo_link
from ..propellants import ideal


class _CancelOnly:
    """A job context for the full run of the proposal: the cancel of the sizing job, no progress
    (sizing reports its own)."""

    def __init__(self, cancel):
        self.check_cancelled = cancel
        self.progress = None

IT_TOL, TB_TOL = 0.02, 0.05          # "met" tolerances of the comparison table
INNER_TOL = 0.005
INNER_MAX = 6
HOT_MAX = 3
EPS_MIN = 1.5
PEAK_TO_MEAN = 1.05
CORE_MIN_FRACTION = 0.12             # core diameter never below this fraction of the OD (castability; screening)
WEB_MIN_FRACTION = 0.04


class SizingError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


def _bates_max_area(D: float, d: float, L: float, n: int) -> float:
    """Largest burning area of n unrestricted BATES segments over the burn (closed form)."""
    web = 0.5 * (D - d)
    x = min(max((L - 2.0 * d) / 6.0, 0.0), min(web, 0.5 * L))
    best = 0.0
    for w in (0.0, x, min(web, 0.5 * L) * (1.0 - 1e-9)):
        dd, ll = d + 2.0 * w, L - 2.0 * w
        best = max(best, n * (0.5 * math.pi * (D * D - dd * dd) + math.pi * ll * dd))
    return best


def _proposal(D: float, d: float, n: int, L: float, dt: float, de: float) -> dict[str, Any]:
    return {"segments": n, "segment_length_m": L, "core_diameter_m": d, "grain_od_m": D, "throat_diameter_m": dt,
            "exit_diameter_m": de, "expansion_ratio": (de / dt) ** 2, "web_m": 0.5 * (D - d),
            "propellant_length_m": n * L}


def _inputs(d: Mapping[str, Any], prop: Mapping[str, Any]) -> dict[str, Any]:
    # SOL-14 (T21a): the proposal is a motor of one propellant, `propellant`; the others play no part in it
    out = {k: v for k, v in d.items() if k not in ("sizing", "mode", "segments", "nozzle", "more_propellants")}
    nz = dict(d.get("nozzle") or {})
    out["mode"] = "grain"
    out["segments"] = [{"shape": "bates", "outer_diameter_m": prop["grain_od_m"], "length_m": prop["segment_length_m"],
                        "core_diameter_m": prop["core_diameter_m"], "inhibited": {}} for _ in range(prop["segments"])]
    out["nozzle"] = {"throat_diameter_m": prop["throat_diameter_m"], "exit_diameter_m": prop["exit_diameter_m"],
                     "half_angle_rad": nz.get("half_angle_rad", math.radians(15.0)), "efficiency": nz.get("efficiency", 1.0)}
    return out


def run(d: Mapping[str, Any], settings: Mapping[str, Any] | None = None, ctx: Any = None) -> tuple[dict, list[str], list]:
    """Sizing mode: (values, warnings, credibility). Values are those of the proposed motor in
    grain mode plus `sizing` (targets, proposal, comparison)."""
    s = motor.settings_in_force(settings)
    cancel, progress = motor._ctx(ctx)
    tg = d["sizing"]
    It, tb, pmax, D = float(tg["total_impulse_Ns"]), float(tg["burn_time_s"]), float(tg["max_pc_Pa"]), float(tg["grain_od_m"])
    margin = float(tg.get("pressure_margin", 0.10))
    min_pt = float(tg.get("min_port_to_throat", 2.0))
    n_max = int(tg.get("max_segments", 12))
    prop = d["propellant"]
    rho = float(prop["density_kg_m3"])
    eta_c = float(prop.get("combustion_efficiency", 1.0))
    pa = float(d.get("ambient_p_Pa", 101325.0))
    law = motor.make_law(prop)
    notes: list[str] = []

    p_pk = (1.0 - margin) * pmax
    p_mean = p_pk / PEAK_TO_MEAN
    if p_mean <= 3.0 * max(pa, 1.0):
        raise SizingError("PRESSURE_TOO_LOW", "the pressure limit is too close to ambient pressure to size a motor",
                          fix="raise max_pc_Pa", field="sizing.max_pc_Pa")
    pe = float(tg.get("exit_pressure_Pa") or max(pa, 1e3))
    order = s.get("thermo_sources")
    gas = thermo_link.evaluate(prop, float(prop.get("thermo_pressure_Pa") or p_mean), 8.0, pa, order)
    eps = max(ideal.area_ratio(ideal.mach_from_pressure_ratio(min(pe / p_mean, 0.5), gas.gamma), gas.gamma), EPS_MIN)
    try:
        gas = thermo_link.evaluate(prop, float(prop.get("thermo_pressure_Pa") or p_mean), eps, pa, order)
    except thermo_link.ThermoLinkError as exc:
        if exc.code != "NO_DATA_SOURCE":
            raise
        gas = thermo_link.evaluate(prop, float(prop.get("thermo_pressure_Pa") or motor.THERMO_P_DEFAULT), eps, pa, order)
        notes.append(f"combustion properties were evaluated at {gas.pc_eval / 1e6:.3g} MPa: the data source does not cover "
                     f"the design mean pressure of {p_mean / 1e6:.3g} MPa")
    cs = eta_c * gas.cstar
    nz_in = d.get("nozzle") or {}
    lam = 0.5 * (1.0 + math.cos(float(nz_in.get("half_angle_rad", math.radians(15.0)))))
    eta_n = float(nz_in.get("efficiency", 1.0))
    cf_amb = eta_n * (lam * (gas.cf_vac - gas.pe_over_pc * eps) + gas.pe_over_pc * eps) - pa * eps / p_mean
    if cf_amb <= 0:
        raise SizingError("NO_THRUST", "no thrust at this pressure and ambient pressure", field="sizing.max_pc_Pa")
    n_exp = law.exponent(p_pk)
    a_pk = law.ranges[law.index(p_pk)].a
    kn_pk = p_pk ** (1.0 - n_exp) / (rho * a_pk * cs * law.temperature_factor(float((d.get("grain_temperature") or {}).get("nominal_K", 293.0))))

    web = law.rate(p_mean, float((d.get("grain_temperature") or {}).get("nominal_K", 293.0))) * tb
    volume = It / (cs * cf_amb) / rho
    limits: list[str] = []

    def build(web_: float, volume_: float, at_scale: float) -> dict[str, Any]:
        web_c = min(max(web_, WEB_MIN_FRACTION * D), 0.5 * D * (1.0 - CORE_MIN_FRACTION))
        dcore = D - 2.0 * web_c
        Ls = 0.5 * (3.0 * D + dcore)
        vseg = 0.25 * math.pi * (D * D - dcore * dcore) * Ls
        n = int(min(max(round(volume_ / vseg), 1), n_max))
        Ls = volume_ / (n * 0.25 * math.pi * (D * D - dcore * dcore))
        At = _bates_max_area(D, dcore, Ls, n) / kn_pk * at_scale
        # port-to-throat limit: open the core if the port is too small for the throat
        if 0.25 * math.pi * dcore * dcore < min_pt * At:
            dcore = min(math.sqrt(4.0 * min_pt * At / math.pi), D * (1.0 - 2.0 * WEB_MIN_FRACTION))
            Ls = volume_ / (n * 0.25 * math.pi * (D * D - dcore * dcore))
            At = _bates_max_area(D, dcore, Ls, n) / kn_pk * at_scale
        dt = math.sqrt(4.0 * At / math.pi)
        return _proposal(D, dcore, n, Ls, dt, dt * math.sqrt(eps))

    at_scale = 1.0
    prop_now = build(web, volume, at_scale)
    quick = dict(d, grain_temperature=dict(d.get("grain_temperature") or {}, delta_K=0.0))
    iterations = 0
    for it in range(INNER_MAX):
        if cancel is not None:
            cancel()
        if progress is not None:
            progress(0.1 + 0.1 * it, f"sizing: simulation {it + 1}")
        inp = _inputs(quick, prop_now)
        geo = burnback.motor_geometry(inp["segments"], map_size=s["map_size"], web_steps=s["web_steps"],
                                      backend=s["fmm_backend"], free_volume=float(d.get("free_volume_m3", 0.0)), cancel=cancel)
        sim = motor.simulate_all(inp, geo, s, cancel, None, gas)
        r = sim["runs"]["nominal"].summary
        iterations += 1
        e_p, e_it, e_tb = r["pc_max_Pa"] / p_pk, r["total_impulse_Ns"] / It, r["burn_time_s"] / tb
        if abs(e_p - 1) <= INNER_TOL and abs(e_it - 1) <= INNER_TOL and abs(e_tb - 1) <= INNER_TOL:
            break
        at_scale *= e_p ** (1.0 - n_exp)
        volume /= e_it
        web_before = prop_now["web_m"]
        web = web_before / e_tb
        nxt = build(web, volume, at_scale)
        if abs(nxt["web_m"] - web) > 1e-9 * D and abs(nxt["web_m"] - web_before) < 1e-9 * D and abs(e_tb - 1) > INNER_TOL \
                and abs(e_p - 1) <= INNER_TOL and abs(e_it - 1) <= INNER_TOL:
            prop_now = nxt
            break                                   # the web is at a limit: burn time cannot move further
        prop_now = nxt

    values: dict[str, Any] = {}
    warnings: list[str] = []
    cred: list = []
    peak_at = "nominal"
    for k in range(HOT_MAX + 1):
        if cancel is not None:
            cancel()
        if progress is not None:
            progress(0.75 + 0.05 * k, "sizing: full run of the proposal")
        values, warnings, cred = motor.run(_inputs(d, prop_now), s, _CancelOnly(cancel), gas)
        peak_at = values["temperature"]["case_check_uses"]
        peak = values["temperature"]["peak_pc_Pa"][peak_at]
        if peak <= pmax or k == HOT_MAX:
            break
        at_scale *= (peak / pmax) ** (1.0 - n_exp) * 1.002
        prop_now = build(web, volume * (It / values["nominal"]["total_impulse_Ns"]), at_scale)
        iterations += 1
    nom = values["nominal"]
    peak = values["temperature"]["peak_pc_Pa"][peak_at]

    web_need = prop_now["web_m"]
    if abs(nom["burn_time_s"] / tb - 1.0) > TB_TOL:
        if web_need >= 0.5 * D * (1.0 - CORE_MIN_FRACTION) * (1 - 1e-9):
            limits.append(f"burn time: a BATES grain of {D * 1e3:.1f} mm OD holds at most {web_need * 1e3:.1f} mm of web "
                          f"(core not below {CORE_MIN_FRACTION:.0%} of the OD); a longer burn needs a larger diameter, a "
                          "slower propellant or an end-burning grain")
        elif 0.25 * math.pi * prop_now["core_diameter_m"] ** 2 <= min_pt * 0.25 * math.pi * prop_now["throat_diameter_m"] ** 2 * (1 + 1e-6):
            limits.append(f"burn time: the core was opened to keep the port-to-throat ratio at {min_pt:g}, which shortens the web")
        else:
            limits.append("burn time: not met after the allowed corrections")
    if prop_now["segments"] >= n_max and abs(nom["total_impulse_Ns"] / It - 1.0) > IT_TOL:
        limits.append(f"total impulse: limited by max_segments = {n_max}")

    def row(name: str, asked: float, result: float, met: bool, note: str = "") -> dict[str, Any]:
        return {"target": name, "asked": asked, "result": result, "deviation": result / asked - 1.0, "met": bool(met), "note": note}

    comparison = [
        row("total_impulse_Ns", It, nom["total_impulse_Ns"], abs(nom["total_impulse_Ns"] / It - 1.0) <= IT_TOL,
            f"met when within {IT_TOL:.0%}"),
        row("burn_time_s", tb, nom["burn_time_s"], abs(nom["burn_time_s"] / tb - 1.0) <= TB_TOL, f"met when within {TB_TOL:.0%}"),
        row("max_pc_Pa", pmax, peak, peak <= pmax * (1 + 1e-9), f"peak of the {peak_at} curve; met when not above the limit"),
        row("grain_od_m", D, prop_now["grain_od_m"], True, "kept as given"),
    ]
    values["mode"] = "sizing"
    values["sizing"] = {
        "targets": {"total_impulse_Ns": It, "burn_time_s": tb, "max_pc_Pa": pmax, "grain_od_m": D, "pressure_margin": margin,
                    "min_port_to_throat": min_pt, "exit_pressure_Pa": pe},
        "proposal": prop_now, "proposed_inputs": {k: v for k, v in _inputs(d, prop_now).items() if k in ("segments", "nozzle")},
        "comparison": comparison, "all_met": all(c["met"] for c in comparison), "peak_checked_at": peak_at,
        "iterations": iterations, "limits": limits, "grain_type": "BATES, neutral length L = (3 D + d) / 2 before adjustment",
        "method": "closed-form first guess corrected by full simulations (rocketstudio.solid.sizing)"}
    for c in comparison:
        if not c["met"]:
            warnings.append(f"sizing: target {c['target']} not met (asked {c['asked']:.5g}, result {c['result']:.5g}, "
                            f"{c['deviation']:+.1%})")
    warnings += [f"sizing: {x}" for x in limits] + notes
    if peak_at != "hot":
        warnings.append("sizing: the pressure limit was checked on the nominal curve (no temperature sensitivity given)")
    if progress is not None:
        progress(1.0, "sizing done")
    return values, warnings, cred
