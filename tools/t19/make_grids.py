"""Generate the hybrid thermochemistry grids (HYB-04; ADR-019 decisions 6 and 14) with our own NASA CEA engine (T1), on the laptop.

For every pair in rocketstudio.hybrid.grid.PAIRS: NASA CEA (rocketstudio.propellants.sources.cea_point, the library pair's
reactants, shifting equilibrium), reference area ratio EPS_REF. First the block limits at every Pc of DEFAULT_PC: the O/F where solid
carbon disappears from the chamber, the throat and the exit, by bisection. Then every node of every block: Tc, M, gamma, c*, Cf_vac.
Writes data/hybrid/grids/<id>.json with the CEA version and the generator's code hash (rocketstudio.hybrid.grid.generator_hash).
A pair with any failed node or limit is not written (no partial grid) and the run exits 1.
Usage: python tools/t19/make_grids.py [--source laptop] [--pairs "N2O/HTPB,..."] [--out data/hybrid/grids]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

SOOT = "C(gr)"
SCAN = 1.05             # step (ratio) of the search for the first O/F without solid carbon


def soot_limit(point, station: str, lo: float, hi: float) -> float:
    """The O/F above which `station` holds no solid carbon (lo holds some); relative error 1e-9."""
    def soot(of: float) -> bool:
        return getattr(point(of), station).mole_fractions.get(SOOT, 0.0) > 0.0
    if not soot(lo):
        raise ValueError(f"no solid carbon in the {station} at the lowest O/F {lo:g}")
    b = lo
    while soot(b):
        lo, b = b, b * SCAN
        if b > hi:
            raise ValueError(f"solid carbon in the {station} up to O/F {lo:g}")
    while b / lo - 1.0 > 1e-9:
        m = 0.5 * (lo + b)
        lo, b = (m, b) if soot(m) else (lo, m)
    return 0.5 * (lo + b)


def pair_grid(pair: str) -> dict:
    """Limits and node values of one pair: {"edges", "blocks", "failed", "seconds"}."""
    from rocketstudio.hybrid import golden, grid
    from rocketstudio.propellants import sources
    t0 = time.perf_counter()
    reactants = sources._plain(golden.pair_props(pair))
    failed: list[str] = []
    edges = [[grid.OF_MIN[pair]] * len(grid.DEFAULT_PC), [], [], [], [grid.OF_MAX] * len(grid.DEFAULT_PC)]
    for pc in grid.DEFAULT_PC:
        lo = grid.OF_MIN[pair]
        for k, station in enumerate(("chamber", "throat", "exit"), 1):
            try:
                lo = soot_limit(lambda of: sources.cea_point(reactants, of, pc, eps=grid.EPS_REF), station, lo, grid.OF_MAX)
            except Exception as exc:  # noqa: BLE001 - recorded, the pair is not written
                failed.append(f"{grid.EDGES[k]}, Pc {pc:.4g}: {type(exc).__name__}: {exc}"[:200])
                lo = float("nan")
            edges[k].append(lo)
        if failed:
            break
    blocks = []
    if not failed:
        for k in range(len(grid.BLOCK_NODES)):
            ts = grid.block_t(k)
            vals = {q: [[float("nan")] * len(grid.DEFAULT_PC) for _ in ts] for q in grid.QUANTITIES}
            for i, t in enumerate(ts):
                for j, pc in enumerate(grid.DEFAULT_PC):
                    of = grid.node_of(edges[k][j], edges[k + 1][j], t)
                    try:
                        v = golden.cea_values(pair, of, pc, grid.EPS_REF)
                    except Exception as exc:  # noqa: BLE001
                        failed.append(f"O/F {of:.6g}, Pc {pc:.4g}: {type(exc).__name__}: {exc}"[:200])
                        continue
                    for q in grid.QUANTITIES:
                        vals[q][i][j] = v[q]
            blocks.append({"t": ts, "values": vals})
    return {"pair": pair, "edges": edges, "blocks": blocks, "failed": failed, "seconds": time.perf_counter() - t0}


def main(argv: list[str] | None = None) -> int:
    from rocketstudio.core.appinfo import utc_now
    from rocketstudio.core.credibility import propellant_key
    from rocketstudio.hybrid import golden, grid
    from rocketstudio.thermo.api import cea_version

    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=os.environ.get("ROCKET_T19_SOURCE", "dev"))
    ap.add_argument("--pairs", default=",".join(grid.PAIRS))
    ap.add_argument("--out", default=str(ROOT / "data" / "hybrid" / "grids"))
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    h = grid.generator_hash()
    ver = cea_version()
    pairs = [p.strip() for p in a.pairs.split(",") if p.strip()]
    n_of = sum(grid.BLOCK_NODES)
    report, ok_all = [], True
    with ProcessPoolExecutor(max_workers=min(len(pairs), 4)) as pool:
        for r in pool.map(pair_grid, pairs):
            pair, failed = r["pair"], r["failed"]
            rec = {"pair": pair, "nodes": n_of * len(grid.DEFAULT_PC), "seconds": r["seconds"], "failed": failed[:20],
                   "n_failed": len(failed), "written": not failed,
                   "limits": {name: [min(e), max(e)] for name, e in zip(grid.EDGES, r["edges"]) if e}}
            if failed:
                ok_all = False
            else:
                doc = {"schema": grid.SCHEMA, "pair": pair, "propellant_key": propellant_key(golden.pair_props(pair)),
                       "model": "shifting", "eps_ref": grid.EPS_REF, "axes": {"pc_Pa": grid.DEFAULT_PC},
                       "of_edges": r["edges"], "edge_meaning": list(grid.EDGES), "blocks": r["blocks"],
                       "source": (f"NASA CEA {ver} (our T1 engine, rocketstudio.propellants.sources.cea_point), shifting equilibrium, "
                                  f"infinite-area combustor, the library pair {pair} as the Propellants page uses it; "
                                  f"{n_of} x {len(grid.DEFAULT_PC)} nodes in {len(grid.BLOCK_NODES)} blocks split at the solid-carbon limits"),
                       "generated_by": "tools/t19/make_grids.py", "generator_code_hash": h, "cea_version": ver,
                       "generated_source": a.source, "date": utc_now()}
                (out / f"{grid.PAIRS[pair]}.json").write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
            report.append(rec)
            print(f"{pair}: {rec['nodes']} nodes in {rec['seconds']:.1f} s, {len(failed)} failed"
                  + "".join(f"; {k}: O/F {v[0]:.4f}-{v[1]:.4f}" for k, v in list(rec["limits"].items())[1:4]), flush=True)
    log = ROOT / "results" / "T19" / "logs"
    log.mkdir(parents=True, exist_ok=True)
    (log / "make_grids.json").write_text(json.dumps({"source": a.source, "code_hash": h, "cea_version": ver, "pairs": report},
                                                    indent=1) + "\n", encoding="utf-8")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
