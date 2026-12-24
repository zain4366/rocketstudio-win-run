"""QA-01 runners for the T1 thermochemistry cases (V-THERMO-*), used by `rocketstudio golden run`.

Rocket cases go through the thermo module of the project pipeline (the same path as
`rocketstudio solve thermo`); the two RP-1311 equilibrium cases call rocketstudio.thermo.equilibrium,
which the thermo module does not expose yet. Reference checks reproduce tools/run_T1.py's
comparisons with each case's own frozen tolerance (PLAN 8.3):

  rp1311_rocket / rp1311_equilibrium  wrapper vs NASA RP-1311 printed outputs (reference.json)
  cantera_rocket                      CEA vs the independent Cantera calculation
                                      (results/T1/cantera_ref.json, made in T1's dev venv);
                                      KNSB frozen must be refused with its code (FR-T1-02)
  published_rocket                    CEA vs NASA SP-125 Tables 1-9/1-10 (FR-T1-01 B, FR-T1-03 B)
  custom_vs_database                  custom KNO3 vs CEA's KNO3(a) (RQ3)
Each case starts with an empty CEA solver cache, so results never depend on which cases ran before.
Ambient pressure as in tools/run_T1.py: 0 (vacuum) except for the published tables (ambient = exit).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from ..core import pipeline, schema
from ..core.golden import Case, rel_diff
from .module import station_dict

CANTERA_REF = Path("results") / "T1" / "cantera_ref.json"
CANTERA_Q = (("Tc_K", "Tc_K"), ("M_kg_mol", "M_kg_mol"), ("gamma_s", "gamma"), ("cstar_m_s", "cstar_m_s"),
             ("Isp_vac_s", "Isp_vac_s"))
PUBLISHED_Q = ("Tc_K", "M_kg_mol", "cstar_m_s", "Cf_amb", "Isp_amb_s")


def _components(role: list) -> list[dict]:
    return [{"name": c[0], "fraction": float(c[1]) if len(c) > 1 else 1.0,
             "T_K": None if len(c) < 3 or c[2] is None else float(c[2])} for c in role]


def solve_point(props: dict, of: float, pc: float, *, eps: float | None = None, pe: float | None = None,
                model: str = "shifting", ambient_p: float = 0.0, options: dict | None = None) -> dict:
    """One rocket point through the project pipeline; {"values": ...} or {"error_code", "message"}."""
    p = schema.new_project("golden", created_utc="1970-01-01T00:00:00.000Z")
    p.modules["thermo"] = schema.ModuleData(inputs={
        "propellants": {"fuel": _components(props.get("fuel", [])),
                        "oxidizer": _components(props.get("oxidizer", []))},
        "of": float(of), "pc_Pa": float(pc), "eps": eps, "pe_Pa": pe, "model": model,
        "ambient_p_Pa": float(ambient_p), "options": options or {}})
    out = pipeline.solve(p, "thermo", store=None, use_cache=False)[-1]
    r = p.results["thermo"]
    if out.status != "solved":
        return {"error_code": r.error.code, "message": r.error.message}
    return {"values": r.values}


def _item(items: list, where: str, ours: Any, ref: Any, tol: float) -> None:
    if ref is None:
        return
    r = math.inf if ours is None else rel_diff(float(ours), float(ref))
    if where.endswith(":mach") and ref == 0 and ours is not None:
        r = abs(float(ours) - float(ref))
    items.append({"where": where, "ours": ours, "ref": ref, "rel": r, "tol": tol})


def _summarise(items: list, errors: list[str], extra_ok: bool = True) -> dict:
    fails = [i for i in items if not (i["rel"] <= i["tol"])]
    worst = max(items, key=lambda i: i["rel"] / i["tol"], default=None)
    ok = bool(items) and not fails and not errors and extra_ok
    summ = f"{len(items)} values, {len(fails)} over tolerance"
    if worst is not None:
        summ += f"; worst {worst['where']} rel {worst['rel']:.3g} vs {worst['tol']:g}"
    if errors:
        summ += f"; {len(errors)} errors"
    return {"status": "pass" if ok else "fail", "summary": summ, "compared": len(items),
            "worst_ratio": (worst["rel"] / worst["tol"]) if worst else None,
            "fails": fails[:20], "errors": errors[:20],
            "worst": sorted(items, key=lambda i: -i["rel"] / i["tol"])[:5]}


def _engines() -> dict[str, str]:
    from .. import thermo
    return {"NASA CEA": thermo.cea_version()}


def _fresh() -> None:
    from .. import thermo
    thermo.clear_cache()


# --------------------------------------------------------------------- RP-1311 (wrapper)

def _station_items(items: list, st: dict, ref: dict, col: int, tag: str, tol: dict, excl_cp: bool) -> None:
    rows = ref["rows"]
    cp = st["cp_fr_J_kgK"] if st["frozen"] else st["cp_eq_J_kgK"]
    pairs = [("p_Pa", st["p_Pa"]), ("T_K", st["T_K"]), ("rho_kg_m3", st["rho_kg_m3"]), ("h_J_kg", st["h_J_kg"]),
             ("s_J_kgK", st["s_J_kgK"]), ("M_kg_mol", st["M_kg_mol"]), ("MW_kg_mol", st["MW_kg_mol"]),
             ("a_m_s", st["a_m_s"]), ("mach", st["mach"])]
    if not excl_cp:
        pairs += [("gamma_s", st["gamma_s"]), ("cp_J_kgK", cp)]
    for key, val in pairs:
        if key in rows and col < len(rows[key]):
            _item(items, f"{tag}:{key}", val, rows[key][col], tol["thermo"])
    for key, val in (("mu_Pa_s", st["mu_Pa_s"]), ("k_W_mK_eq", st["k_eq_W_mK"]), ("k_W_mK_fr", st["k_fr_W_mK"]),
                     ("Pr_eq", st["Pr_eq"]), ("Pr_fr", st["Pr_fr"])):
        if key in rows and col < len(rows[key]):
            _item(items, f"{tag}:{key}", val, rows[key][col], tol["transport"])
    if ref.get("frac_mode") == "mole":
        xs = st["mole_fractions"]
        for sp, vals in (ref.get("fractions") or {}).items():
            if col < len(vals) and vals[col] >= tol["mole_fraction_floor"]:
                _item(items, f"{tag}:X[{sp}]", xs.get(sp, xs.get("*" + sp, 0.0)), vals[col], tol["mole_fraction"])


def run_rp1311_rocket(case: Case, env: dict) -> dict:
    _fresh()
    c = case.data
    ref = json.loads((case.path / "reference.json").read_text(encoding="utf-8"))["tables"][c["reference_table"]]
    rows, tol, inp = ref["rows"], c["tolerance"], c["inputs"]
    pc = rows["p_Pa"][0]
    of = ref["of"] if inp.get("of_from_reference") else inp["of"]
    excl = set()
    if c.get("exclude", {}).get("rule") == "cp_zero":
        excl = {i for i, v in enumerate(rows.get("cp_J_kgK", [])) if v == 0}
    opts = {"only": inp.get("only"), "insert": inp.get("insert"), "ions": inp.get("ions", False),
            "transport": inp.get("transport", True)}
    items: list = []
    errors: list = []
    points = []
    first = True
    for col in c["columns"]:
        if "skip" in col:
            continue
        k = col["col"]
        kw = {"eps": col["eps"]} if "eps" in col else {"pe": pc / col["pe_ratio"]}
        pt = solve_point(inp["propellants"], of, pc, model=c["model"], ambient_p=0.0, options=opts, **kw)
        points.append({"key": f"col={k}", **pt})
        if "error_code" in pt:
            errors.append(f"col {k}: {pt['error_code']}: {pt['message']}")
            continue
        v = pt["values"]
        if first:
            _station_items(items, v["stations"]["chamber"], ref, 0, "chamber", tol, 0 in excl)
            _station_items(items, v["stations"]["throat"], ref, 1, "throat", tol, 1 in excl)
            first = False
        _station_items(items, v["stations"]["exit"], ref, k, f"col{k}", tol, k in excl)
        for key, val in (("eps", v["eps"]), ("cstar_m_s", v["cstar_m_s"]), ("Cf", v["c_e_m_s"] / v["cstar_m_s"]),
                         ("c_vac_m_s", v["c_vac_m_s"]), ("c_e_m_s", v["c_e_m_s"])):
            rv = rows.get(key, [None] * (k + 1))
            if k < len(rv):
                _item(items, f"col{k}:{key}", val, rv[k], tol["thermo"])
        if not str(v.get("source", "")).startswith("NASA CEA "):
            errors.append(f"col {k}: bad source tag {v.get('source')!r}")
    return {"points": points, "reference": _summarise(items, errors), "engines": _engines()}


def run_rp1311_equilibrium(case: Case, env: dict) -> dict:
    from .. import thermo
    _fresh()
    c = case.data
    ref = json.loads((case.path / "reference.json").read_text(encoding="utf-8"))["tables"]["equilibrium"]
    rows, tol, inp = ref["rows"], c["tolerance"], c["inputs"]
    items: list = []
    errors: list = []
    points = []
    for k in range(len(rows["T_K"])):
        p = rows["p_Pa"][k]
        T = rows["T_K"][k] if inp.get("T_from_reference") else None
        try:
            r = thermo.equilibrium(c["problem"], inp["reactants"], p, T, basis=inp["basis"],
                                   omit=inp.get("omit"), transport=inp.get("transport", True))
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", type(exc).__name__)
            errors.append(f"col {k}: {code}: {exc}")
            points.append({"key": f"col={k}", "error_code": code, "message": str(exc)})
            continue
        st = station_dict(r.state)
        points.append({"key": f"col={k}", "values": {"state": st, "source": r.source}})
        _station_items(items, st, ref, k, f"col{k}", tol, False)
    return {"points": points, "reference": _summarise(items, errors), "engines": _engines()}


# --------------------------------------------------------------------- Cantera (independent)

def run_cantera_rocket(case: Case, env: dict) -> dict:
    _fresh()
    c = case.data
    g = c["grid"]
    tol = c["tolerance"]
    refp = Path(env["repo"]) / CANTERA_REF
    cref = {x["case"]: x for x in json.loads(refp.read_text(encoding="utf-8"))["cases"]}.get(case.id)
    items: list = []
    errors: list = []
    points = []
    refused_ok = True
    for of in g["of"]:
        for pc in g["pc_Pa"]:
            for model in g["models"]:
                pt = solve_point(c["cea"]["propellants"], of, pc, eps=g["eps"], model=model, ambient_p=0.0)
                points.append({"key": f"of={of!r}|pc_Pa={pc!r}|model={model}", **pt})
                rule = (c.get("scope") or {}).get(model)
                if rule and rule.get("rule") == "refused":
                    if pt.get("error_code") != rule["expected_code"]:
                        refused_ok = False
                        errors.append(f"O/F {of} pc {pc:g} {model}: expected refusal {rule['expected_code']}, "
                                      f"got {pt.get('error_code') or 'a result'}")
                    continue
                if "error_code" in pt:
                    errors.append(f"O/F {of} pc {pc:g} {model}: {pt['error_code']}: {pt['message']}")
                    continue
                rp = next((x for x in (cref or {}).get("points", []) if x["model"] == model
                           and abs(x["of"] - of) < 1e-9 and abs(x["pc_Pa"] - pc) < 1e-3), None)
                if rp is None or not rp.get("ok"):
                    errors.append(f"O/F {of} pc {pc:g} {model}: no Cantera reference point")
                    continue
                for rk, ok_ in CANTERA_Q:
                    _item(items, f"of={of}|pc={pc:g}|{model}:{rk}", pt["values"][ok_], rp[rk], tol[rk])
    out = _summarise(items, errors, refused_ok)
    out["reference_file"] = CANTERA_REF.as_posix()
    return {"points": points, "reference": out, "engines": _engines()}


# --------------------------------------------------------------------- published tables

def run_published_rocket(case: Case, env: dict) -> dict:
    _fresh()
    c = case.data
    cea = c["cea"]
    items: list = []
    errors: list = []
    points = []
    verified = bool(c["citation"].get("verified")) and bool(c["citation"].get("page"))
    if not verified:
        errors.append("citation not verified (PLAN 8.3 needs a verified page)")
    for row in c["rows"]:
        pt = solve_point(cea["propellants"], row["of"], cea["pc_Pa"], pe=cea["pe_Pa"], model=cea["model"],
                         ambient_p=cea["pe_Pa"])
        points.append({"key": f"of={row['of']!r}", **pt})
        if "error_code" in pt:
            errors.append(f"O/F {row['of']}: {pt['error_code']}: {pt['message']}")
            continue
        for q in PUBLISHED_Q:
            _item(items, f"of={row['of']}:{q}", pt["values"].get(q), row.get(q), c["tolerance"])
    return {"points": points, "reference": _summarise(items, errors), "engines": _engines()}


# --------------------------------------------------------------------- custom reactant (RQ3)

def run_custom_vs_database(case: Case, env: dict) -> dict:
    _fresh()
    c = case.data
    items: list = []
    errors: list = []
    points = []
    for model in c["models"]:
        res = {}
        for which in ("custom", "database"):
            pt = solve_point(c[which], c["of"], c["pc_Pa"], eps=c["eps"], model=model, ambient_p=0.0)
            points.append({"key": f"model={model}|def={which}", **pt})
            res[which] = pt
        a, b = res["custom"], res["database"]
        if "error_code" in a or "error_code" in b:
            if a.get("error_code") and a.get("error_code") == b.get("error_code"):
                items.append({"where": f"{model}:same refusal {a['error_code']}", "ours": 0.0, "ref": 0.0,
                              "rel": 0.0, "tol": c["tolerance"]})
            else:
                errors.append(f"{model}: custom {a.get('error_code', 'ok')} vs database {b.get('error_code', 'ok')}")
            continue
        for q in c["quantities"]:
            _item(items, f"{model}:{q}", a["values"][q], b["values"][q], c["tolerance"])
    return {"points": points, "reference": _summarise(items, errors), "engines": _engines()}


def register_golden(register) -> None:
    register("rp1311_rocket", run_rp1311_rocket)
    register("rp1311_equilibrium", run_rp1311_equilibrium)
    register("cantera_rocket", run_cantera_rocket)
    register("published_rocket", run_published_rocket)
    register("custom_vs_database", run_custom_vs_database)
