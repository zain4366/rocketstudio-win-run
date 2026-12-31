"""QA-01: golden-file regression harness over validation/cases/*/case.yaml.

For every case whose `kind` has a registered runner, the harness
  1. runs the case through the same code the CLI and the sidecar use (module pipeline where the
     case maps onto a module, else the engine function the module wraps);
  2. checks the result against the case's independent reference with the case's own frozen
     tolerance (PLAN 8, as written in case.yaml) -> "reference" status;
  3. compares every stored golden value (engine/tests/golden/<case>.json) with the new value at
     GOLDEN_RTOL relative -> "golden" status, so a later task can never silently change an earlier
     verified number (QA-01). Golden files are written only on request (--seed-missing), and the
     report says which ones were seeded in this run.
Cases with no runner yet are listed, not failed (the task that adds the runner owns them; flight
cases stay covered by verify_T3 until T15 registers the flight runner).

Runner contract: runner(case, ctx) -> {"points": [{"key", "values"} | {"key", "error_code"}],
                                       "reference": {"status", "summary", "worst_ratio", ...}}
"""

from __future__ import annotations

import importlib
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .appinfo import REPO, base_engines, utc_now

GOLDEN_RTOL = 1e-9          # PLAN 8.3 "frozen app vs development venv" identity tolerance
CASES_DIR = REPO / "validation" / "cases"
GOLDEN_DIR = REPO / "engine" / "tests" / "golden"
RUNNER_PROVIDERS: tuple[str, ...] = ("rocketstudio.propellants.golden", "rocketstudio.solid.golden", "rocketstudio.nozzle.golden",
                                     "rocketstudio.hybrid.golden", "rocketstudio.liquid.golden", "rocketstudio.cfd_host.golden", "rocketstudio.opt.golden")

_KINDS: dict[str, Callable] = {}
_loaded = False


@dataclass
class Case:
    id: str
    path: Path
    kind: str
    title: str
    data: dict = field(repr=False)


def load_case(path: Path) -> Case:
    d = json.loads((Path(path) / "case.yaml").read_text(encoding="utf-8"))   # JSON is valid YAML 1.2
    return Case(id=d["id"], path=Path(path), kind=d.get("kind", ""), title=d.get("title", ""), data=d)


def discover(cases_dir: Path = CASES_DIR) -> list[Case]:
    return sorted((load_case(p.parent) for p in Path(cases_dir).glob("*/case.yaml")), key=lambda c: c.id)


def register_kind(kind: str, runner: Callable) -> None:
    _KINDS[kind] = runner


def registry() -> dict[str, Callable]:
    global _loaded
    if not _loaded:
        for mod in RUNNER_PROVIDERS:
            importlib.import_module(mod).register_golden(register_kind)
        _loaded = True
    return dict(_KINDS)


# ------------------------------------------------------------------------- comparison

@dataclass
class CompareResult:
    ok: bool
    compared: int
    max_rel: float
    worst: str
    failures: list[str]


def rel_diff(a: float, b: float) -> float:
    if not (math.isfinite(a) and math.isfinite(b)):
        return math.inf
    if a == b:
        return 0.0
    return abs(a - b) / max(abs(b), 1e-300)


def compare_values(ours: Any, golden: Any, rtol: float = GOLDEN_RTOL, path: str = "") -> CompareResult:
    """Every number in `golden` must be reproduced in `ours` within rtol (relative); strings,
    booleans and nulls must be equal; keys missing from `ours` fail. Extra keys in `ours` are ignored."""
    res = CompareResult(True, 0, 0.0, "", [])

    def walk(o: Any, g: Any, p: str) -> None:
        if isinstance(g, dict):
            if not isinstance(o, dict):
                res.failures.append(f"{p or '<root>'}: expected an object")
                return
            for k, gv in g.items():
                q = f"{p}.{k}" if p else str(k)
                if k not in o:
                    res.failures.append(f"{q}: missing")
                    continue
                walk(o[k], gv, q)
        elif isinstance(g, list):
            if not isinstance(o, list) or len(o) != len(g):
                res.failures.append(f"{p}: expected a list of {len(g)}")
                return
            for i, (ov, gv) in enumerate(zip(o, g)):
                walk(ov, gv, f"{p}[{i}]")
        elif isinstance(g, (int, float)) and not isinstance(g, bool):
            if not isinstance(o, (int, float)) or isinstance(o, bool):
                res.failures.append(f"{p}: expected a number, got {o!r}")
                return
            r = rel_diff(float(o), float(g))
            res.compared += 1
            if r > res.max_rel or not res.worst:
                res.max_rel, res.worst = r, p
            if r > rtol:
                res.failures.append(f"{p}: {o!r} vs golden {g!r} (rel {r:.3g})")
        else:
            if o != g:
                res.failures.append(f"{p}: {o!r} vs golden {g!r}")

    walk(ours, golden, path)
    res.ok = not res.failures
    return res


def _compare_points(ours: list[dict], gold: dict, rtol: float) -> dict[str, Any]:
    by_key = {p["key"]: p for p in ours}
    failures: list[str] = []
    compared_pts, values, mx, worst = 0, 0, 0.0, ""
    for gp in gold["points"]:
        op = by_key.get(gp["key"])
        if op is None:
            failures.append(f"{gp['key']}: point not produced")
            continue
        compared_pts += 1
        if "error_code" in gp:
            if op.get("error_code") != gp["error_code"]:
                failures.append(f"{gp['key']}: expected refusal {gp['error_code']}, got "
                                f"{op.get('error_code') or 'a result'}")
            continue
        if "error_code" in op:
            failures.append(f"{gp['key']}: failed with {op['error_code']} (golden has values)")
            continue
        c = compare_values(op["values"], gp["values"], rtol)
        values += c.compared
        if c.max_rel >= mx:
            mx, worst = c.max_rel, f"{gp['key']}:{c.worst}"
        failures += [f"{gp['key']}: {f}" for f in c.failures]
    extra = sorted(set(by_key) - {p["key"] for p in gold["points"]})
    return {"status": "fail" if failures else "pass", "points": compared_pts, "values": values,
            "max_rel": mx, "worst": worst, "failures": failures[:20], "n_failures": len(failures),
            "new_points": extra, "seeded_from": gold.get("seeded_from")}


def golden_path(case_id: str, golden_dir: Path = GOLDEN_DIR) -> Path:
    return Path(golden_dir) / f"{case_id}.json"


def write_golden(case_id: str, points: list[dict], seeded_from: str, golden_dir: Path = GOLDEN_DIR,
                 engines: dict | None = None, rtol: float | None = None) -> Path:
    """`rtol`: a runner whose numbers end a search (T30) says how far another machine's may lie from them; the reference check does not use it."""
    p = golden_path(case_id, golden_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {"case": case_id, "seeded_from": seeded_from, "tolerance_rel": rtol or GOLDEN_RTOL,
           "engines": engines or {}, "points": points}
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8",
                 newline="\n")
    return p


def run(cases_dir: Path = CASES_DIR, golden_dir: Path = GOLDEN_DIR, only: list[str] | None = None,
        seed_missing: bool = False, ctx: Any = None, log: Callable[[str], None] | None = None) -> dict:
    """Run every case with a runner (or `only` these ids); return the report."""
    kinds = registry()
    say = log or (lambda s: None)
    report = {"tool": "rocketstudio golden run", "date": utc_now(), "engines": base_engines(),
              "golden_rtol": GOLDEN_RTOL, "cases": []}
    for case in discover(cases_dir):
        if only and case.id not in only:
            continue
        entry: dict[str, Any] = {"id": case.id, "kind": case.kind, "title": case.title,
                                 "runner": case.kind in kinds, "ran": False, "error": None}
        report["cases"].append(entry)
        if case.kind not in kinds:
            say(f"{case.id}: no runner for kind '{case.kind}' (not run)")
            continue
        t0 = time.perf_counter()
        try:
            out = kinds[case.kind](case, {"repo": REPO, "ctx": ctx})
        except Exception as exc:  # noqa: BLE001 - a crashing runner is a failing case
            entry.update(ran=False, error=f"{type(exc).__name__}: {exc}", seconds=time.perf_counter() - t0)
            say(f"{case.id}: ERROR {entry['error']}")
            continue
        entry.update(ran=True, seconds=time.perf_counter() - t0, reference=out["reference"],
                     n_points=len(out["points"]), engines=out.get("engines", {}))
        gp = golden_path(case.id, golden_dir)
        if gp.is_file():
            gold = json.loads(gp.read_text(encoding="utf-8"))
            entry["golden"] = _compare_points(out["points"], gold, float(gold.get("tolerance_rel", GOLDEN_RTOL)))
        elif seed_missing:
            write_golden(case.id, out["points"], f"seeded by `rocketstudio golden run --seed-missing` on "
                         f"{report['date']}", golden_dir, out.get("engines"), out.get("golden_rtol"))
            entry["golden"] = {"status": "seeded", "points": len(out["points"])}
        else:
            entry["golden"] = {"status": "missing", "points": 0}
        ref = entry["reference"]
        say(f"{case.id}: reference {ref['status']} ({ref.get('summary', '')}); golden {entry['golden']['status']}"
            + (f" max rel {entry['golden'].get('max_rel', 0):.3g}" if entry['golden']['status'] in ('pass', 'fail')
               else ""))
    ran = [c for c in report["cases"] if c["ran"]]
    report["summary"] = {
        "cases": len(report["cases"]), "ran": len(ran),
        "no_runner": [c["id"] for c in report["cases"] if not c["runner"]],
        "errors": [c["id"] for c in report["cases"] if c["error"]],
        "reference_fail": [c["id"] for c in ran if c["reference"]["status"] != "pass"],
        "golden_fail": [c["id"] for c in ran if c["golden"]["status"] == "fail"],
        "seeded": [c["id"] for c in ran if c["golden"]["status"] == "seeded"],
        "missing_golden": [c["id"] for c in ran if c["golden"]["status"] == "missing"],
    }
    s = report["summary"]
    report["pass"] = not (s["errors"] or s["reference_fail"] or s["golden_fail"])
    return report
