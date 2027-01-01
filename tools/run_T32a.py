"""run_T32a: the measurements of T32a (ADR-037). Each part is a file in tools/t32a with `FILES` (what it measures) and `measure() -> dict`.

Usage (engine venv, repo root):  python tools/run_T32a.py [part ...]      every part without names; results in results/T32a/engine.json
                                 python tools/run_T32a.py report          results/T32a/summary.md: the checks of verify_T32a and what moved in the examples (changes.json)
A part records a digest of its files, so verify_T32a H1 can tell a result of other code. Parts that need something from outside name it: O2 the
program file of OpenRocket 24.12 (ROCKET_OPENROCKET_JAR, development only, PLAN 3 F3), F3 a WebGPU for Node (ROCKET_DAWN), as run_T28.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T32a"
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "engine"), str(ROOT / "engine" / "tests" / "unit")]
PARTS = ("drag", "own_engines", "rocketpy", "burn_rates", "bench", "plugins", "tank", "turbulence", "igniter", "ork", "signing", "mac", "unchanged", "api")


def digest(files) -> str:
    """SHA-256 over the text files of a part (line ends of Windows left out)."""
    h = hashlib.sha256()
    for pat in sorted(files):
        for p in sorted(ROOT.glob(pat)):
            if p.is_file() and "__pycache__" not in p.parts:
                h.update(p.relative_to(ROOT).as_posix().encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def module(name: str):
    return importlib.import_module(f"t32a.{name}")


def stale(eng: dict) -> list[str]:
    return [n for n in PARTS if (eng.get(n) or {}).get("code") != digest([*module(n).FILES, f"tools/t32a/{n}.py"])]


def _stored(names) -> str:
    """Whether the stored results of the examples that moved were made again (QA-01: on Windows only, with the reason in them)."""
    docs = {e: json.loads((ROOT / "examples" / "goldens" / f"{e}.json").read_text(encoding="utf-8")) for e in names}
    left = [e for e, d in docs.items() if "RocketPy 1.14.0" not in (d.get("replaced") or {}).get("reason", "")]
    if left:
        return f"The stored results of {', '.join(left)} (examples/goldens) are made on Windows only, so they wait for a run there."
    runs = sorted({str((d.get("ci") or {}).get("run_id")) for d in docs.values()})
    return f"The stored results of these {len(docs)} (examples/goldens) were made again on a Windows machine of GitHub (run {', '.join(runs)}), with the reason in each file; the other four are as they were."


def report() -> int:
    import verify_T32a as V
    eng, ui, ch = V.load("engine.json"), V.load("ui.json"), V.load("changes.json") or {}
    lines = ["# T32a results", "", f"Source: engine {', '.join(sorted({str(v['source']) for v in (eng or {}).values() if 'source' in v}))}, pages {(ui or {}).get('source')} · {(ui or {}).get('date', '')[:10]}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, ui):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T32a itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'PASS' if ok is True else 'FAIL'}: {str(msg).replace('|', '/')[:400]} |")
    rows = {e: x for e, x in (ch.get("examples") or {}).items() if x["summary"]}
    lines += ["", "## What moved in the ten examples", "",
              f"Solved with the code before this task under RocketPy 1.13.0, the same code under 1.14.0, and this task's code under 1.14.0. {len(rows)} examples with a six-degree-of-freedom flight moved, all through RocketPy 1.14.0 "
              "(the burning motor's mass terms, and the moment between the two rail buttons' leaving the rail). This task's own code moved "
              f"{sum(x['moved_by_this_task'] for x in (ch.get('examples') or {}).values())} of {sum(x['values'] for x in (ch.get('examples') or {}).values())} values.", "",
              "| Example | Apogee (m) | Landing distance (m) | of it the mass terms (m) | Highest speed (m/s) | Rail exit (m/s) |", "|---|---|---|---|---|---|"]
    for e, x in rows.items():
        def cell(k: str, d: int) -> str:
            a, _, b = x["summary"].get(f"flight.summary.{k}") or (None, None, None)
            return "as before" if a is None else f"{a:.{d}f} -> {b:.{d}f} ({(b / a - 1) * 100:+.2f} %)"
        a, mass, _ = x["summary"]["flight.summary.landing_distance_m"]
        lines.append(f"| {e} | {cell('apogee_agl_m', 1)} | {cell('landing_distance_m', 1)} | {mass - a:+.1f} | {cell('max_speed_m_s', 2)} | {cell('rail_exit_speed_m_s', 2)} |")
    lines += ["", "In five of them nearly the whole change is the mass terms: 1.13.0 took the moments of a burning motor about a point on the wrong side of the dry centre of gravity. In rocketpy-valetudo it is the tip-off at the end of the rail.",
              _stored(rows)]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines[6:]))
    return 0


def main(names: list[str]) -> int:
    if names == ["report"]:
        return report()
    OUT.mkdir(parents=True, exist_ok=True)
    path, bad = OUT / "engine.json", 0
    for n in names or PARTS:
        if n not in PARTS:
            print(f"no part {n}; parts: {', '.join(PARTS)}")
            return 2
        t0, m = time.perf_counter(), module(n)
        try:
            r = m.measure()
        except Exception as exc:  # noqa: BLE001 - a part that fails is recorded as such
            traceback.print_exc()
            r, bad = {"error": f"{type(exc).__name__}: {exc}"}, bad + 1
        r.update(source=os.environ.get("ROCKET_T32A_SOURCE", "cloud"), code=digest([*m.FILES, f"tools/t32a/{n}.py"]), seconds=round(time.perf_counter() - t0, 1))
        eng = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        eng[n] = r
        path.write_text(json.dumps(eng, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"{n}: {'FAILED ' + r['error'] if r.get('error') else 'measured'} in {r['seconds']} s", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
