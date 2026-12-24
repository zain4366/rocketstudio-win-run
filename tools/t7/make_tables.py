"""Generate the embedded thermochemistry tables (data/propellants/tables/*.json; PRP-06 tier 2).

  python tools/t7/make_tables.py --from-t1     from T1's measured NASA CEA grid
                                               (results/T1/cea_grid.json; no CEA needed)
  python tools/t7/make_tables.py --cea         with NASA CEA (laptop venv): denser grids for every
                                               library pair CEA can solve; T1's nodes are kept in
                                               the axes so the validated values stay table nodes
  --check                                      exit 1 if a table would change (no file written)

Files are written with LF and no date, so the same CEA version gives the same bytes.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
OUT = ROOT / "data" / "propellants" / "tables"
SCHEMA = "rocketstudio.thermo-table/1"
QUANT = ("Tc_K", "M_kg_mol", "gamma", "cstar_m_s", "Cf_vac")
PC_LIQUID = [0.5e6, 1.0e6, 2.0e6, 3.5e6, 5.0e6, 7.0e6, 10.0e6, 15.0e6, 20.0e6]
PC_SMALL = [0.5e6, 1.0e6, 2.0e6, 3.0e6, 4.0e6, 5.0e6, 6.0e6, 6.894757293168e6, 8.0e6, 10.0e6]
N_OF = 13


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def pkey(props) -> str:
    from rocketstudio.core.credibility import propellant_key
    return propellant_key(props)


def dump(t: dict) -> str:
    return json.dumps(t, indent=1, ensure_ascii=False) + "\n"


def from_t1() -> list[dict]:
    grid = json.loads((ROOT / "results" / "T1" / "cea_grid.json").read_text(encoding="utf-8"))
    out = []
    for case in grid["cantera_cases"]:
        cdef = json.loads((ROOT / "validation" / "cases" / case["id"] / "case.yaml").read_text(encoding="utf-8"))
        pts = [p for p in case["points"] if p.get("model") == "shifting" and p.get("ok", True)]
        ofs = sorted({p["of"] for p in pts})
        pcs = sorted({p["pc_Pa"] for p in pts})
        by = {(p["of"], p["pc_Pa"]): p for p in pts}
        if len(by) != len(ofs) * len(pcs):
            raise SystemExit(f"{case['id']}: incomplete grid")
        tag = {p["source"] for p in pts}
        out.append({
            "schema": SCHEMA, "id": slug(case["pair"]), "pair": case["pair"],
            "propellant_key": pkey(cdef["cea"]["propellants"]), "model": "shifting",
            "source": f"{', '.join(sorted(tag))}, shifting equilibrium, infinite-area combustor: the values measured in T1 "
                      f"(results/T1/cea_grid.json, validation case {case['id']}, compared there with Cantera)",
            "generated_by": "tools/t7/make_tables.py --from-t1", "case_id": case["id"],
            "eps_ref": float(cdef["grid"]["eps"]), "axes": {"of": ofs, "pc_Pa": pcs},
            "values": {q: [[by[(o, p)][q] for p in pcs] for o in ofs] for q in QUANT},
        })
    return out


def _axis(lo: float, hi: float, n: int, keep: list[float]) -> list[float]:
    xs = {round(lo + (hi - lo) * i / (n - 1), 10) for i in range(n)}
    xs.update(float(k) for k in keep if lo <= k <= hi)
    return sorted(xs)


def with_cea() -> list[dict]:
    from rocketstudio import thermo
    from rocketstudio.propellants import library, sources
    t1 = {t["propellant_key"]: t for t in from_t1()}
    lib = library.bundled()["library"]
    jobs = []
    for r in lib["hybrid_pairs"] + lib["solids"]:
        if r.get("cea"):
            jobs.append((r["id"], {"fuel": r["fuel"], "oxidizer": r["oxidizer"]}, r["of_range"], PC_SMALL, r["eps_default"]))
    comp = {l["id"]: l["components"] for l in lib["liquids"]}
    ld = lib["liquid_defaults"]
    for name, d in ld["pairs"].items():
        ox, fu = name.split("|")
        of0 = d["of_default"]
        rng = d.get("of_range") or [round(of0 * 0.6, 3), round(of0 * 1.5, 3)]
        jobs.append((f"{ox}/{fu}", {"fuel": comp[fu], "oxidizer": comp[ox]}, rng, PC_LIQUID, ld["eps_default"]))
    out = []
    for pid, props, rng, pcs0, eps in jobs:
        key = pkey(props)
        base = t1.get(key)
        eps_ref = float(base["eps_ref"]) if base else float(eps)
        ofs = _axis(rng[0], rng[1], N_OF, base["axes"]["of"] if base else [])
        pcs = sorted(set(pcs0) | set(base["axes"]["pc_Pa"] if base else []))
        vals = {q: [] for q in QUANT}
        ok = True
        for of in ofs:
            row = {q: [] for q in QUANT}
            for pc in pcs:
                thermo.clear_cache()            # as the T1 grid: every point from an empty solver cache
                try:
                    r = sources.cea_point(props, of, pc, eps=eps_ref, model="shifting", ambient_p=0.0)
                except Exception as exc:  # noqa: BLE001
                    print(f"  {pid}: O/F {of} pc {pc:g}: {getattr(exc, 'code', type(exc).__name__)}: {exc}")
                    ok = False
                    break
                s = r.summary()
                for q in QUANT:
                    row[q].append(s[q])
            if not ok:
                break
            for q in QUANT:
                vals[q].append(row[q])
        if not ok:
            print(f"{pid}: no table (a point failed)")
            continue
        t = {"schema": SCHEMA, "id": slug(pid), "pair": pid, "propellant_key": key, "model": "shifting",
             "source": f"{thermo.source_tag()}, shifting equilibrium, infinite-area combustor, {len(ofs)} x {len(pcs)} grid "
                       "computed by tools/t7/make_tables.py --cea" + (f"; includes the T1 nodes of {base['case_id']}" if base else ""),
             "generated_by": "tools/t7/make_tables.py --cea", "eps_ref": eps_ref,
             "axes": {"of": ofs, "pc_Pa": pcs}, "values": vals}
        if base:
            t["case_id"] = base["case_id"]
        out.append(t)
        print(f"{pid}: {len(ofs)} x {len(pcs)} at eps {eps_ref:g}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-t1", action="store_true")
    ap.add_argument("--cea", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.from_t1 == a.cea:
        ap.error("give --from-t1 or --cea")
    tabs = from_t1() if a.from_t1 else with_cea()
    OUT.mkdir(parents=True, exist_ok=True)
    changed = 0
    # One table per (propellant, model): the loader refuses two (T8 fix). File names come from the
    # pair label, which differs between T1 ("LOX/CH4") and the library ("LOX/methane"), so match by key.
    # A --cea table supersedes a --from-t1 one; --from-t1 never overwrites or duplicates a --cea table.
    existing = {}
    for f in sorted(OUT.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            existing.setdefault((d["propellant_key"], d["model"]), []).append((f, d.get("generated_by", "")))
        except (ValueError, KeyError):
            continue
    keep = []
    for t in tabs:
        others = [(f, g) for f, g in existing.get((t["propellant_key"], t["model"]), []) if f.name != f"{t['id']}.json"]
        if a.from_t1 and any("--cea" in g for _, g in others):
            print(f"{t['id']}: kept the NASA CEA table {', '.join(f.name for f, _ in others)}")
            continue
        for f, _ in others:
            changed += 1
            print(f"{t['id']}: {'would remove' if a.check else 'removed'} {f.name} (same propellant and model)")
            if not a.check:
                f.unlink()
        keep.append(t)
    tabs = keep
    for t in tabs:
        p = OUT / f"{t['id']}.json"
        text = dump(t)
        old = p.read_text(encoding="utf-8").replace("\r\n", "\n") if p.is_file() else None
        if old != text:
            changed += 1
            if not a.check:
                p.write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(tabs)} tables, {changed} {'would change' if a.check else 'written'}")
    return 1 if (a.check and changed) else 0


if __name__ == "__main__":
    sys.exit(main())
