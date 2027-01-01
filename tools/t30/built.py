"""The studies in the packaged program, and how large it is (verify_T30 S1): python tools/t30/built.py [<sidecar program or folder with it>]

A module that the packager left out (SciPy's COBYQA and SLSQP are loaded when a study starts, the gradients read the engine's own compiled modules) would show only in the installed app. This starts the program as the
shell does, runs a study of each kind and compares every number with the source on the same machine. -> results/T30/logs/built.json, which `run_T30.py sizes` reads; exit 1 on a difference above 1e-9."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "tools"), str(ROOT / "tools" / "t30")]
import routes  # noqa: E402
from t26.packaged import compare  # noqa: E402

TOL = 1e-9
LATER = {"pyserial", "platformdirs"}          # packages that later tasks added, each with a check of its own (T30a: verify_T30a S1; T32a: RocketPy 1.14.0 needs platformdirs, verify_T32a Q1); T30 itself added none
LOGS = ROOT / "results" / "T2" / "logs"          # what tools/run_T2.ps1 wrote about its build
BUILD = ROOT / "build" / "T2"


def studies(program: list[str] | None) -> dict:
    """What each kind of study gives in one app: the numbers only, without times."""
    a, out = routes.App("built", program), {}
    try:
        a.open("l1-generic-h")
        for name, more in (("by trying", {"max_flights": 12}), ("with gradients", {"method": "gradient", "max_flights": 4})):
            r = a.rocket(**more)
            out[name] = {"before": r["before"], "best": r["best"]["values"], "x": r["best"]["x"], "flights": r["flights"], "check": r["check"]["after"]}
        r = a.study("sensitivity")
        out["sensitivity"] = {"outputs": r["outputs"], "rows": {q["id"]: q["derivative"] for q in r["rows"]}}
        a.open(routes.with_engine("liquid"))
        r = a.engine(engine="liquid", goal="isp_s")
        out["engine"] = {"before": r["before"], "after": r["after"], "x": r["best"]["x"]}
    finally:
        a.close()
    return out


def main(argv: list[str]) -> int:
    where = Path(argv[0]) if argv else BUILD / "sidecar"
    program = where if where.is_file() else next((f for f in sorted(where.rglob("rocketstudio-sidecar*")) if f.is_file() and f.suffix in ("", ".exe")), None)          # its folder has the same name
    if program is None:
        print(f"no sidecar program in {where}")
        return 2
    theirs, ours, rows = studies([str(program)]), studies(None), {}
    for k in ours:
        n, worst, at = compare(ours[k], theirs[k])
        rows[k] = {"numbers": n, "difference": worst if math.isfinite(worst) else None, "at": at, "equal": n > 0 and worst <= TOL}
        print(k, rows[k], flush=True)
    index = json.loads((BUILD / "licenses" / "licences_index.json").read_text(encoding="utf-8"))
    now = {e["name"] for e in index["entries"] if e["kind"] == "python"} - LATER
    before = set(json.loads((ROOT / "tools" / "t30" / "packages_before.json").read_text(encoding="utf-8"))["python"])
    out = {"sidecar_bytes": json.loads((LOGS / "sizes_sidecar.json").read_text(encoding="utf-8-sig"))["bytes"], "installer_bytes": json.loads((LOGS / "installer.json").read_text(encoding="utf-8-sig"))["installer_bytes"],
           "optimiser_in_build": all(r["equal"] for r in rows.values()), "packages_as_before": now == before, "added": sorted(now - before), "gone": sorted(before - now), "studies": rows}
    f = ROOT / "results" / "T30" / "logs" / "built.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"built: sidecar {out['sidecar_bytes'] / 1e6:.0f} MB, installer {out['installer_bytes'] / 1e6:.0f} MB; studies {'as the source' if out['optimiser_in_build'] else 'NOT as the source'}; packages {'as before' if out['packages_as_before'] else 'changed'}")
    return 0 if out["optimiser_in_build"] and out["packages_as_before"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
