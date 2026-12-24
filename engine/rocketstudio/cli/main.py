"""API-01: the headless command line, `python -m rocketstudio <command>`.

Calls the same engine functions as the sidecar, never the HTTP layer (PLAN 9). Every verify
script uses this, not the UI. Commands are registered in a table so later tasks add their own
(`fly`, `mc`, `report` ...) with register_command() and a provider entry in COMMAND_PROVIDERS.

Exit codes: 0 success; 1 a solve or check failed (results still written); 2 usage, file or
pipeline error (nothing computed). With --json, output (including errors) is one JSON document
on stdout; errors use the sidecar shape {code, message, why, fix, field}.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

COMMAND_PROVIDERS: tuple[str, ...] = ("rocketstudio.solid.cli", "rocketstudio.design.cli", "rocketstudio.cli.study")   # T8, T13, T25


@dataclass
class Command:
    name: str
    help: str
    setup: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace], int]


COMMANDS: dict[str, Command] = {}


def register_command(name: str, help: str, setup: Callable, run: Callable) -> None:
    if name in COMMANDS:
        raise ValueError(f"command {name} already registered")
    COMMANDS[name] = Command(name, help, setup, run)


class CliError(Exception):
    def __init__(self, err: dict[str, str]):
        super().__init__(err.get("message", ""))
        self.err = {k: str(err.get(k) or "") for k in ("code", "message", "why", "fix", "field")}


def _as_err(exc: BaseException) -> dict[str, str]:
    if hasattr(exc, "as_dict"):
        return exc.as_dict()
    return {"code": type(exc).__name__.upper(), "message": str(exc), "why": "", "fix": "", "field": ""}


def emit(args: argparse.Namespace, obj: Any, text: str) -> None:
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=1, ensure_ascii=False, allow_nan=False, default=str))
    else:
        print(text)


def _load_project(path: str):
    from ..io import project_file
    try:
        return project_file.load(path)
    except project_file.ProjectFileError as exc:
        raise CliError(exc.as_dict()) from None


def _store(args):
    if getattr(args, "no_store", False):
        return None
    from ..core.store import RunStore
    return RunStore(args.store) if args.store else RunStore()


# ------------------------------------------------------------------------------- solve

def _setup_solve(p):
    p.add_argument("module", help="module id (see `modules`), or 'all'")
    p.add_argument("project", help="path to a project file")
    p.add_argument("--store", help="run store (SQLite); default: the per-user data folder")
    p.add_argument("--no-store", action="store_true", help="do not record runs or use the cache")
    p.add_argument("--no-cache", action="store_true", help="recompute even if the cache has this case")
    p.add_argument("--force", action="store_true", help="solve even if the result is up to date")
    p.add_argument("--no-upstream", action="store_true", help="do not solve stale upstream modules first")
    p.add_argument("--dry-run", action="store_true", help="do not write the project file")
    p.add_argument("--json", action="store_true")


def _run_solve(args) -> int:
    from ..core import pipeline, state
    from ..core.modules import ModuleError
    from ..io import project_file
    proj = _load_project(args.project)
    st = _store(args)
    try:
        if args.module == "all":
            outs = pipeline.solve_all(proj, store=st, use_cache=not args.no_cache)
        else:
            outs = pipeline.solve(proj, args.module, store=st, use_cache=not args.no_cache, force=args.force,
                                  upstream=not args.no_upstream)
    except ModuleError as exc:
        raise CliError(exc.as_dict()) from None
    finally:
        if st is not None:
            st.close()
    if not args.dry_run:
        project_file.save(proj, args.project)
    statuses = state.statuses(proj)
    failed = [o for o in outs if o.status == "failed"]
    lines = []
    for o in outs:
        hit = " (cache hit)" if o.cache_hit else ""
        lines.append(f"{o.module}: {o.status}{hit} in {o.duration_s:.3f} s"
                     + (f" - {o.error['code']}: {o.error['message']}" if o.error else ""))
        r = proj.results.get(o.module)
        if r is not None and r.credibility:
            lines.append(f"  credibility: " + ", ".join(f"{c.method_id} {c.badge}" for c in r.credibility))
    lines.append("states: " + ", ".join(f"{k} {v}" for k, v in statuses.items()))
    emit(args, {"outcomes": [o.as_dict() for o in outs], "states": statuses,
                "written": None if args.dry_run else str(args.project)}, "\n".join(lines))
    return 1 if failed else 0


# ------------------------------------------------------------------------------ status

def _setup_status(p):
    p.add_argument("project")
    p.add_argument("--json", action="store_true")


def _run_status(args) -> int:
    from ..core import state
    proj = _load_project(args.project)
    out = {m: {"status": s, "why": state.explain(proj, m)} for m, s in state.statuses(proj).items()}
    text = "\n".join(f"{m:14s} {d['status']}" + (f"  ({'; '.join(d['why'])})" if d["why"] else "")
                     for m, d in out.items()) or "(no modules)"
    emit(args, out, text)
    return 0


# ----------------------------------------------------------------------------- modules

def _setup_modules(p):
    p.add_argument("--json", action="store_true")


def _run_modules(args) -> int:
    from ..core.modules import Registry
    reg = Registry.default()
    rows = []
    for mid in reg.order:
        s = reg.get(mid)
        rows.append({"id": mid, "title": s.title, "task": s.task, "depends_on": list(s.depends_on),
                     "dynamic_deps": s.dynamic_deps is not None, "solver": s.solver is not None})
    text = "\n".join(f"{r['id']:14s} {'solver' if r['solver'] else '      '}  {r['task']:24s} "
                     f"deps: {', '.join(r['depends_on']) or '-'}{' + dynamic' if r['dynamic_deps'] else ''}"
                     for r in rows)
    emit(args, rows, text)
    return 0


# ------------------------------------------------------------------------------- units

def _setup_units(p):
    sub = p.add_subparsers(dest="units_cmd", required=True)
    a = sub.add_parser("parse", help="parse a unit expression to SI")
    a.add_argument("expression")
    a.add_argument("quantity")
    a.add_argument("--default-unit")
    a.add_argument("--json", action="store_true")
    b = sub.add_parser("list", help="quantities and units")
    b.add_argument("--json", action="store_true")


def _run_units(args) -> int:
    from .. import units
    if args.units_cmd == "parse":
        try:
            exact = units.parse_exact(args.expression, args.quantity, args.default_unit)
            si = units.parse(args.expression, args.quantity, args.default_unit)
        except units.UnitError as exc:
            raise CliError(exc.as_dict()) from None
        base = units.QUANTITIES[args.quantity].base
        emit(args, {"si": si, "unit": base, "exact": f"{exact.numerator}/{exact.denominator}"},
             f"{si!r} {units.display_text(base)}")
        return 0
    rows = [{"quantity": q, "base": s.base, "SI": s.si_unit, "Imperial": s.imperial_unit, "units": list(s.units)}
            for q, s in units.QUANTITIES.items()]
    emit(args, rows, "\n".join(f"{r['quantity']:18s} SI {r['SI']:8s} Imperial {r['Imperial']:8s} "
                               f"{', '.join(r['units'])}" for r in rows))
    return 0


# ------------------------------------------------------------------------------ golden

def _setup_golden(p):
    sub = p.add_subparsers(dest="golden_cmd", required=True)
    a = sub.add_parser("run", help="run validation cases, compare with references and golden values")
    a.add_argument("--cases", help="validation cases folder (default validation/cases)")
    a.add_argument("--golden", help="golden files folder (default engine/tests/golden)")
    a.add_argument("--only", nargs="+", help="case ids")
    a.add_argument("--seed-missing", action="store_true", help="write golden files for cases that have none")
    a.add_argument("--out", help="write the full report (JSON) here")
    a.add_argument("--json", action="store_true")
    b = sub.add_parser("list", help="cases and whether a runner exists")
    b.add_argument("--json", action="store_true")


def _run_golden(args) -> int:
    from ..core import golden
    cases_dir = Path(args.cases) if getattr(args, "cases", None) else golden.CASES_DIR
    if args.golden_cmd == "list":
        kinds = golden.registry()
        rows = [{"id": c.id, "kind": c.kind, "runner": c.kind in kinds,
                 "golden": golden.golden_path(c.id).is_file()} for c in golden.discover(cases_dir)]
        emit(args, rows, "\n".join(f"{r['id']:14s} {r['kind']:22s} runner={r['runner']} golden={r['golden']}"
                                   for r in rows))
        return 0
    gdir = Path(args.golden) if args.golden else golden.GOLDEN_DIR
    rep = golden.run(cases_dir, gdir, only=args.only, seed_missing=args.seed_missing,
                     log=None if args.json else (lambda s: print(s, flush=True)))
    rep["via_cli"] = True
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(rep, indent=1, ensure_ascii=False, allow_nan=False, default=str) + "\n",
                                  encoding="utf-8")
    s = rep["summary"]
    emit(args, {"pass": rep["pass"], "summary": s, "out": args.out},
         f"golden: {s['ran']}/{s['cases']} cases ran; reference failures {s['reference_fail'] or 'none'}; "
         f"golden failures {s['golden_fail'] or 'none'}; errors {s['errors'] or 'none'}; seeded "
         f"{s['seeded'] or 'none'}; no runner: {len(s['no_runner'])} -> {'PASS' if rep['pass'] else 'FAIL'}")
    return 0 if rep["pass"] else 1


# -------------------------------------------------------------------------------- runs

def _setup_runs(p):
    sub = p.add_subparsers(dest="runs_cmd", required=True)
    for name, h in (("list", "recent runs"), ("show", "one run"), ("rerun", "re-run a stored case (EXP-03)")):
        a = sub.add_parser(name, help=h)
        if name != "list":
            a.add_argument("run_id", type=int)
        else:
            a.add_argument("--module")
            a.add_argument("--limit", type=int, default=20)
        a.add_argument("--store")
        a.add_argument("--json", action="store_true")


def _run_runs(args) -> int:
    from ..core import pipeline
    from ..core.store import RunStore
    st = RunStore(args.store) if args.store else RunStore()
    try:
        if args.runs_cmd == "list":
            rows = st.list(module=args.module, limit=args.limit)
            emit(args, rows, "\n".join(f"{r['id']:6d} {r['created_utc']} {r['module']:10s} {r['kind']:6s} "
                                       f"{r['status']:7s} {r['input_hash'][:12]}" for r in rows) or "(no runs)")
            return 0
        if args.runs_cmd == "show":
            try:
                run = st.get(args.run_id)
            except KeyError as exc:
                raise CliError({"code": "NO_SUCH_RUN", "message": str(exc)}) from None
            emit(args, run, json.dumps(run, indent=1, ensure_ascii=False, default=str))
            return 0
        try:
            r = pipeline.rerun(st, args.run_id)
        except KeyError as exc:
            raise CliError({"code": "NO_SUCH_RUN", "message": str(exc)}) from None
        emit(args, r, f"re-run of {r['of']} -> run {r['run_id']}: identical={r['identical']}"
                      f"{' (engine versions changed)' if r['engines_changed'] else ''}")
        return 0 if r["identical"] else 1
    finally:
        st.close()


# --------------------------------------------------------------------------------- new

def _setup_new(p):
    p.add_argument("project")
    p.add_argument("--name", default="Untitled")
    p.add_argument("--json", action="store_true")


def _run_new(args) -> int:
    from ..core.schema import new_project
    from ..io import project_file
    if Path(args.project).exists():
        raise CliError({"code": "EXISTS", "message": f"{args.project} already exists"})
    project_file.save(new_project(args.name), args.project)
    emit(args, {"written": args.project}, f"wrote {args.project}")
    return 0


register_command("solve", "solve a module of a project (and stale upstream modules)", _setup_solve, _run_solve)
register_command("status", "Unsolved / Solved / Stale / Failed per module", _setup_status, _run_status)
register_command("modules", "the module registry and dependency graph", _setup_modules, _run_modules)
register_command("units", "unit expressions and the unit table", _setup_units, _run_units)
register_command("golden", "validation-case regression harness (QA-01)", _setup_golden, _run_golden)
register_command("runs", "run history and cache (EXP-01, EXP-03)", _setup_runs, _run_runs)
register_command("new", "create an empty project file", _setup_new, _run_new)


def build_parser() -> argparse.ArgumentParser:
    for mod in COMMAND_PROVIDERS:
        importlib.import_module(mod)
    from ..core.appinfo import constants
    ap = argparse.ArgumentParser(prog="python -m rocketstudio",
                                 description=f"{constants()['APP_NAME']} engine command line (API-01)")
    sub = ap.add_subparsers(dest="command", required=True, metavar="command")
    for c in COMMANDS.values():
        c.setup(sub.add_parser(c.name, help=c.help, description=c.help))
    return ap


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = build_parser()
    args = ap.parse_args(argv)
    from ..plugins import host
    try:
        with host.as_user():                                # T25 (FLT-16): the plugins the user trusted in the app, and only those
            return COMMANDS[args.command].run(args)
    except CliError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"error": exc.err}, indent=1, ensure_ascii=False))
        else:
            print(f"error {exc.err['code']}: {exc.err['message']}"
                  + (f"\n  why: {exc.err['why']}" if exc.err["why"] else "")
                  + (f"\n  fix: {exc.err['fix']}" if exc.err["fix"] else ""), file=sys.stderr)
        return 2
