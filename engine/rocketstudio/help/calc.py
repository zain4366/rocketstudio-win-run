"""Show calculation (HLP-02, HLP-05, UX-HE1 core; UX-X7; T17): how every KPI on every page was computed.

calc(sc, id, value, context) -> {title, formula (TeX, rendered by KaTeX), inputs, steps, result, references, refs, note}

One entry per KPI card id (the cards' element ids; the Rocket Designer's strip items count as cards too). Inputs are read from
the solved results through the same sidecar functions the pages use, or, for numbers that only the page holds (a motor picked in
the library, a sweep's optimum, the loss build-up), from the context the card sends. The result is the module's own number: Show
calculation never computes a second copy of a result; where the method is an integration (a flight, a burn) the formula says
what was integrated and the inputs are the quantities it used. Every entry names its references (HLP-05; data/help).
"""

from __future__ import annotations

import math
from typing import Any, Callable

from .content import ref_text


class Src:
    def __init__(self, sc: Any):
        self.sc = sc
        self._c: dict[str, Any] = {}

    def _get(self, k: str, fn: Callable[[], Any]) -> Any:
        if k not in self._c:
            try:
                self._c[k] = fn()
            except Exception:  # noqa: BLE001 - a module that is not there leaves its inputs out
                self._c[k] = None
        return self._c[k]

    def flight(self) -> dict:
        from ..api import t15
        return self._get("flight", lambda: t15.state(self.sc)) or {}

    def fsum(self) -> dict:
        return ((self.flight().get("result") or {}).get("summary")) or {}

    def recovery(self) -> dict:
        from ..api import t14
        return ((self._get("rec", lambda: t14.state(self.sc)) or {}).get("result")) or {}

    def live(self) -> dict:
        from ..api import t13
        r = self._get("live", lambda: t13.live_route(self.sc, {}))
        return r if isinstance(r, dict) and not r.get("error") else {}

    def aero(self) -> dict:
        from ..api import t12
        return self._get("aero", lambda: t12.analyze(self.sc, {})) or {}

    def solid(self) -> dict:
        from ..api import t9
        return self._get("solid", lambda: t9.solid_review(self.sc)) or {}

    def liquid(self) -> dict:
        r = self._get("liquid", lambda: self.sc.session.module("liquid").get("result")) or {}
        return (r.get("values") or {}) if r.get("status") == "solved" else {}

    def flowfield(self) -> dict:
        return self._get("cfd", lambda: self.sc.session.peek("cfd", lambda v, rs, *_: {k: x for k, x in v.items() if k != "field"} if v and rs == "solved" else None)) or {}

    def mc(self) -> dict:
        from ..api import t16
        return ((self._get("mc", lambda: t16.state(self.sc)) or {}).get("result")) or {}

    def opt(self, part: str) -> dict:
        """One result of the Optimise module: rocket, engine or sensitivity (T30)."""
        return (self._get("opt", lambda: self.sc.session.peek("opt", lambda v, rs, *_: v if v and rs == "solved" else None)) or {}).get(part) or {}

    def inputs(self, m: str) -> dict:
        return self._get("in:" + m, lambda: self.sc.session.inputs_of(m)) or {}

    def values(self, m: str) -> dict:
        return self._get("val:" + m, lambda: self.sc.session.result_values(m)) or {}


def _num(x: Any) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and not isinstance(x, bool) else None


def I(symbol: str, name: str, value: Any, kind: str = "ratio", opts: dict | None = None) -> dict | None:
    v = _num(value)
    return None if v is None else {"symbol": symbol, "name": name, "value": v, "kind": kind, **({"opts": opts} if opts else {})}


KPA = {"overrides": {"pressure": "kPa"}}
G0 = "g_0 = 9.80665\\ \\mathrm{m/s^2}"


def _flight_common(s: Src) -> list:
    sm = s.fsum()
    env = s.flight().get("environment") or {}
    return [I("m_0", "Lift-off mass", sm.get("liftoff_mass_kg"), "mass"), I("L_{rail}", "Rail length", (env.get("rail") or {}).get("length_m"), "length"),
            I("z_{site}", "Site elevation", (env.get("site") or {}).get("elevation_m"), "altitude")]


def _device_main(s: Src) -> dict:
    devs = s.recovery().get("devices") or []
    return next((d for d in devs if d.get("role") == "main"), devs[-1] if devs else {})


# id -> (title, TeX formula, refs, inputs(s, ctx) -> list, result(s, ctx) -> (value, kind, opts) or None, note)
CALCS: dict[str, dict] = {}


def entry(ids: str | tuple, title: str, tex: str, refs: tuple, inputs: Callable, result: Callable | None = None, note: str = "") -> None:
    for i in ((ids,) if isinstance(ids, str) else ids):
        CALCS[i] = {"title": title, "tex": tex, "refs": refs, "inputs": inputs, "result": result, "note": note}


C = lambda ctx, k: (ctx or {}).get(k)  # noqa: E731


# ---- Flight (UX-F2)
entry("fl-kpi-apogee", "Apogee above ground", "h_{apo} = \\max_t\\, z(t) - z_{site}", ("rocketpy2021",),
      lambda s, c: [I("t_{apo}", "Time of apogee", s.fsum().get("apogee_t_s"), "time")] + _flight_common(s),
      lambda s, c: (s.fsum().get("apogee_agl_m"), "apogee", None), "z(t) from the six-degree-of-freedom integration from the rail to landing.")
entry("fl-kpi-vmax", "Maximum speed", "v_{max} = \\max_t\\, \\lVert \\mathbf v(t) \\rVert", ("rocketpy2021",),
      lambda s, c: [I("t", "Time of maximum speed", s.fsum().get("max_speed_t_s"), "time"), I("M", "Mach number there", s.fsum().get("max_mach"), "mach")] + _flight_common(s)[:1],
      lambda s, c: (s.fsum().get("max_speed_m_s"), "speed", None))
entry("fl-kpi-accel", "Maximum acceleration", "a_{max} = \\max_t\\, \\lVert \\dot{\\mathbf v}(t) \\rVert,\\quad m\\dot{\\mathbf v} = \\mathbf T + \\mathbf D + \\mathbf N + m\\mathbf g",
      ("rocketpy2021",), lambda s, c: [I("t", "Time of maximum", s.fsum().get("max_acceleration_t_s"), "time"), I("t_b", "Burnout", s.fsum().get("burnout_t_s"), "time")] + _flight_common(s)[:1],
      lambda s, c: (s.fsum().get("max_acceleration_m_s2"), "acceleration", None))
entry("fl-kpi-rail", "Rail-exit speed", "v_{rail} = \\lVert \\mathbf v(t_{rail}) \\rVert", ("rocketpy2021",),
      lambda s, c: [I("t_{rail}", "Time the last button leaves the rail", s.fsum().get("rail_exit_t_s"), "time")] + _flight_common(s)[:2],
      lambda s, c: (s.fsum().get("rail_exit_speed_m_s"), "speed", None))
entry("fl-kpi-margin", "Minimum stability margin", "\\mathrm{SM}_{min} = \\min_{t_{rail} \\le t \\le t_{apo}} \\frac{x_{CP}(t) - x_{CG}(t)}{d_{ref}}",
      ("niskanen2013_ch3", "barrowman1967"),
      lambda s, c: [I("t", "Time of the minimum", s.fsum().get("min_stability_margin_t_s"), "time"), I("\\mathrm{SM}_0", "Static margin at lift-off", s.fsum().get("static_margin_t0_cal"), "stability")],
      lambda s, c: (s.fsum().get("min_stability_margin_cal"), "stability", None))
entry("fl-kpi-maxq", "Maximum dynamic pressure", "q_{max} = \\max_t\\, \\tfrac12\\, \\rho(z)\\, v(t)^2", ("niskanen2013_ch3", "ussa1976"),
      lambda s, c: [I("t", "Time of max-Q", s.fsum().get("max_q_t_s"), "time"), I("v_{max}", "Maximum speed", s.fsum().get("max_speed_m_s"), "speed")],
      lambda s, c: (s.fsum().get("max_q_Pa"), "pressure", (c or {}).get("numOpts") or None))
entry("fl-kpi-landing", "Landing distance", "d = \\sqrt{x_E^2 + y_N^2}", ("rocketpy2021",),
      lambda s, c: [I("x_E", "Landing point east of the rail", s.fsum().get("landing_x_m"), "altitude"), I("y_N", "Landing point north of the rail", s.fsum().get("landing_y_m"), "altitude")],
      lambda s, c: (s.fsum().get("landing_distance_m"), "altitude", None))
entry("fl-kpi-descent", "Descent rate under the main parachute", "v_d = \\sqrt{\\frac{2\\, m\\, g}{\\rho\\, C_D A}}", ("knacke1992",),
      lambda s, c: [I("m", "Descent mass", s.recovery().get("descent_mass_kg"), "mass"), I("C_D A", "Drag area of the main", _device_main(s).get("cda_m2"), "area"),
                    I("D", "Main diameter", _device_main(s).get("diameter_m"), "length")],
      lambda s, c: (s.fsum().get("main_descent_m_s"), "speed", None), "The flight reports the descent rate it flew; the formula is the steady-descent balance it settles to.")
entry("fl-kpi-time", "Flight time", "t_{flight} = t_{land} - t_{0}", ("rocketpy2021",),
      lambda s, c: [I("t_{apo}", "Apogee", s.fsum().get("apogee_t_s"), "time"), I("t_b", "Burnout", s.fsum().get("burnout_t_s"), "time")],
      lambda s, c: (s.fsum().get("flight_time_s"), "time", None))

# ---- Structures & Recovery
entry("sr-kpi-apogee", "Apogee (recovery ascent)", "h_{apo} = \\max_t\\, z(t) - z_{site}", ("rocketpy2021", "niskanen2013_ch4"),
      lambda s, c: [I("m_0", "Lift-off mass", ((s.recovery().get("ascent") or {}).get("launch_mass_kg")), "mass"),
                    I("I_t", "Total impulse", ((s.recovery().get("ascent") or {}).get("total_impulse_Ns")), "impulse")],
      lambda s, c: (((s.recovery().get("ascent") or {}).get("apogee_m")), "apogee", None))
for _k, _name, _f in (("sr-kpi-drogue", "drogue", "drogue_rate_m_s"), ("sr-kpi-main", "main", "main_rate_m_s")):
    entry(_k, f"Descent rate under the {_name}", "v_d = \\sqrt{\\frac{2\\, m\\, g}{\\rho\\, C_D A}},\\quad A = \\frac{\\pi D^2}{4}", ("knacke1992",),
          lambda s, c: [I("m", "Descent mass", s.recovery().get("descent_mass_kg"), "mass"), I("C_D A", "Drag area", _device_main(s).get("cda_m2"), "area"),
                        I("C_D", "Drag coefficient", _device_main(s).get("cd"))],
          (lambda f: (lambda s, c: (((s.recovery().get("descent") or {}).get(f)), "speed", None)))(_f))
entry("sr-kpi-deploy", "Speed at main deployment", "v_{deploy} = \\lVert \\mathbf v(t_{deploy}) \\rVert", ("knacke1992", "rocketpy2021"),
      lambda s, c: [I("z_{deploy}", "Deployment altitude", _device_main(s).get("altitude_m"), "apogee"), I("m", "Descent mass", s.recovery().get("descent_mass_kg"), "mass")],
      lambda s, c: (((s.recovery().get("measures") or {}).get("main_deploy_m_s")), "speed", None))

# ---- Structures: loads, flutter, heating (STR-01, STR-02, STR-10, AER-12; T22). The page sends the instant or the fin set the card shows.
MPA = {"overrides": {"pressure": "MPa"}}
GPA = {"overrides": {"pressure": "GPa"}}


def _instant(c: dict) -> list:
    return [I("t", "Time of the instant", C(c, "t_s"), "time"), I("q", "Dynamic pressure", C(c, "q_Pa"), "pressure", KPA), I("\\alpha", "Angle of attack, gust included", C(c, "alpha_rad"), "angle")]


entry("st-kpi-moment", "Largest bending moment", "M(x) = \\int_0^x V\\,ds, \\qquad V(x) = \\int_0^x \\left[p - m'\\left(a + \\dot\\omega\\,(x_{CG}-s)\\right)\\right] ds", ("hibbeler_mom", "niskanen2013_ch3"),
      lambda s, c: _instant(c) + [I("F", "Side force of the air on the whole rocket", C(c, "side_force_N"), "force"), I("m", "Mass", C(c, "mass_kg"), "mass"), I("x", "Distance of the largest moment from the nose tip", C(c, "x_m"), "length")],
      None, "The rocket is a free body: its own inertia balances the air's force, so the moment is zero at both ends.")
entry("st-kpi-shear", "Largest shear force", "V(x) = \\int_0^x \\left[p - m'\\left(a + \\dot\\omega\\,(x_{CG}-s)\\right)\\right] ds, \\quad a = \\frac{F}{m}", ("hibbeler_mom", "niskanen2013_ch3"),
      lambda s, c: _instant(c) + [I("F", "Side force of the air on the whole rocket", C(c, "side_force_N"), "force"), I("m", "Mass", C(c, "mass_kg"), "mass")], None)
entry("st-kpi-axial", "Largest axial compression", "N(x) = D(x) + m(x)\\,\\frac{T - D}{m} - T\\,[x \\ge x_{mount}]", ("hibbeler_mom", "niskanen2013_ch3"),
      lambda s, c: [I("t", "Time of the instant", C(c, "t_s"), "time"), I("T", "Thrust", C(c, "thrust_N"), "force"), I("D", "Drag", C(c, "drag_N"), "force"), I("m", "Mass", C(c, "mass_kg"), "mass")],
      None, "D(x) and m(x) are the drag and the mass ahead of x.")
entry("st-kpi-margin", "Smallest strength margin", "\\mathrm{margin} = \\frac{\\sigma_{strength}}{\\mathrm{FoS}\\;\\sigma} - 1, \\qquad \\sigma = \\frac{N}{A} \\pm \\frac{M r}{I}", ("hibbeler_mom",),
      lambda s, c: [I("\\mathrm{FoS}", "Factor of safety", C(c, "fos")), I("t", "Time of the instant", C(c, "t_s"), "time")],
      None, "Each part is checked at its own worst instant and section; parts whose material has no strength on file have no margin.")


def _fin(c: dict) -> list:
    return [I("G", "Shear modulus of the fin's material", C(c, "shear_modulus_Pa"), "pressure", GPA), I("A", "Aspect ratio of one fin", C(c, "aspect_ratio")), I("\\lambda", "Taper ratio", C(c, "taper_ratio")),
            I("t/c", "Thickness over root chord", C(c, "thickness_ratio")), I("\\varepsilon", "Centre of mass behind the quarter chord, in root chords", C(c, "epsilon"))]


FINS_MAX = 8                                       # one group of cards per fin set; the page numbers the further ones -1, -2, ...
for _i in range(FINS_MAX):
    _s = f"-{_i}" if _i else ""
    entry("st-kpi-flutter" + _s, "Smallest flutter margin", "\\mathrm{margin} = \\min_t \\frac{V_f(t)}{V(t)} - 1", ("martin1958", "bennett2023"),
          lambda s, c: [I("V_f", "Flutter speed there", C(c, "flutter_m_s"), "speed"), I("V", "Flight speed there", C(c, "airspeed_m_s"), "speed"), I("t", "Time of the smallest margin", C(c, "t_s"), "time")] + _fin(c), None,
          "Below 25 % is poor and below 20 % unsafe (Bennett 2023); both limits can be changed on the page.")
    entry("st-kpi-vf" + _s, "Flutter speed at the smallest margin",
          "\\left(\\frac{V_f}{a}\\right)^2 = \\frac{G}{\\dfrac{24\\,\\varepsilon\\,\\kappa\\,p_0}{\\pi}\\,\\dfrac{A^3}{(t/c)^3 (A+2)}\\,\\dfrac{\\lambda+1}{2}\\,\\dfrac{p}{p_0}}", ("martin1958", "bennett2023"),
          lambda s, c: _fin(c) + [I("t", "Time of the smallest margin", C(c, "t_s"), "time")], None, "a and p are the speed of sound and the air pressure at the rocket's altitude.")
    entry("st-kpi-v" + _s, "Flight speed at the smallest margin", "V = \\lVert \\mathbf v(t) - \\mathbf w \\rVert", ("rocketpy2021",),
          lambda s, c: [I("t", "Time of the smallest margin", C(c, "t_s"), "time"), I("M", "Mach number there", C(c, "mach"), "mach")], None, "The speed through the air, from the flight.")
entry("st-kpi-total", "Largest total temperature", "T_0 = T\\left(1 + \\tfrac{\\kappa-1}{2} M^2\\right)", ("anderson_mcf", "tucker_maslen1951"),
      lambda s, c: [I("t", "Time of the maximum", C(c, "t_s"), "time"), I("M", "Mach number there", C(c, "mach"), "mach")], None, "Screening: the air's temperature at the nose tip, not the skin's.")
entry("st-kpi-recovery", "Largest recovery temperature", "T_{aw} = T\\left(1 + r\\,\\tfrac{\\kappa-1}{2} M^2\\right), \\quad r = Pr^{\\frac{N+1+0.528 M^2}{3N+1+M^2}}", ("tucker_maslen1951",),
      lambda s, c: [I("M", "Mach number there", C(c, "mach"), "mach"), I("Pr", "Prandtl number of air", 0.72), I("N", "Velocity-profile exponent", 7)], None, "Screening: the temperature a skin tends to after a long time.")

# ---- Aerodynamics: high angle, roll and wind (AER-09, AER-10, AER-11; T22)
_CN_HIGH = "C_N = \\frac{A_b}{A_r}\\sin 2\\alpha\\cos\\frac{\\alpha}{2} + \\eta C_{dn}\\frac{A_p}{A_r}\\sin^2\\alpha + C_{N,fins}"
entry("aero-kpi-cp-high", "Centre of pressure at a high angle of attack", "x_{CP} = \\frac{\\sum_i C_{N,i}\\, x_{CP,i}}{\\sum_i C_{N,i}}, \\quad " + _CN_HIGH, ("jorgensen1977", "niskanen2013_ch3"),
      lambda s, c: [I("\\alpha", "Angle of attack", math.radians(C(c, "alpha_deg") or 0.0), "angle"), I("M", "Mach number", C(c, "mach"), "mach"), I("\\eta", "Finite-length factor of the crossflow drag", C(c, "eta")), I("C_N", "Normal force there", C(c, "cn"))], None)
entry("aero-kpi-cp-small", "Centre of pressure at small angles", "x_{CP} = \\frac{\\sum_i C_{N\\alpha,i}\\, x_{CP,i}}{\\sum_i C_{N\\alpha,i}}", ("barrowman1967", "niskanen2013_ch3"),
      lambda s, c: [I("M", "Mach number", C(c, "mach"), "mach"), I("C_{N\\alpha}", "Normal-force slope", C(c, "cna_linear"))], None)
entry("aero-kpi-cn-high", "Normal-force coefficient at a high angle of attack", _CN_HIGH, ("jorgensen1977", "niskanen2013_ch3"),
      lambda s, c: [I("\\alpha", "Angle of attack", math.radians(C(c, "alpha_deg") or 0.0), "angle"), I("M", "Mach number", C(c, "mach"), "mach"), I("\\eta", "Finite-length factor of the crossflow drag", C(c, "eta"))], None)
entry("aero-kpi-roll", "Roll rate from a fin misalignment", "\\omega:\\ C_{l,forcing}(\\delta) = C_{l,damping}(\\omega)", ("niskanen2013_ch3",),
      lambda s, c: [I("\\delta", "Misalignment of every fin", math.radians(C(c, "angle_deg") or 0.0), "angle"), I("v_0", "Airspeed", C(c, "speed_m_s"), "speed"), I("M", "Mach number", C(c, "mach"), "mach")], None,
      "The worst case: every fin turned the same way. One fin of n gives 1/n of it.")
entry("aero-kpi-weathercock", "Weathercocking angle", "\\beta = \\arctan\\frac{w}{v_{rail}}", ("nasa_weathercock",),
      lambda s, c: [I("w", "Wind across the rail", C(c, "wind_m_s"), "speed"), I("v_{rail}", "Rail-exit speed", C(c, "speed_m_s"), "speed")], None, "The largest turn into the wind; a small stability margin turns the rocket less.")

# ---- Aerodynamics
entry("aero-kpi-cna", "Normal-force slope", "C_{N\\alpha} = \\sum_i C_{N\\alpha,i}", ("barrowman1967", "niskanen2013_ch3"),
      lambda s, c: [I(f"C_{{N\\alpha}}\\ \\text{{{r.get('name', '')}}}", f"{r.get('name')}", r.get("cna")) for r in ((s.aero().get("table") or {}).get("rows") or [])][:8],
      lambda s, c: (s.aero().get("cna"), "ratio", None))
entry("aero-kpi-cp", "Centre of pressure", "x_{CP} = \\frac{\\sum_i C_{N\\alpha,i}\\, x_{CP,i}}{\\sum_i C_{N\\alpha,i}}", ("barrowman1967", "niskanen2013_ch3"),
      lambda s, c: [I(f"x_{{CP}}\\ \\text{{{r.get('name', '')}}}", f"{r.get('name')} CP", r.get("cp_x_m"), "length") for r in ((s.aero().get("table") or {}).get("rows") or [])][:8]
      + [I("C_{N\\alpha}", "Total normal-force slope", s.aero().get("cna"))],
      lambda s, c: (s.aero().get("cp_x_m"), "length", None))
entry("aero-kpi-margin", "Stability margin at launch", "\\mathrm{SM} = \\frac{x_{CP} - x_{CG}}{d_{ref}}", ("barrowman1967", "niskanen2013_ch3"),
      lambda s, c: [I("x_{CP}", "Centre of pressure", s.aero().get("cp_x_m"), "length"),
                    I("x_{CG}", "Centre of gravity at launch", (((s.aero().get("mass") or {}).get("launch")) or {}).get("cg_x_m"), "length"),
                    I("d_{ref}", "Reference diameter", s.aero().get("ref_length_m"), "length")],
      lambda s, c: (((s.aero().get("margin_cal") or {}).get("launch")), "stability", None))
entry("aero-kpi-cd", "Drag coefficient", "C_D = C_{D,f} + C_{D,p} + C_{D,b}", ("niskanen2013_ch3",),
      lambda s, c: [I("C_{D,f}", "Friction", ((s.aero().get("table") or {}).get("total") or {}).get("cd_friction")),
                    I("C_{D,p}", "Pressure", ((s.aero().get("table") or {}).get("total") or {}).get("cd_pressure")),
                    I("C_{D,b}", "Base", ((s.aero().get("table") or {}).get("total") or {}).get("cd_base"))],
      lambda s, c: (((s.aero().get("table") or {}).get("total") or {}).get("cd"), "ratio", None))

# ---- Rocket Designer strip (DES-09, UX-RD7)
def _parts(s: Src):
    from ..design import scene
    d = s.inputs("design")
    try:
        return [x for x in scene.build(d).get("side") or [] if not x.get("hidden")] if d else []
    except Exception:  # noqa: BLE001
        return []


entry("rd-strip-length", "Length", "L = \\max_i\\, x_{aft,i} - \\min_i\\, x_{fore,i}", ("niskanen2013_ch4",),
      lambda s, c: [I(f"x_{{aft}}\\ \\text{{{p['name']}}}", f"{p['name']} aft end", p.get("x1"), "length") for p in _parts(s) if p.get("type") in ("nose_cone", "body_tube", "transition")][:8],
      lambda s, c: (s.live().get("length_m"), "length", None))
entry("rd-strip-diameter", "Diameter", "d_{ref} = \\max_i\\, d_i \\ \\text{(body components)}", ("niskanen2013_ch3",),
      lambda s, c: [I("d_{ref}", "Reference length", s.live().get("ref_length_m"), "length")], lambda s, c: (s.live().get("diameter_m"), "length", None))
entry(("rd-strip-mass", "fc-kpi-mass"), "Lift-off mass", "m_0 = \\sum_i m_i + m_{motor}", ("niskanen2013_ch4",),
      lambda s, c: [I(f"m\\ \\text{{{p['name']}}}", p["name"], p.get("mass_kg"), "mass") for p in _parts(s)][:8]
      + [I("m_{s}", "Structure", ((s.live().get("mass") or {}).get("structure_kg")), "mass")],
      lambda s, c: (((s.live().get("mass") or {}).get("launch_kg")), "mass", None))
entry("rd-strip-mass0", "Mass without the motor", "m_s = \\sum_i m_i", ("niskanen2013_ch4",),
      lambda s, c: [I(f"m\\ \\text{{{p['name']}}}", p["name"], p.get("mass_kg"), "mass") for p in _parts(s)][:8],
      lambda s, c: (((s.live().get("mass") or {}).get("without_motor_kg")), "mass", None))
entry("rd-strip-cg", "Centre of gravity", "x_{CG} = \\frac{\\sum_i m_i x_i}{\\sum_i m_i}", ("niskanen2013_ch4",),
      lambda s, c: [I(f"x\\ \\text{{{p['name']}}}", f"{p['name']} CG", p.get("cg_x_m"), "length") for p in _parts(s)][:6]
      + [I("x_{CG,s}", "Structure CG", s.live().get("cg_structure_x_m"), "length")],
      lambda s, c: (s.live().get("cg_x_m"), "length", None))
entry("rd-strip-cp", "Centre of pressure", "x_{CP} = \\frac{\\sum_i C_{N\\alpha,i}\\, x_{CP,i}}{\\sum_i C_{N\\alpha,i}}", ("barrowman1967", "niskanen2013_ch3"),
      lambda s, c: [I("C_{N\\alpha}", "Normal-force slope", s.live().get("cna"))], lambda s, c: (s.live().get("cp_x_m"), "length", None))
entry(("rd-strip-margin", "fc-kpi-margin"), "Stability margin", "\\mathrm{SM} = \\frac{x_{CP} - x_{CG}}{d_{ref}}", ("barrowman1967", "niskanen2013_ch3"),
      lambda s, c: [I("x_{CP}", "Centre of pressure", s.live().get("cp_x_m"), "length"), I("x_{CG}", "Centre of gravity", s.live().get("cg_x_m"), "length"),
                    I("d_{ref}", "Reference diameter", s.live().get("ref_length_m"), "length")],
      lambda s, c: (s.live().get("margin_cal"), "stability", None))
entry("rd-strip-apogee", "Apogee, live estimate", "m\\dot{\\mathbf v} = \\mathbf T - \\tfrac12\\rho v^2 C_D A\\,\\hat{\\mathbf v} + m\\mathbf g", ("niskanen2013_ch4", "sutton9_ch2"),
      lambda s, c: [I("m_0", "Lift-off mass", ((s.live().get("mass") or {}).get("launch_kg")), "mass"),
                    I("v_{rail}", "Rail-exit speed", ((s.live().get("apogee") or {}).get("rail_exit_speed_m_s")), "speed"),
                    I("t_b", "Burnout", ((s.live().get("apogee") or {}).get("burnout_time_s")), "time")],
      lambda s, c: (((s.live().get("apogee") or {}).get("apogee_m")), "apogee", None), "Three degrees of freedom, gravity turn; the Flight page flies six.")

# ---- Solid Motor (SOL)
def _sk(s: Src, kid: str):
    return next((k.get("value") for k in s.solid().get("kpis") or [] if k.get("id") == kid), None)


entry("solid-kpi-total_impulse", "Total impulse", "I_t = \\int_0^{t_b} F\\, dt", ("sutton9_ch2", "sutton9_ch12"),
      lambda s, c: [I("F_{avg}", "Average thrust", _sk(s, "average_thrust"), "thrust"), I("t_b", "Burn time", _sk(s, "burn_time"), "time")],
      lambda s, c: (_sk(s, "total_impulse"), "impulse", None))
entry("solid-kpi-average_thrust", "Average thrust", "F_{avg} = \\frac{I_t}{t_b}", ("sutton9_ch2",),
      lambda s, c: [I("I_t", "Total impulse", _sk(s, "total_impulse"), "impulse"), I("t_b", "Burn time", _sk(s, "burn_time"), "time")],
      lambda s, c: (_sk(s, "average_thrust"), "thrust", None))
entry("solid-kpi-burn_time", "Burn time", "t_b:\\ F(t) \\ge \\text{threshold from ignition to tail-off}", ("sutton9_ch12",),
      lambda s, c: [I("I_t", "Total impulse", _sk(s, "total_impulse"), "impulse"), I("F_{peak}", "Peak thrust", (s.solid().get("peak") or {}).get("thrust_N"), "thrust")],
      lambda s, c: (_sk(s, "burn_time"), "time", None))
entry("solid-kpi-pc_max", "Peak chamber pressure", "p_c = \\left(K_n\\, a\\, \\rho_p\\, c^*\\right)^{\\frac{1}{1-n}}", ("sutton9_ch12", "nakka_srm"),
      lambda s, c: [I("K_n", "Kn at the peak", (s.solid().get("peak") or {}).get("kn"), "kn"),
                    I("c^*", "Effective c*", (s.solid().get("summary") or {}).get("cstar_effective_m_s"), "cstar"),
                    I("r", "Burn rate at the peak", (s.solid().get("peak") or {}).get("burn_rate_m_s"), "speed")],
      lambda s, c: (_sk(s, "pc_max"), "pressure", None))
entry("solid-kpi-isp", "Specific impulse", "I_{sp} = \\frac{I_t}{m_p\\, g_0}", ("sutton9_ch2",),
      lambda s, c: [I("I_t", "Total impulse", _sk(s, "total_impulse"), "impulse"), I("m_p", "Propellant mass", _sk(s, "propellant_mass"), "mass")],
      lambda s, c: (_sk(s, "isp"), "isp", None), G0)


def _grain_density(s: Src):
    """The motor's propellant density; of several propellants (SOL-14, T21a) mass over volume of the whole grain."""
    by = s.solid().get("by_segment") or {}
    if by.get("mixed"):
        return sum(p["propellant_mass_kg"] for p in by["propellants"]) / sum(p["propellant_mass_kg"] / p["density_kg_m3"] for p in by["propellants"])
    return (s.inputs("solid").get("propellant") or {}).get("density_kg_m3")


entry("solid-kpi-propellant_mass", "Propellant mass", "m_p = \\rho_p\\, V_{grain}", ("sutton9_ch12",),
      lambda s, c: [I("\\rho_p", "Propellant density", _grain_density(s), "density"),
                    I("L^*", "Mean L*", (s.solid().get("summary") or {}).get("lstar_mean_m"), "length")],
      lambda s, c: (_sk(s, "propellant_mass"), "mass", None))

# ---- Liquid engine (LIQ; T27). The cards show the whole engine: a gas generator's flow and exhaust are part of thrust, Isp and flows.
def _lq(s: Src, *path: str):
    d: Any = s.liquid()
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def _lq_flow(s: Src) -> list:
    return [I("\\dot m_o", "Oxidizer flow", _lq(s, "engine", "mdot_oxidizer_kg_s"), "mass_flow"), I("\\dot m_f", "Fuel flow", _lq(s, "engine", "mdot_fuel_kg_s"), "mass_flow")]


LIQ_NOTE = "Thrust, Isp and flows are the whole engine's: a gas generator's or a bleed's flow and exhaust are counted."
entry("liquid-kpi-thrust_vac", "Vacuum thrust", "F_{vac} = C_{F,vac}\\, p_c\\, A_t \\;(+\\ \\text{turbine exhaust}) = I_{sp,vac}\\, g_0\\, \\dot m", ("sutton9_ch3", "sp125"),
      lambda s, c: [I("C_{F,vac}", "Vacuum thrust coefficient", _lq(s, "performance", "cf_vac")), I("p_c", "Chamber pressure", _lq(s, "operating", "pc_Pa"), "pressure"), I("A_t", "Throat area", _lq(s, "performance", "throat_area_m2"), "area"),
                    I("I_{sp,vac}", "Vacuum Isp", _lq(s, "engine", "isp_vac_s"), "isp")], lambda s, c: (_lq(s, "engine", "thrust_vac_N"), "thrust", None), LIQ_NOTE)
entry("liquid-kpi-thrust", "Thrust at the ambient pressure", "F = F_{vac} - p_a\\, A_e", ("sutton9_ch3",),
      lambda s, c: [I("F_{vac}", "Vacuum thrust", _lq(s, "engine", "thrust_vac_N"), "thrust"), I("p_a", "Ambient pressure", _lq(s, "operating", "ambient_p_Pa"), "pressure"), I("A_e", "Exit area", _lq(s, "chamber", "exit_area_m2"), "area")],
      lambda s, c: (_lq(s, "engine", "thrust_N"), "thrust", None), "Assumes that the nozzle flows full; the page warns when the flow would separate. " + LIQ_NOTE)
entry("liquid-kpi-isp_vac", "Vacuum specific impulse", "I_{sp,vac} = \\frac{c^*\\, C_{F,vac}}{g_0} \\;(\\text{chamber}) = \\frac{F_{vac}}{\\dot m\\, g_0}\\;(\\text{engine})", ("sutton9_ch3", "rp1311"),
      lambda s, c: [I("c^*", "Characteristic velocity", _lq(s, "performance", "cstar_m_s"), "cstar"), I("C_{F,vac}", "Vacuum thrust coefficient", _lq(s, "performance", "cf_vac")), I("I_{sp,c}", "Vacuum Isp of the chamber", _lq(s, "performance", "isp_vac_s"), "isp")],
      lambda s, c: (_lq(s, "engine", "isp_vac_s"), "isp", None), LIQ_NOTE + " " + G0)
entry("liquid-kpi-isp", "Specific impulse at the ambient pressure", "I_{sp} = \\frac{F}{\\dot m\\, g_0}", ("sutton9_ch3",),
      lambda s, c: [I("F", "Thrust at the ambient pressure", _lq(s, "engine", "thrust_N"), "thrust"), I("\\dot m", "Total flow", _lq(s, "engine", "mdot_kg_s"), "mass_flow")], lambda s, c: (_lq(s, "engine", "isp_s"), "isp", None), G0)
entry("liquid-kpi-cstar", "Characteristic velocity", "c^* = \\eta_{c^*}\\, c^*_{ideal}, \\qquad c^*_{ideal} = \\frac{p_c A_t}{\\dot m}", ("rp1311", "sutton9_ch3"),
      lambda s, c: [I("c^*_{ideal}", "Ideal, from NASA CEA", _lq(s, "performance", "cstar_ideal_m_s"), "cstar"), I("\\eta_{c^*}", "Efficiency on c*", _lq(s, "performance", "cstar_efficiency"))], lambda s, c: (_lq(s, "performance", "cstar_m_s"), "cstar", None))
entry("liquid-kpi-cf_vac", "Vacuum thrust coefficient of the chamber", "C_{F,vac} = \\eta_n\\, C_{F,vac,ideal}", ("rp1311", "sutton9_ch3"),
      lambda s, c: [I("C_{F,vac,ideal}", "Ideal, from NASA CEA", _lq(s, "performance", "cf_vac_ideal")), I("\\eta_n", "Nozzle efficiency", _lq(s, "performance", "nozzle_efficiency")), I("\\varepsilon", "Area ratio", _lq(s, "performance", "eps"))],
      lambda s, c: (_lq(s, "performance", "cf_vac"), "ratio", None))
entry("liquid-kpi-mdot", "Total flow", "\\dot m = \\dot m_o + \\dot m_f", ("sutton9_ch2",), lambda s, c: _lq_flow(s), lambda s, c: (_lq(s, "engine", "mdot_kg_s"), "mass_flow", None), LIQ_NOTE)
entry("liquid-kpi-mdot_ox", "Oxidizer flow", "\\dot m_o = \\dot m\\, \\frac{O/F}{1 + O/F}", ("sutton9_ch2",),
      lambda s, c: [I("\\dot m", "Total flow", _lq(s, "engine", "mdot_kg_s"), "mass_flow"), I("O/F", "Mixture ratio of the engine", _lq(s, "engine", "of"), "of")], lambda s, c: (_lq(s, "engine", "mdot_oxidizer_kg_s"), "mass_flow", None), LIQ_NOTE)
entry("liquid-kpi-mdot_fuel", "Fuel flow", "\\dot m_f = \\frac{\\dot m}{1 + O/F}", ("sutton9_ch2",),
      lambda s, c: [I("\\dot m", "Total flow", _lq(s, "engine", "mdot_kg_s"), "mass_flow"), I("O/F", "Mixture ratio of the engine", _lq(s, "engine", "of"), "of")], lambda s, c: (_lq(s, "engine", "mdot_fuel_kg_s"), "mass_flow", None), LIQ_NOTE)

# ---- Nozzle (NOZ)
entry("noz-kpi-area_ratio", "Area ratio", "\\varepsilon = \\frac{A_e}{A_t} = \\left(\\frac{D_e}{D_t}\\right)^2", ("sutton9_ch3",),
      lambda s, c: [I("D_t", "Throat diameter", C(c, "throat_diameter_m"), "length"), I("D_e", "Exit diameter", C(c, "exit_diameter_m"), "length")], None)
entry("noz-kpi-exit_mach", "Exit Mach number",
      "\\varepsilon = \\frac{1}{M_e}\\left[\\frac{2}{\\gamma+1}\\left(1+\\frac{\\gamma-1}{2}M_e^2\\right)\\right]^{\\frac{\\gamma+1}{2(\\gamma-1)}}", ("anderson_mcf", "sutton9_ch3"),
      lambda s, c: [I("\\varepsilon", "Area ratio", C(c, "area_ratio")), I("\\gamma", "Isentropic exponent", C(c, "gamma"))], None)
entry("noz-kpi-length", "Divergent length", "L_d = \\frac{r_e - r_t}{\\tan \\alpha}\\ \\text{(conical; bell: Rao contour; others: method of characteristics)}", ("sutton9_ch3",),
      lambda s, c: [I("D_t", "Throat diameter", C(c, "throat_diameter_m"), "length"), I("D_e", "Exit diameter", C(c, "exit_diameter_m"), "length")], None)
entry("noz-kpi-cf_vac", "Vacuum thrust coefficient", "C_{F,vac} = C_{F}\\big|_{p_a = 0}", ("sutton9_ch3",),
      lambda s, c: [I("\\varepsilon", "Area ratio", C(c, "area_ratio")), I("\\gamma", "Isentropic exponent", C(c, "gamma"))], None)
entry("noz-kpi-pe", "Exit pressure", "\\frac{p_e}{p_c} = \\left(1+\\frac{\\gamma-1}{2}M_e^2\\right)^{-\\frac{\\gamma}{\\gamma-1}}", ("anderson_mcf", "sutton9_ch3"),
      lambda s, c: [I("M_e", "Exit Mach number", C(c, "exit_mach")), I("\\gamma", "Isentropic exponent", C(c, "gamma"))], None)
entry("noz-kpi-isp_vac", "Vacuum specific impulse", "I_{sp,vac} = \\frac{c^* C_{F,vac}}{g_0}", ("sutton9_ch2", "sutton9_ch3"),
      lambda s, c: [I("C_{F,vac}", "Vacuum thrust coefficient", C(c, "cf_vac")), I("c^*", "Characteristic velocity", C(c, "cstar"), "cstar")], None, G0)

# ---- Propellants (PRP)
def _pin(s: Src, *keys):
    d = s.inputs("thermo")
    for k in keys:
        if k in d:
            return d[k]
    return None


for _k, _t, _tex, _kind in (("cstar", "Characteristic velocity", "c^* = \\frac{p_c A_t}{\\dot m}", "cstar"),
                            ("Tc", "Chamber temperature", "\\min G = \\sum_j n_j \\mu_j\\ \\Rightarrow\\ T_c \\text{ (adiabatic, equilibrium)}", "temperature"),
                            ("Isp_vac", "Vacuum specific impulse", "I_{sp} = \\frac{c^* C_F}{g_0}", "isp"),
                            ("Isp_sl", "Sea-level specific impulse", "I_{sp} = \\frac{c^* C_F(p_a = 101.325\\ \\mathrm{kPa})}{g_0}", "isp"),
                            ("gamma", "Isentropic exponent", "\\gamma_s = \\left(\\frac{\\partial \\ln p}{\\partial \\ln \\rho}\\right)_s", "ratio"),
                            ("M", "Molar mass of the products", "\\mathcal{M} = \\frac{\\sum_j n_j \\mathcal{M}_j}{\\sum_j n_j}", "molar_mass")):
    entry(f"prop-kpi-{_k}", _t, _tex, ("rp1311", "sutton9_ch5", "sutton9_ch3"),
          lambda s, c: [I("p_c", "Chamber pressure", C(c, "pc_Pa") or _pin(s, "pc_Pa", "chamber_pressure_Pa"), "pressure"),
                        I("O/F", "Mixture ratio", C(c, "of") or _pin(s, "of", "mixture_ratio"), "of"),
                        I("\\varepsilon", "Area ratio", C(c, "area_ratio") or _pin(s, "area_ratio", "expansion_ratio"))], None)
entry(("prop-kpi-ideal", "prop-kpi-delivered", "prop-kpi-delivered-sl"), "Delivered specific impulse",
      "I_{sp,del} = I_{sp,ideal}\\,\\prod_k (1-\\eta_k)", ("sutton9_ch3", "sutton9_ch12"),
      lambda s, c: [I("I_{sp,ideal}", "Ideal vacuum Isp", C(c, "ideal_isp_s"), "isp"), I("\\eta", "Total loss fraction", C(c, "total_fraction"))], None)
entry("prop-kpi-loss", "Total loss", "\\eta = 1 - \\frac{I_{sp,del}}{I_{sp,ideal}}", ("sutton9_ch3",),
      lambda s, c: [I("I_{sp,ideal}", "Ideal vacuum Isp", C(c, "ideal_isp_s"), "isp"), I("I_{sp,del}", "Delivered vacuum Isp", C(c, "delivered_isp_s"), "isp")], None)
entry(("sweep-kpi-opt", "sweep-kpi-best", "sweep-kpi-pc"), "Optimum of the sweep", "O/F^* = \\arg\\max_{O/F} I_{sp}(O/F, p_c)", ("rp1311", "sutton9_ch5"),
      lambda s, c: [I("O/F^*", "Optimum mixture ratio", C(c, "of"), "of"), I("I_{sp}^*", "Best Isp", C(c, "best"), "isp"), I("p_c", "Chamber pressure", C(c, "pc_Pa"), "pressure")], None)
entry("sweep-kpi-time", "Sweep time", "t = \\sum_k t_k \\ \\text{(equilibrium points solved in the worker processes)}", ("rp1311",),
      lambda s, c: [I("N", "Points", C(c, "points"))], None)

# ---- Motor Library (MOT)
entry("ml-kpi-it", "Total impulse", "I_t = \\sum_k \\tfrac12 (F_k + F_{k+1})(t_{k+1} - t_k)", ("sutton9_ch2", "nfpa1127"),
      lambda s, c: [I("F_{avg}", "Average thrust", C(c, "average_thrust_N"), "thrust"), I("t_b", "Burn time", C(c, "burn_time_s"), "time")], None)
entry("ml-kpi-avg", "Average thrust", "F_{avg} = \\frac{I_t}{t_b}", ("sutton9_ch2",),
      lambda s, c: [I("I_t", "Total impulse", C(c, "total_impulse_Ns"), "impulse"), I("t_b", "Burn time", C(c, "burn_time_s"), "time")], None)
entry("ml-kpi-burn", "Burn time", "t_b = t_{last} - t_{first}\\ \\text{(of the published curve)}", ("sutton9_ch2",),
      lambda s, c: [I("I_t", "Total impulse", C(c, "total_impulse_Ns"), "impulse"), I("F_{avg}", "Average thrust", C(c, "average_thrust_N"), "thrust")], None)
entry("ml-kpi-peak", "Peak thrust", "F_{peak} = \\max_k F_k", ("sutton9_ch2",),
      lambda s, c: [I("I_t", "Total impulse", C(c, "total_impulse_Ns"), "impulse"), I("t_b", "Burn time", C(c, "burn_time_s"), "time")], None)

# ---- Monte Carlo (MC)
def _mstat(s: Src, k: str, f: str):
    return (((s.mc().get("stats") or {}).get(k)) or {}).get(f)


entry("mc-kpi-runs", "Runs", "N = N_{finished}\\ (\\text{failed runs left out})", ("montgomery_runger",),
      lambda s, c: [I("N_{asked}", "Runs asked", ((s.inputs("mc") or {}).get("runs")) or s.mc().get("runs_requested")), I("\\text{seed}", "Master seed", (s.inputs("mc") or {}).get("seed"))],
      lambda s, c: (s.mc().get("runs_ok"), "ratio", (c or {}).get("numOpts") or None))
entry("mc-kpi-apogee", "Mean apogee", "\\bar h = \\frac1N \\sum_{i=1}^N h_i", ("montgomery_runger",),
      lambda s, c: [I("N", "Runs", s.mc().get("runs_ok")), I("s", "Standard deviation", _mstat(s, "apogee_agl_m", "sd"), "apogee")],
      lambda s, c: (_mstat(s, "apogee_agl_m", "mean"), "apogee", None))
entry("mc-kpi-apogee-sd", "Apogee standard deviation", "s = \\sqrt{\\frac{1}{N-1}\\sum_{i=1}^N (h_i - \\bar h)^2}", ("montgomery_runger",),
      lambda s, c: [I("N", "Runs", s.mc().get("runs_ok")), I("\\bar h", "Mean apogee", _mstat(s, "apogee_agl_m", "mean"), "apogee")],
      lambda s, c: (_mstat(s, "apogee_agl_m", "sd"), "apogee", None))
entry("mc-kpi-e95", "95 % landing ellipse", "(\\mathbf x-\\bar{\\mathbf x})^T S^{-1}(\\mathbf x-\\bar{\\mathbf x}) = 2.4477^2,\\quad a = 2.4477\\sqrt{\\lambda_1}",
      ("johnson_wichern",), lambda s, c: [I("N", "Runs", s.mc().get("runs_ok")), I("s_x", "Landing east, standard deviation", _mstat(s, "landing_x_m", "sd"), "altitude"),
                                       I("s_y", "Landing north, standard deviation", _mstat(s, "landing_y_m", "sd"), "altitude")], None)
entry("mc-kpi-landing", "Mean landing distance", "\\bar d = \\frac1N \\sum_{i=1}^N \\sqrt{x_i^2 + y_i^2}", ("montgomery_runger",),
      lambda s, c: [I("N", "Runs", s.mc().get("runs_ok")), I("s", "Standard deviation", _mstat(s, "landing_distance_m", "sd"), "altitude")],
      lambda s, c: (_mstat(s, "landing_distance_m", "mean"), "altitude", None))

# ---- Flowfield Studio (CFD; T28). Every number is worked out again from the finished field by the engine.
def _ff(s: Src, *path: str):
    d: Any = s.flowfield()
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d


FLOW_NOTE = "From the finished flow field. An estimate: one perfect gas that does not react, no turbulence, no measured plume compared."
entry("cfd-kpi-cells", "Cells of the mesh", "N = \\sum \\text{cells that hold gas}", ("app_methods",),
      lambda s, c: [I("n_i", "Columns", _ff(s, "mesh", "columns")), I("n_j", "Rows", _ff(s, "mesh", "rows"))], lambda s, c: (_ff(s, "mesh", "cells"), "ratio", None), "Above the nozzle's wall the block has empty cells, so N is less than columns times rows.")
entry("cfd-kpi-orders", "Residual drop", "\\log_{10} \\frac{\\max(R_1 \\ldots R_5)}{\\min R}, \\qquad R = \\sqrt{\\tfrac1N \\sum_i (\\Delta\\rho_i / \\Delta t_i)^2}", ("app_methods", "blazek2015"),
      lambda s, c: [I("n", "Iterations", _ff(s, "convergence", "iterations")), I("\\dot m_{out}/\\dot m_{in} - 1", "Mass balance", _ff(s, "convergence", "balance")), I("\\Delta", "Change of thrust and Mach number over 2,000 iterations", _ff(s, "convergence", "change"))],
      lambda s, c: (_ff(s, "convergence", "orders"), "mach", None), "Four orders of ten end a run. With 32-bit numbers it may stop earlier; the run then ends when thrust, Mach number and mass flow stand still.")
entry("cfd-kpi-mach", "Exit Mach number", "\\bar M_e = \\frac{\\int M\\,\\rho u\\, \\mathrm dA}{\\int \\rho u\\, \\mathrm dA}", ("blazek2015", "app_methods"),
      lambda s, c: [I("M_{1D}", "One-dimensional flow at this area ratio", _ff(s, "one_dimensional", "mach"), "mach"), I("\\dot m", "Mass flow through the exit", _ff(s, "exit", "mdot_kg_s"), "mass_flow")], lambda s, c: (_ff(s, "exit", "mach"), "mach", None),
      "The average weighted with the mass flow. " + FLOW_NOTE)
entry("cfd-kpi-thrust", "Thrust", "F = \\int_{A_e} (\\rho u^2 + p)\\, \\mathrm dA - p_a A_e", ("sutton9_ch2", "app_methods"),
      lambda s, c: [I("F_{vac}", "Thrust in a vacuum", _ff(s, "exit", "thrust_vac_N"), "thrust"), I("p_a", "Ambient pressure", _ff(s, "case", "ambient_p_Pa"), "pressure"), I("r_e", "Exit radius", _ff(s, "mesh", "exit_radius_m"), "length")],
      lambda s, c: (_ff(s, "exit", "thrust_N"), "thrust", None), FLOW_NOTE)
entry("cfd-kpi-isp", "Specific impulse", "I_{sp} = \\frac{F}{\\dot m\\, g_0}", ("sutton9_ch2",),
      lambda s, c: [I("F", "Thrust", _ff(s, "exit", "thrust_N"), "thrust"), I("\\dot m", "Mass flow through the exit", _ff(s, "exit", "mdot_kg_s"), "mass_flow")], lambda s, c: (_ff(s, "exit", "isp_s"), "isp", None), FLOW_NOTE + " " + G0)


# the port of the solid motor and the outside of the rocket (T29)
def _fastest(s: Src) -> dict:
    return max(_ff(s, "port", "core") or [{}], key=lambda r: r.get("mach") or 0.0)


def _settled(s: Src) -> int:
    return sum(1 for r in _ff(s, "sweep") or [] if r.get("converged"))


def _airspeed(s: Src) -> list:
    """Speed of sound and speed of the air that belong to the Mach number shown."""
    from ..aero.drag import isa
    h, m = _ff(s, "body", "altitude_m"), _ff(s, "case", "mach")
    if h is None or m is None:
        return []
    a = isa(h).speed_of_sound
    return [I("a", "Speed of sound", a, "speed"), I("v", "Speed of the air ahead", m * a, "speed")]


PORT_NOTE = "From the finished flow at one instant of the burn. An estimate: no friction, and the flow does not change the burn rate."
BODY_NOTE = "From the finished flow round the bodies on the axis, at zero angle of attack. An estimate: no friction, fins and base drag are not in it."
entry("cfd-kpi-core", "Highest Mach number in the port", "\\bar M = \\frac{\\int M\\,\\rho u\\, \\mathrm dA}{\\int \\rho u\\, \\mathrm dA} \\text{ at the aft end of a segment}", ("anderson_mcf", "app_methods"),
      lambda s, c: [I("i", "Segment", _fastest(s).get("segment")), I("M_{1D}", "The same gas through the same area, one-dimensional", _fastest(s).get("mach_1d"), "mach"), I("\\dot m", "Gas that passes there", _fastest(s).get("mdot_kg_s"), "mass_flow")],
      lambda s, c: (_fastest(s).get("mach"), "mach", None), "The average weighted with the mass flow. " + PORT_NOTE)
entry("cfd-kpi-head", "Pressure at the head end", "p_{head} = p(x = x_{head},\\ r = 0)", ("culick1966", "app_methods"),
      lambda s, c: [I("p_{0,n}", "Total pressure ahead of the nozzle", _ff(s, "port", "nozzle_total_pressure_Pa"), "pressure"), I("p_c", "Chamber pressure of the motor's simulation", _ff(s, "port", "motor_pressure_Pa"), "pressure")],
      lambda s, c: (_ff(s, "port", "head_pressure_Pa"), "pressure", None), "The gas loses pressure on its way along the port, so the head end is above the nozzle's total pressure. " + PORT_NOTE)
entry("cfd-kpi-mdot", "Mass flow", "\\dot m = \\int_{A_e} \\rho u\\, \\mathrm dA", ("app_methods",),
      lambda s, c: [I("\\dot m_{grain}", "Gas from the burning faces", _ff(s, "exit", "mdot_in_kg_s"), "mass_flow"), I("\\dot m_{motor}", "Mass flow of the motor's simulation", _ff(s, "port", "motor_mdot_kg_s"), "mass_flow")],
      lambda s, c: (_ff(s, "port", "mdot_kg_s"), "mass_flow", None), PORT_NOTE)
entry("cfd-kpi-at", "Mach number shown", "M_\\infty = \\frac{v}{a}", ("app_methods",), lambda s, c: [I("h", "Altitude of the air", _ff(s, "body", "altitude_m"), "altitude"), *_airspeed(s)], lambda s, c: (_ff(s, "case", "mach"), "mach", None),
      "The project keeps the picture of one Mach number of a sweep, and the drag of all of them.")
entry("cfd-kpi-cd", "Pressure drag coefficient of the body", "C_{D,p} = \\frac{1}{q_\\infty A_{ref}} \\int_{body} (p - p_\\infty)\\, \\mathrm dA_x", ("mccoy1981", "app_methods"),
      lambda s, c: [I("M_\\infty", "Mach number", _ff(s, "case", "mach"), "mach"), I("A_{ref}", "Reference area", _ff(s, "body", "outline", "ref_area_m2"), "area"), I("L", "Length of the body", _ff(s, "body", "length_m"), "length")],
      lambda s, c: (_ff(s, "body", "cd"), "ratio", None), BODY_NOTE)
entry("cfd-kpi-points", "Mach numbers settled", "n = \\#\\{M_i : \\text{the flow has settled}\\}", ("app_methods",), lambda s, c: [I("N", "Mach numbers worked out", len(_ff(s, "sweep") or []) or None), I("N_0", "Mach numbers not settled", len(_ff(s, "sweep") or []) - _settled(s))],
      lambda s, c: (_settled(s), "ratio", {"sig": max(1, len(str(_settled(s))))}), "Only a settled flow is sent to Aerodynamics.")

# ---- Optimize: the best rocket, the best engine and what counts most (OPT-01..03, OPT-05; T30)
def _opt_out(key: Any) -> dict:
    """Name and kind of a number that the optimiser knows, as the page has them."""
    from ..opt import chain
    label, kind, _ = chain.OUTPUTS.get(str(key), (str(key), "ratio", ""))
    return {"label": label, "kind": kind}


def _opt_goal(s: Src) -> dict:
    return s.opt("rocket").get("goal") or {}


def _opt_best(s: Src) -> dict:
    return s.opt("rocket").get("best") or {}


def _opt_moved(s: Src, when: str) -> list:
    return [_opt_in(f"x_{{{i}}}", v, v.get(when)) for i, v in enumerate((_opt_best(s).get("variables") or [])[:8], 1)]


def _opt_in(symbol: str, v: dict, x: Any, name: str = "") -> dict | None:
    """An input of the rocket; angles that the project keeps in degrees read in degrees."""
    what = name or " ".join(q for q in (v.get("part"), str(v.get("label")).lower()) if q)
    k = v.get("kind") or "ratio"
    if k in ("angle", "angle_deg"):
        x = None if _num(x) is None else math.radians(float(x)) if k == "angle_deg" else x
        return I(symbol, what, x, "angle", {"overrides": {"angle": "deg"}})
    return I(symbol, what, x, k)


def _opt_count(n: Any) -> tuple | None:
    return None if n is None else (n, "ratio", {"sig": max(1, len(str(int(n))))})


def _opt_value(s: Src, values: dict) -> tuple | None:
    k = _opt_goal(s).get("key")
    return (values.get(k), _opt_out(k).get("kind") or "ratio", None) if k in values else None


def _eng(s: Src, *path: str) -> Any:
    x: Any = s.opt("engine")
    for k in path:
        x = x.get(k) if isinstance(x, dict) else None
    return x


def _eng_goal(s: Src, when: str) -> Any:
    k = _eng(s, "goal")
    return _eng(s, "flight", when, k) if k == "apogee_m" else _eng(s, when, str(k))


def _slope_row(s: Src, c: dict) -> dict:
    """The input that moves the shown number most (the page leaves out the Monte Carlo's copies of the rail's angles, as here)."""
    k = C(c, "output")
    rows = [r for r in s.opt("sensitivity").get("rows") or [] if r.get("id") not in ("spread:rail_inclination", "spread:rail_heading")]
    return max(rows, key=lambda r: abs((r.get("effect") or {}).get(k) or 0.0), default={})


def _slope_inputs(s: Src, c: dict) -> list:
    r, k = _slope_row(s, c), C(c, "output")
    if not r:
        return []
    return [_opt_in("p", r, r.get("value")), _opt_in("\\Delta p", r, r.get("step"), "One step of it"),
            I("e", "Percent of the result per percent of the input", (r.get("elasticity") or {}).get(k)), I("y", _opt_out(k).get("label") or str(k), (s.opt("sensitivity").get("outputs") or {}).get(k), _opt_out(k).get("kind") or "ratio")]


OPT_NOTE = "Flown with the app's own flight in three degrees of freedom; the numbers of the rocket are rounded to what can be built. The table below shows the same rocket in six degrees of freedom."
entry("opt-best", "The best rocket found", "J(\\mathbf x^*) = \\max_{\\mathbf x}\\, J(\\mathbf x) \\quad\\text{with}\\quad \\mathbf x_{min} \\le \\mathbf x \\le \\mathbf x_{max},\\; g_{min} \\le g_i(\\mathbf x) \\le g_{max}",
      ("ragonneau2022", "kraft1988", "app_methods"), lambda s, c: _opt_moved(s, "after") + [I("N", "Rockets flown", s.opt("rocket").get("flights"))], lambda s, c: _opt_value(s, _opt_best(s).get("values") or {}),
      "For a smallest value the least is searched, for a target the smallest distance to it. " + OPT_NOTE)
entry("opt-before", "The rocket before, or the wanted value", "J(\\mathbf x_0)", ("app_methods",),
      lambda s, c: _opt_moved(s, "before"),
      lambda s, c: (_opt_goal(s).get("target"), _opt_out(_opt_goal(s).get("key")).get("kind") or "ratio", None) if _opt_goal(s).get("kind") == "target" else _opt_value(s, s.opt("rocket").get("before") or {}),
      "The project's rocket as it was when the study started, flown the same way as all the others.")
entry("opt-flights", "Rockets flown", "N = N_{search} + 2", ("app_methods",),
      lambda s, c: [I("N_{max}", "Most flights you allowed", (s.opt("rocket").get("spec") or {}).get("max_flights")), I("N_g", "Of them with the exact slopes", s.opt("rocket").get("gradients"))], lambda s, c: _opt_count(s.opt("rocket").get("flights")),
      "The two extra ones are the rocket as it was and the best one after its numbers were rounded.")
entry("opt-limits", "Limits the best rocket keeps", "n = \\#\\{i : g_{min,i} \\le g_i(\\mathbf x^*) \\le g_{max,i}\\}", ("app_methods",),
      lambda s, c: [I("m", "Limits set", len(s.opt("rocket").get("constraints") or []))], lambda s, c: _opt_count(_opt_best(s).get("limits_kept")),
      "A limit counts as kept when it is missed by less than 0.05 % of its value, the size of the rounding.")
entry("opt-engine-best", "The best engine found", "I_{sp} = \\eta_{c^*}\\,\\frac{c^*(O/F, p_c)}{g_0}\\left(\\eta_n\\, C_{F,vac}(\\varepsilon) - \\varepsilon\\,\\frac{p_a}{p_c}\\right)", ("sutton9_ch3", "sp125", "app_methods"),
      lambda s, c: [I("O/F", "Mixture ratio", _eng(s, "after", "of")), I("\\varepsilon", "Expansion ratio", _eng(s, "after", "eps")), I("p_c", "Chamber pressure", _eng(s, "after", "pc_Pa"), "pressure"),
                    I("p_a", "Outside pressure", _eng(s, "ambient_p_Pa"), "pressure"), I("\\eta_{c^*}", "Combustion efficiency", _eng(s, "efficiency", "cstar")), I("\\eta_n", "Nozzle efficiency", _eng(s, "efficiency", "nozzle"))],
      lambda s, c: (_eng_goal(s, "after"), "altitude" if _eng(s, "goal") == "apogee_m" else "isp", None),
      "For the largest apogee each engine is worked out with the same thrust and the same propellant burned, and flown in the rocket. " + G0)
entry("opt-engine-of", "Best mixture ratio", "\\frac{\\partial J}{\\partial (O/F)} = 0", ("sutton9_ch5", "sp125"), lambda s, c: [I("O/F_0", "Before", _eng(s, "before", "of"))], lambda s, c: (_eng(s, "after", "of"), "ratio", None),
      "Rounded to a hundredth. At the end of its range the slope is not zero, and the page says so.")
entry("opt-engine-eps", "Best expansion ratio", "p_e(\\varepsilon) = \\frac{p_a}{\\eta_n}", ("sutton9_ch3", "app_methods"),
      lambda s, c: [I("p_a", "Outside pressure", _eng(s, "ambient_p_Pa"), "pressure"), I("\\eta_n", "Nozzle efficiency", _eng(s, "efficiency", "nozzle")), I("p_e", "Exit pressure of the best nozzle", _eng(s, "after", "exit_pressure_Pa"), "pressure"), I("\\varepsilon_0", "Before", _eng(s, "before", "eps"))],
      lambda s, c: (_eng(s, "after", "eps"), "ratio", None), "The condition for the best specific impulse. For the apogee the outside pressure falls as the rocket climbs, and the nozzle's mass counts.")
entry("opt-engine-pc_Pa", "Best chamber pressure", "p_c^* = \\arg\\max_{p_c} J", ("sutton9_ch3", "app_methods"), lambda s, c: [I("p_{c,0}", "Before", _eng(s, "before", "pc_Pa"), "pressure")], lambda s, c: (_eng(s, "after", "pc_Pa"), "pressure", None),
      "The specific impulse grows with the chamber pressure without end, so its best value is the end of the range you gave. For the apogee heavier tanks work against it.")
entry("opt-sens-top", "The input that counts most", "\\Delta y = \\left|\\frac{\\partial y}{\\partial p}\\right|\\,\\Delta p", ("griewank_walther2008", "app_methods"), _slope_inputs,
      lambda s, c: (abs((_slope_row(s, c).get("effect") or {}).get(C(c, "output")) or 0.0), _opt_out(C(c, "output")).get("kind") or "ratio", {"sig": 3}) if _slope_row(s, c) else None,
      "The slope is worked out together with the flight itself (automatic differentiation), at your design. A step is one percent of the input, or the step the table names.")
entry("opt-sens-now", "The flight the slopes belong to", "y = f(p_1, \\dots, p_n)", ("app_methods",), lambda s, c: [I("n", "Inputs worked out", len(s.opt("sensitivity").get("rows") or []) or None)],
      lambda s, c: ((s.opt("sensitivity").get("outputs") or {}).get(C(c, "output")), _opt_out(C(c, "output")).get("kind") or "ratio", None), "The app's own flight in three degrees of freedom, as in the Monte Carlo's fast mode.")
entry("opt-sens-inputs", "Inputs worked out", "n = n_{all} - n_{left\\,out}", ("app_methods",),
      lambda s, c: [I("n_{left\\,out}", "Inputs left out, each with its reason", len(s.opt("sensitivity").get("left_out") or []))], lambda s, c: _opt_count(len(s.opt("sensitivity").get("rows") or [])) if s.opt("sensitivity") else None,
      "Every number of the rocket, the motor, the parachutes and the launch site that the flight reads.")

# ---- Flight Card and Certification pages (T17)
entry(("fc-kpi-it", "cert-kpi-it"), "Total impulse of the motor configuration", "I_t = \\sum_{motors} \\int F\\, dt", ("sutton9_ch2", "nfpa1127"),
      lambda s, c: [I("N", "Motors lit together", C(c, "count") or 1)], lambda s, c: (((s.live().get("motor") or {}).get("configuration") or {}).get("total_impulse_Ns"), "impulse", None))
entry(("fc-kpi-apogee",), "Predicted apogee", "h_{apo} = \\max_t\\, z(t) - z_{site}", ("rocketpy2021",),
      lambda s, c: [I("t_{apo}", "Time of apogee", s.fsum().get("apogee_t_s"), "time")] + _flight_common(s),
      lambda s, c: (s.fsum().get("apogee_agl_m"), "apogee", None))
entry(("fc-kpi-rail", "cert-kpi-rail"), "Rail-exit speed", "v_{rail} = \\lVert \\mathbf v(t_{rail}) \\rVert", ("rocketpy2021",),
      lambda s, c: [I("t_{rail}", "Time the last button leaves the rail", s.fsum().get("rail_exit_t_s"), "time")] + _flight_common(s)[:2],
      lambda s, c: (s.fsum().get("rail_exit_speed_m_s"), "speed", None))
entry(("cert-kpi-margin",), "Stability margin", "\\mathrm{SM} = \\frac{x_{CP} - x_{CG}}{d_{ref}}", ("barrowman1967", "niskanen2013_ch3"),
      lambda s, c: [I("x_{CP}", "Centre of pressure", s.live().get("cp_x_m"), "length"), I("x_{CG}", "Centre of gravity", s.live().get("cg_x_m"), "length"),
                    I("d_{ref}", "Reference diameter", s.live().get("ref_length_m"), "length")], lambda s, c: (s.live().get("margin_cal"), "stability", None))
entry(("cert-kpi-checks",), "Checklist items done", "n_{done} = \\#\\{\\text{items whose status is done}\\}", ("app_methods",),
      lambda s, c: [I("n", "Items for this level", C(c, "items"))], None)


def calc(sc: Any, cid: str, value: Any = None, kind: str | None = None, context: dict | None = None) -> dict:
    """The Show calculation of KPI `cid` (unknown ids raise KeyError: every KPI must have an entry, verify_T17 K1)."""
    e = CALCS.get(cid)
    if e is None:
        raise KeyError(cid)
    s = Src(sc)
    ctx = dict(context or {})
    inputs = [x for x in (e["inputs"](s, ctx) or []) if x]
    res = e["result"](s, ctx) if e.get("result") else None
    rv, rkind, ropts = (res or (None, kind, None))
    from_page = rv is None or _num(rv) is None
    if from_page:
        rv, rkind = value, kind or (res[1] if res else "ratio")
        ropts = (ctx.get("numOpts") or None)
    if not inputs:
        inputs = [x for x in [I("x", "Value on the card", value, kind or "ratio", ctx.get("numOpts") or None)] if x]
    return {"id": cid, "title": e["title"], "formula": e["tex"], "inputs": inputs, "steps": [],
            "result": {"name": e["title"], "symbol": "", "value": _num(rv), "kind": rkind or "ratio", **({"opts": ropts} if ropts else {})},
            "refs": list(e["refs"]), "references": [ref_text(r) for r in e["refs"]], "note": e.get("note") or "",
            "source": "the card" if from_page else "the solved result"}
