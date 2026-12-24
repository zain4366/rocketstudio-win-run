"""The segment-sum solution of verify_T21a S2 and of validation/cases/V-SOL-14: burn time, greatest pressure, vacuum impulse and burnouts of a stack of
BATES segments of different propellants, worked out here on its own (standard library only; nothing of rocketstudio is imported).

What it solves (the classic quasi-steady motor, no ignition fill and no tail-off)
  burning area of a BATES segment after web w    A = pi/2 (D^2 - (d + 2w)^2) + pi (d + 2w)(L - 2w)
  mass balance at every instant                  p At / c*(y) = sum over segments of rho_i A_i(w_i) r_i(p),   r_i = a_i p^n_i by pressure range
  mixture of the streams                         y_i = m_i / sum m;  R = sum y R_i;  cp = sum y cp_i;  T = sum y cp_i T_i / cp;  gamma = cp / (cp - R)
                                                 c* = (sum y eta_i) sqrt(R T / gamma) ((gamma + 1)/2)^((gamma + 1)/(2 (gamma - 1)))
  vacuum thrust                                  F = [lambda (Cf_vac - (pe/pc) eps) + (pe/pc) eps] p At, ideal Cf at the mixture's gamma, lambda = (1 + cos a)/2
  the burn ends with the last burnout            (in these stacks the thrust stays well above the 5 % of its peak at which the app ends a burn)
  webs                                           dw_i/dt = r_i(p), by a fourth-order Runge-Kutta step that ends exactly on every burnout
The pressure is found by bisection on ln p. Halving the time step moves nothing by more than 1e-5 (`main` prints it).

    python tools/t21a/segment_sum.py                 the five stacks and their numbers
    python tools/t21a/segment_sum.py --case          the same as JSON, as validation/cases/V-SOL-14/case.yaml holds them
"""

from __future__ import annotations

import json
import math
import sys

R_UNIVERSAL = 8.31446261815324
D, CORE, LENGTH = 0.050, 0.018, 0.085                       # m, every segment
HALF_ANGLE = math.radians(15.0)

# Performance values made up for this comparison (not measured propellants): rate at 5 MPa in m/s, exponent, chamber temperature, molar mass, gamma, density
SLOW = {"r5": 0.0065, "n": 0.35, "Tc": 1600.0, "M": 0.040, "g": 1.13, "rho": 1840.0, "eta": 1.0}
FAST = {"r5": 0.0100, "n": 0.35, "Tc": 1600.0, "M": 0.040, "g": 1.13, "rho": 1840.0, "eta": 1.0}
STEEP = {"r5": 0.0085, "n": 0.55, "Tc": 1600.0, "M": 0.040, "g": 1.13, "rho": 1760.0, "eta": 1.0}
HOT = {"r5": 0.0065, "n": 0.35, "Tc": 2800.0, "M": 0.024, "g": 1.21, "rho": 1840.0, "eta": 1.0}
HOT_STEEP = {"r5": 0.0090, "n": 0.45, "Tc": 2900.0, "M": 0.0245, "g": 1.20, "rho": 1700.0, "eta": 0.95}
RANGED = {"r5": 0.0080, "n": 0.60, "Tc": 1600.0, "M": 0.040, "g": 1.13, "rho": 1840.0, "eta": 1.0, "break": 3.5e6, "n_above": 0.10}

STACKS = {
    "equal_exponent": {"throat": 0.0092, "exit": 0.023, "propellants": [SLOW, FAST], "segments": [0, 0, 1]},
    "different_exponents": {"throat": 0.0095, "exit": 0.024, "propellants": [SLOW, STEEP], "segments": [0, 1, 0]},
    "different_gas": {"throat": 0.0105, "exit": 0.028, "propellants": [SLOW, HOT], "segments": [0, 0, 1]},
    "three_propellants": {"throat": 0.0120, "exit": 0.031, "propellants": [SLOW, STEEP, HOT_STEEP], "segments": [0, 1, 2, 0]},
    "pressure_ranges": {"throat": 0.0098, "exit": 0.024, "propellants": [RANGED, SLOW], "segments": [0, 1, 0]},
}


def ranges(p: dict) -> list[dict]:
    """The burn-rate law as pressure ranges (SI): r5 is the rate at 5 MPa of the lowest range's formula; a second range continues it."""
    a = p["r5"] / 5.0e6 ** p["n"]
    if "break" not in p:
        return [{"p_min_Pa": 0.0, "p_max_Pa": 5.0e7, "a_m_s_Pa_n": a, "n": p["n"]}]
    b = p["break"]
    return [{"p_min_Pa": 0.0, "p_max_Pa": b, "a_m_s_Pa_n": a, "n": p["n"]}, {"p_min_Pa": b, "p_max_Pa": 5.0e7, "a_m_s_Pa_n": a * b ** (p["n"] - p["n_above"]), "n": p["n_above"]}]


def rate(law: list[dict], p: float) -> float:
    r = law[0] if len(law) == 1 or p < law[0]["p_max_Pa"] else law[1]
    return r["a_m_s_Pa_n"] * p ** r["n"]


def area(w: float) -> float:
    d = CORE + 2.0 * w
    return 0.5 * math.pi * (D * D - d * d) + math.pi * d * (LENGTH - 2.0 * w)


def exit_mach(eps: float, g: float) -> float:
    lo, hi = 1.0, 50.0
    for _ in range(200):
        m = 0.5 * (lo + hi)
        a = (2.0 / (g + 1.0) * (1.0 + 0.5 * (g - 1.0) * m * m)) ** ((g + 1.0) / (2.0 * (g - 1.0))) / m
        lo, hi = (m, hi) if a < eps else (lo, m)
    return 0.5 * (lo + hi)


def coefficients(eps: float, g: float) -> tuple[float, float]:
    """(pe/pc, ideal vacuum thrust coefficient)."""
    pr = (1.0 + 0.5 * (g - 1.0) * exit_mach(eps, g) ** 2) ** (-g / (g - 1.0))
    cf = math.sqrt(2.0 * g * g / (g - 1.0) * (2.0 / (g + 1.0)) ** ((g + 1.0) / (g - 1.0)) * (1.0 - pr ** ((g - 1.0) / g))) + pr * eps
    return pr, cf


def solve(stack: dict, dt: float = 4.0e-3) -> dict:
    props, which = stack["propellants"], stack["segments"]
    laws = [ranges(p) for p in props]
    At, eps = 0.25 * math.pi * stack["throat"] ** 2, (stack["exit"] / stack["throat"]) ** 2
    lam, web = 0.5 * (1.0 + math.cos(HALF_ANGLE)), 0.5 * (D - CORE)
    R = [R_UNIVERSAL / p["M"] for p in props]
    cp = [p["g"] * r / (p["g"] - 1.0) for p, r in zip(props, R)]
    N = range(len(props))
    count = [which.count(k) for k in N]
    cache: dict[float, tuple[float, float]] = {}

    def streams(w: list[float], p: float) -> list[float]:
        return [props[k]["rho"] * count[k] * area(w[k]) * rate(laws[k], p) if w[k] < web else 0.0 for k in N]

    def gas(m: list[float]) -> tuple[float, float]:
        """(c*, gamma) of the mixture."""
        s = sum(m)
        y = [x / s for x in m]
        Rm, cpm = sum(a * b for a, b in zip(y, R)), sum(a * b for a, b in zip(y, cp))
        T = sum(a * b * p["Tc"] for a, b, p in zip(y, cp, props)) / cpm
        g = cpm / (cpm - Rm)
        return sum(a * p["eta"] for a, p in zip(y, props)) * math.sqrt(Rm * T / g) * (0.5 * (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0))), g

    def pressure(w: list[float]) -> float:
        lo, hi = math.log(1.0e4), math.log(4.0e7)
        for _ in range(60):
            u = 0.5 * (lo + hi)
            p = math.exp(u)
            m = streams(w, p)
            lo, hi = (u, hi) if sum(m) * gas(m)[0] > p * At else (lo, u)
        return math.exp(0.5 * (lo + hi))

    def slopes(w: list[float], burning: list[int]) -> tuple[list[float], float, float]:
        """(web rates, vacuum thrust, pressure); a propellant that is gone stays gone."""
        p = pressure(w)
        g = round(gas(streams(w, p))[1], 7)
        if g not in cache:
            cache[g] = coefficients(eps, g)
        pr, cf = cache[g]
        return [rate(laws[k], p) if k in burning else 0.0 for k in N], (lam * (cf - pr * eps) + pr * eps) * p * At, p

    t, w, impulse, p_max, out = 0.0, [0.0] * len(props), 0.0, 0.0, {}
    while len(out) < len(props):
        burning = [k for k in N if k not in out]
        k1, f1, p1 = slopes(w, burning)
        p_max = max(p_max, p1)

        def step(h: float) -> tuple[list[float], float]:
            inside = web * (1.0 - 1e-13)                      # a stage past the burnout still sees the segment's last area
            at = lambda k, s: [min(x + s * y, inside) if j in burning else x for j, (x, y) in enumerate(zip(w, k))]  # noqa: E731
            k2, f2, _ = slopes(at(k1, 0.5 * h), burning)
            k3, f3, _ = slopes(at(k2, 0.5 * h), burning)
            k4, f4, _ = slopes(at(k3, h), burning)
            return [x + h / 6.0 * (a + 2.0 * b + 2.0 * c + d) for x, a, b, c, d in zip(w, k1, k2, k3, k4)], h / 6.0 * (f1 + 2.0 * f2 + 2.0 * f3 + f4)
        h = dt
        nxt, di = step(h)
        if max(nxt[k] for k in burning) >= web:
            lo, hi = 0.0, h
            for _ in range(45):                              # the step that ends on the first burnout
                h = 0.5 * (lo + hi)
                nxt, di = step(h)
                lo, hi = (lo, h) if max(nxt[k] for k in burning) >= web else (h, hi)
            first = max(burning, key=lambda k: nxt[k])
            p_max = max(p_max, pressure([min(x, web * (1.0 - 1e-13)) for x in nxt]))
            nxt = [web if k == first or nxt[k] >= web * (1.0 - 1e-9) else x for k, x in enumerate(nxt)]
            out.update({k: t + h for k in burning if nxt[k] >= web})
        t, w, impulse = t + h, nxt, impulse + di
    return {"pc_max_Pa": p_max, "total_impulse_vac_Ns": impulse, "burn_time_s": t, "burnout_s": [out[k] for k in which]}


def motor_inputs(stack: dict) -> dict:
    """The stack as modules.solid.inputs. A propellant's Tc, molar mass and gamma go in as reference values; no c* is given, so it is the ideal one."""
    def prop(k: int) -> dict:
        p = stack["propellants"][k]
        return {"name": f"Test propellant {k + 1}", "density_kg_m3": p["rho"], "combustion_efficiency": p["eta"],
                "reference": {"Tc_K": p["Tc"], "M_kg_mol": p["M"], "gamma": p["g"], "source": "made-up values of tools/t21a/segment_sum.py"},
                "burn_rate": {"ranges": ranges(p), "source": "made-up values of tools/t21a/segment_sum.py"}}
    seg = {"shape": "bates", "outer_diameter_m": D, "length_m": LENGTH, "core_diameter_m": CORE}
    return {"mode": "grain", "propellant": prop(0), "more_propellants": [dict(prop(k), key=f"p{k + 1}") for k in range(1, len(stack["propellants"]))],
            "segments": [dict(seg, **({"propellant_key": f"p{k + 1}"} if k else {})) for k in stack["segments"]],
            "nozzle": {"throat_diameter_m": stack["throat"], "exit_diameter_m": stack["exit"], "half_angle_rad": HALF_ANGLE, "efficiency": 1.0}, "ambient_p_Pa": 101325.0}


def main(argv: list[str]) -> int:
    rows = []
    for name, s in STACKS.items():
        a = solve(s)
        if "--case" in argv:
            rows.append({"name": name, "inputs": motor_inputs(s), "expected": {k: [round(x, 9) for x in v] if isinstance(v, list) else float(f"{v:.9g}") for k, v in a.items()}})
            continue
        b = solve(s, 8.0e-3)
        move = max(abs(x / y - 1.0) for k in a for x, y in zip(*(v if isinstance(v, list) else [v] for v in (a[k], b[k]))))
        print(f"{name:20s} pc,max {a['pc_max_Pa'] / 1e6:7.4f} MPa   I,vac {a['total_impulse_vac_Ns']:8.2f} N s   burn {a['burn_time_s']:.4f} s   burnouts "
              + " ".join(f"{x:.4f}" for x in a["burnout_s"]) + f"   step halved: {move:.1e}")
    if rows:
        print(json.dumps(rows, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
