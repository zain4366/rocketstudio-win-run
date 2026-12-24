"""Seed the QA-01 golden files of the T1 thermochemistry cases from T1's laptop measurements.

Standard library only. Reads results/T1/cea_grid.json (tools/run_T1.py grid stage, NASA CEA 3.3.4
on the laptop; current per verify_T1 V10) and writes engine/tests/golden/V-THERMO-1x/20/21/30.json
in the format of rocketstudio.core.golden, with the point keys its runners produce. The golden
harness then has to reproduce T1's numbers within 1e-9 relative (verify_T5 G2), which is a real
comparison: these values were not produced by the T5 code.

The RP-1311 wrapper cases (V-THERMO-01..06) have no stored per-value outputs in results/T1, so
their golden files are seeded by the first `rocketstudio golden run --seed-missing` on the laptop
(verify_T5 G2 reports which cases were seeded in a run).

Usage:  python tools/seed_golden_T1.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRID = ROOT / "results" / "T1" / "cea_grid.json"
OUT = ROOT / "engine" / "tests" / "golden"
CASES = ROOT / "validation" / "cases"
GOLDEN_RTOL = 1e-9
DROP = {"solve_ms", "warnings", "ok", "condensed_chamber", "of", "pc_Pa", "model", "error", "code"}
SOURCE = ("T1 laptop measurements: results/T1/cea_grid.json (tools/run_T1.py grid, NASA CEA 3.3.4); "
          "seeded into golden files by tools/seed_golden_T1.py in T5")


def values(p: dict) -> dict:
    return {k: v for k, v in p.items() if k not in DROP}


def point(key: str, p: dict) -> dict:
    if p.get("ok", True) is False:
        return {"key": key, "error_code": p["code"]}
    return {"key": key, "values": values(p)}


def write(cid: str, points: list[dict]) -> None:
    doc = {"case": cid, "seeded_from": SOURCE, "tolerance_rel": GOLDEN_RTOL, "engines": {"NASA CEA": "3.3.4"},
           "points": points}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{cid}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False, allow_nan=False) + "\n",
                                     encoding="utf-8", newline="\n")
    print(f"{cid}: {len(points)} points")


def main() -> int:
    g = json.loads(GRID.read_text(encoding="utf-8"))
    for c in g["cantera_cases"]:
        write(c["id"], [point(f"of={p['of']!r}|pc_Pa={p['pc_Pa']!r}|model={p['model']}", p) for p in c["points"]])
    for pub in g["published"]:
        case = json.loads((CASES / pub["id"] / "case.yaml").read_text(encoding="utf-8"))
        write(pub["id"], [point(f"of={row['of']!r}", p) for row, p in zip(case["rows"], pub["points"])])
    pts = []
    for e in g["custom_vs_db"]:
        m = e["model"]
        if "same_error" in e:
            pts.append({"key": f"model={m}|def=custom", "error_code": e["custom_error"]})
            pts.append({"key": f"model={m}|def=database", "error_code": e["database_error"]})
        else:
            pts.append({"key": f"model={m}|def=custom", "values": values(e["custom"])})
            pts.append({"key": f"model={m}|def=database", "values": values(e["database"])})
    write("V-THERMO-30", pts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
