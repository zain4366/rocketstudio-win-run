"""Independent rocket-performance reference with Cantera (T1, V-THERMO-10..15). DEV ONLY.

Runs in D:\\rocket\\venv-dev (Cantera, BSD-3-Clause), never in the shipped engine. Shares
nothing with NASA CEA's code: the chamber state, throat, exit and every performance number
are computed here from first principles.

  chamber   HP equilibrium at pc: find T so that h(T, pc; equilibrium) = h0 (reactants)
  shifting  equilibrium along s = s_c (SP); frozen_chamber: composition fixed at chamber
  throat    pressure that maximises mass flux G = rho u, u = sqrt(2 (h0 - h))
  exit      supersonic pressure where A/At = G_t / G = eps
  c*        pc / G_t;  c_vac = u_e + pe / G_e;  Isp = c / g0
  gamma_s   d ln p / d ln rho along the chamber isentrope (central difference, +/-0.2 %)
  M         kg of mixture per mole of gas (CEA's "M (1/n)" definition)

What is shared with CEA, on purpose: the NASA Glenn species thermodynamic data (Cantera's
nasa_gas.yaml / nasa_condensed.yaml are converted from the same database) and the reactant
enthalpies (case.yaml). So this checks the solver, the expansion and the performance
arithmetic, not the data. Condensed phases are handled as separate pure phases in a
Cantera Mixture, each used only inside its own fitted temperature range (as CEA does).

Usage (dev venv):  python tools/thermo_ref/cantera_ref.py [--cases V-THERMO-10,...] [--out file]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import cantera as ct

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "validation" / "cases"
G0 = 9.80665
RU = ct.gas_constant            # J/(kmol K)

ATOMIC_WEIGHT = {"H": 1.008, "C": 12.011, "N": 14.007, "O": 15.999, "K": 39.0983}


# ---------------------------------------------------------------- small numerics (no scipy)

def bisect(f, a, b, tol=1e-11, maxit=200):
    fa, fb = f(a), f(b)
    if fa == 0:
        return a
    if fb == 0:
        return b
    if fa * fb > 0:
        raise ValueError(f"root not bracketed: f({a})={fa}, f({b})={fb}")
    for _ in range(maxit):
        m = 0.5 * (a + b)
        fm = f(m)
        if fm == 0 or abs(b - a) < tol * max(1.0, abs(m)):
            return m
        if fa * fm < 0:
            b, fb = m, fm
        else:
            a, fa = m, fm
    return 0.5 * (a + b)


def golden_max(f, a, b, tol=1e-9, maxit=200):
    g = (math.sqrt(5) - 1) / 2
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = f(c), f(d)
    for _ in range(maxit):
        if abs(b - a) < tol * max(1.0, abs(a) + abs(b)):
            break
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = f(d)
    return 0.5 * (a + b)


# ------------------------------------------------------------------------- reactants

def reactant_mixture(reactants, of):
    """Element moles (kmol per kg of mixture) and h0 (J/kg) from fuel/oxidizer definitions.

    Each reactant: {"role": "fuel"|"oxidizer", "fraction": mass fraction within role,
    "formula": {...}, "h_J_per_mol": enthalpy at its temperature}.
    """
    fu = [r for r in reactants if r["role"] == "fuel"]
    ox = [r for r in reactants if r["role"] == "oxidizer"]
    sf = sum(r["fraction"] for r in fu)
    so = sum(r["fraction"] for r in ox) if ox else 1.0
    mass = []
    for r in fu:
        mass.append((r, r["fraction"] / sf / (1.0 + of)))
    for r in ox:
        mass.append((r, r["fraction"] / so * of / (1.0 + of)))
    elements: dict[str, float] = {}
    h0 = 0.0
    for r, w in mass:                                   # w = kg of this reactant per kg
        fw = sum(n * ATOMIC_WEIGHT[e] for e, n in r["formula"].items())     # kg/kmol
        nmol = w / fw                                                        # kmol
        for e, n in r["formula"].items():
            elements[e] = elements.get(e, 0.0) + n * nmol
        h0 += nmol * r["h_J_per_mol"] * 1000.0          # J/mol -> J/kmol
    return elements, h0


# --------------------------------------------------------------------------- phases

class System:
    """Gas phase plus candidate pure condensed phases for one element set."""

    def __init__(self, elements, condensed_names):
        els = set(elements)
        gas_sp = [s for s in ct.Species.list_from_file("nasa_gas.yaml")
                  if set(s.composition) <= els and s.charge == 0]
        self.gas = ct.Solution(thermo="ideal-gas", species=gas_sp)
        self.gas_species = [s.name for s in gas_sp]
        self.cond = []                                   # (name, Solution, Tmin, Tmax)
        self.missing = []
        if condensed_names:
            lib = {s.name: s for s in ct.Species.list_from_file("nasa_condensed.yaml")}
            for nm in condensed_names:
                sp = lib.get(nm)
                if sp is None or not set(sp.composition) <= els:
                    self.missing.append(nm)
                    continue
                data = dict(sp.input_data)
                # CEA neglects condensed volume; a tiny molar volume reproduces that.
                data["equation-of-state"] = {"model": "constant-volume", "molar-volume": 1.0e-6}
                doc = {"phases": [{"name": "c_" + str(len(self.cond)),
                                   "thermo": "fixed-stoichiometry", "species": [nm]}],
                       "species": [data]}
                ph = ct.Solution(yaml=json.dumps(doc), name="c_" + str(len(self.cond)))
                self.cond.append((nm, ph, sp.thermo.min_temp, sp.thermo.max_temp))
        self._mixes = {}

    def atoms_X(self, elements):
        X = {}
        for e, n in elements.items():
            if e not in self.gas_species:
                raise RuntimeError(f"atomic gas species {e} missing from nasa_gas.yaml")
            X[e] = n
        return X


class State:
    """Equilibrium (or frozen) state per kg of mixture."""

    __slots__ = ("T", "p", "h", "s", "n_gas", "rho", "gas_X", "cond_moles")

    def __init__(self, T, p, h, s, n_gas, gas_X, cond_moles):
        self.T, self.p, self.h, self.s = T, p, h, s
        self.n_gas = n_gas
        self.rho = p / (n_gas * RU * T)                    # 1 kg / gas volume
        self.gas_X = gas_X
        self.cond_moles = cond_moles

    @property
    def M_kg_mol(self):
        return 1.0 / self.n_gas / 1000.0                    # kg/kmol -> kg/mol


def gas_state(gas) -> State:
    """State of an all-gas mixture (all mass is gas, so per-kg = Cantera mass basis)."""
    return State(gas.T, gas.P, gas.enthalpy_mass, gas.entropy_mass,
                 1.0 / gas.mean_molecular_weight, gas.X.copy(), {})


def condensed_forms(sysm: System, elements, st: State) -> dict:
    """Condensed moles that a multiphase TP equilibrium at st's (T, p) would contain."""
    if not sysm.cond:
        return {}
    return eq_TP(sysm, elements, st.T, st.p).cond_moles


def eq_TP(sysm: System, elements, T, p) -> State:
    """Multiphase TP equilibrium using only condensed phases valid at T."""
    active = tuple(i for i, (_, _, lo, hi) in enumerate(sysm.cond) if lo - 1e-6 <= T <= hi + 1e-6)
    gas = sysm.gas
    if not active:
        gas.TPX = T, p, sysm.atoms_X(elements)
        gas.equilibrate("TP")
        return gas_state(gas)
    mix = sysm._mixes.get(active)
    if mix is None:
        mix = ct.Mixture([(gas, 1.0)] + [(sysm.cond[i][1], 0.0) for i in active])
        sysm._mixes[active] = mix
    mix.T, mix.P = T, p
    moles = [0.0] * mix.n_species
    for e, n in elements.items():
        moles[mix.species_index(0, e)] = n
    mix.species_moles = moles
    try:
        mix.equilibrate("TP", solver="vcs", max_steps=2000, max_iter=400)
    except ct.CanteraError:
        mix.species_moles = moles
        mix.equilibrate("TP", solver="gibbs", max_steps=2000, max_iter=400)
    pm = mix.phase_moles()
    H = pm[0] * gas.enthalpy_mole
    S = pm[0] * gas.entropy_mole
    cond = {}
    for k, i in enumerate(active, start=1):
        ph = sysm.cond[i][1]
        H += pm[k] * ph.enthalpy_mole
        S += pm[k] * ph.entropy_mole
        if pm[k] > 0:
            cond[sysm.cond[i][0]] = pm[k]
    return State(T, p, H, S, pm[0], gas.X.copy(), cond)


def frozen_TP(sysm: System, ref: State, T, p) -> State:
    """State at (T, p) with the composition of `ref` held fixed (gas and condensed)."""
    gas = sysm.gas
    gas.TPX = T, p, ref.gas_X
    H = ref.n_gas * gas.enthalpy_mole
    S = ref.n_gas * gas.entropy_mole
    for nm, n in ref.cond_moles.items():
        ph = next(c[1] for c in sysm.cond if c[0] == nm)
        ph.TP = T, p
        H += n * ph.enthalpy_mole
        S += n * ph.entropy_mole
    return State(T, p, H, S, ref.n_gas, ref.gas_X, dict(ref.cond_moles))


def solve_T(fun, target, T_lo=250.0, T_hi=7000.0):
    return bisect(lambda T: fun(T) - target, T_lo, T_hi, tol=1e-12)


# --------------------------------------------------------------------------- rocket

def rocket_point(sysm, elements, h0, pc, eps, model, multiphase):
    """One rocket point. multiphase=False uses Cantera's own HP/SP gas equilibrium."""
    t0 = time.perf_counter()
    gas = sysm.gas
    if multiphase:
        T_c = solve_T(lambda T: eq_TP(sysm, elements, T, pc).h, h0, 500.0, 6000.0)
        ch = eq_TP(sysm, elements, T_c, pc)
    else:
        # Equilibrate first: free atoms carry ~+35 MJ/kg of formation enthalpy, so asking for
        # h0 at the starting (atomic) composition has no solution. TP equilibrium at 3000 K
        # gives a realistic composition from which h0 is reachable, then HP equilibrium.
        gas.TPX = 3000.0, pc, sysm.atoms_X(elements)
        gas.equilibrate("TP")
        gas.HP = h0, pc
        gas.equilibrate("HP")
        ch = gas_state(gas)
        T_c = ch.T
    s0 = ch.s

    if model == "shifting" and multiphase:
        def at_p(p):
            T = solve_T(lambda T: eq_TP(sysm, elements, T, p).s, s0, 300.0, T_c * 1.001)
            return eq_TP(sysm, elements, T, p)
    elif model == "shifting":
        def at_p(p):
            gas.TPX = T_c, ch.p, ch.gas_X
            gas.SP = s0, p
            gas.equilibrate("SP")
            return gas_state(gas)
    elif model == "frozen_chamber" and (multiphase and ch.cond_moles):
        def at_p(p):
            T = solve_T(lambda T: frozen_TP(sysm, ch, T, p).s, s0, 300.0, T_c * 1.001)
            return frozen_TP(sysm, ch, T, p)
    elif model == "frozen_chamber":
        def at_p(p):
            gas.TPX = T_c, ch.p, ch.gas_X
            gas.SP = s0, p                         # composition held fixed
            return gas_state(gas)
    else:
        raise ValueError(model)

    def flux(st):
        dh = h0 - st.h
        return st.rho * math.sqrt(2.0 * dh) if dh > 0 else 0.0

    ln_pt = golden_max(lambda lp: flux(at_p(math.exp(lp))), math.log(0.35 * pc), math.log(0.85 * pc))
    th = at_p(math.exp(ln_pt))
    Gt = flux(th)
    # bracket the supersonic exit by halving pressure until A/At passes eps, so the search
    # never visits pressures (and temperatures) far beyond the exit
    f_eps = lambda lp: Gt / flux(at_p(math.exp(lp))) - eps          # noqa: E731
    hi = math.log(th.p * 0.999)
    lo = math.log(th.p * 0.5)
    for _ in range(60):
        if f_eps(lo) > 0:
            break
        hi, lo = lo, lo - math.log(2.0)
    else:
        raise RuntimeError("could not bracket the exit pressure")
    ln_pe = bisect(f_eps, lo, hi, tol=1e-13)
    ex = at_p(math.exp(ln_pe))
    Ge = flux(ex)
    ue = math.sqrt(2.0 * (h0 - ex.h))
    cstar = pc / Gt
    c_vac = ue + ex.p / Ge

    # chamber isentropic exponent: d ln p / d ln rho along the chamber isentrope
    d = 0.002
    sp, sm = at_p(pc * (1 + d)), at_p(pc * (1 - d))
    gamma_s = math.log(sp.p / sm.p) / math.log(sp.rho / sm.rho)

    res = {
        "model": model, "multiphase": multiphase, "Tc_K": ch.T, "M_kg_mol": ch.M_kg_mol,
        "gamma_s": gamma_s, "cstar_m_s": cstar, "c_vac_m_s": c_vac, "Isp_vac_s": c_vac / G0,
        "c_e_m_s": ue, "pt_Pa": th.p, "Tt_K": th.T, "pe_Pa": ex.p, "Te_K": ex.T, "eps": eps,
        "condensed_chamber": ch.cond_moles, "condensed_exit": ex.cond_moles,
        "seconds": time.perf_counter() - t0,
    }
    return res, (ch, th, ex)


def run_case(case_dir: Path):
    case = json.loads((case_dir / "case.yaml").read_text(encoding="utf-8"))
    cref = case["cantera"]
    out = {"case": case["id"], "pair": case["pair"], "cantera_version": ct.__version__,
           "condensed_candidates": cref.get("condensed", []), "points": []}
    sysm = None
    for of in case["grid"]["of"]:
        elements, h0 = reactant_mixture(cref["reactants"], of)
        if sysm is None:
            sysm = System(elements, cref.get("condensed", []))
            out["condensed_missing_in_cantera_data"] = sysm.missing
            if sysm.missing:
                print(f"  WARNING {case['id']}: condensed species not found in Cantera's "
                      f"nasa_condensed.yaml: {sysm.missing}", flush=True)
            out["gas_species"] = len(sysm.gas_species)
        for pc in case["grid"]["pc_Pa"]:
            for model in case["grid"]["models"]:
                try:
                    mode = cref.get("multiphase", "auto")      # "always" | "auto" | "never"
                    mp = mode == "always"
                    r, states = rocket_point(sysm, elements, h0, pc, case["grid"]["eps"], model, mp)
                    if mode == "auto" and model == "shifting" and any(
                            condensed_forms(sysm, elements, s) for s in states):
                        r, states = rocket_point(sysm, elements, h0, pc, case["grid"]["eps"],
                                                 model, True)
                        r["note"] = "condensed phase found at chamber/throat/exit; multiphase rerun"
                    r.update({"of": of, "pc_Pa": pc, "ok": True})
                except Exception as exc:  # noqa: BLE001 - record and continue
                    r = {"of": of, "pc_Pa": pc, "model": model, "ok": False,
                         "error": f"{type(exc).__name__}: {exc}"}
                out["points"].append(r)
                tag = "ok" if r["ok"] else "FAIL " + r["error"]
                print(f"  {case['id']} {case['pair']} of={of} pc={pc/1e6:.3g}MPa {model}: {tag}",
                      flush=True)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="")
    ap.add_argument("--out", default=str(ROOT / "results" / "T1" / "cantera_ref.json"))
    a = ap.parse_args(argv)
    ids = [c for c in a.cases.split(",") if c] or sorted(
        p.name for p in CASES.glob("V-THERMO-1*") if (p / "case.yaml").is_file())
    t0 = time.perf_counter()
    res = {"tool": "tools/thermo_ref/cantera_ref.py", "cantera_version": ct.__version__,
           "python": sys.version.split()[0], "cases": []}
    for cid in ids:
        print(f"{cid}:", flush=True)
        res["cases"].append(run_case(CASES / cid))
    res["seconds"] = time.perf_counter() - t0
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    nbad = sum(1 for c in res["cases"] for p in c["points"] if not p["ok"])
    print(f"cantera_ref: {sum(len(c['points']) for c in res['cases'])} points, {nbad} failed, "
          f"{res['seconds']:.1f} s -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
