"""CLI commands added by T25 (API-01, API-03, RPT-01, RPT-05).

  batch run <project> <cases.csv> --out results.csv [--results a,b,...] [--jobs N]
                         API-03: a parameter study; each line of the CSV is one case (rocketstudio.batch says how a column is named)
  batch inputs <project> every input a column can name, with its value now
  report <project> --kind KIND --out <file.pdf | file.html>
                         any report of the app from the results in the project file; --solve solves what needs it first
"""

from __future__ import annotations

import sys
from pathlib import Path

from .main import CliError, _load_project, emit, register_command


def _fail(exc) -> CliError:
    return CliError(exc.as_dict() if hasattr(exc, "as_dict") else {"code": getattr(exc, "code", type(exc).__name__.upper()), "message": getattr(exc, "message", str(exc)),
                                                                  "fix": getattr(exc, "fix", ""), "field": getattr(exc, "field", "")})


def _setup_batch(p):
    sub = p.add_subparsers(dest="batch_cmd", required=True, metavar="batch_cmd")
    a = sub.add_parser("run", help="solve every case of a CSV file (API-03)")
    a.add_argument("project")
    a.add_argument("cases", help="CSV: the first line names the inputs, each line after it is one case")
    a.add_argument("--out", required=True, help="the CSV of results to write")
    a.add_argument("--results", help="what to write, separated by commas: flight.summary.apogee_agl_m,...")
    a.add_argument("--jobs", type=int, default=1, help="cases solved at the same time")
    a.add_argument("--json", action="store_true")
    b = sub.add_parser("inputs", help="the inputs a column can name")
    b.add_argument("project")
    b.add_argument("--json", action="store_true")


def _run_batch(args) -> int:
    from .. import batch
    proj = _load_project(args.project)
    if args.batch_cmd == "inputs":
        rows = batch.inputs(proj)
        emit(args, rows, "\n".join(f"{r['column']:60s} {r['value']!r} {r['unit']}" for r in rows))
        return 0
    out = Path(args.out)
    if out.resolve() in (Path(args.project).resolve(), Path(args.cases).resolve()):
        raise CliError({"code": "SAME_FILE", "message": "the results would overwrite the project or the cases", "field": "out"})
    if not 1 <= args.jobs <= 64:
        raise CliError({"code": "BAD_JOBS", "message": "--jobs is from 1 to 64", "field": "jobs"})
    try:
        text = Path(args.cases).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise CliError({"code": "FILE_NOT_FOUND", "message": f"cannot read {args.cases}", "why": str(exc)}) from None

    def progress(i, n, r):
        if not args.json:
            print(f"{i}/{n} {r['case'] or ''} {r['status']}{': ' + r['error'] if r['error'] else ''}", file=sys.stderr, flush=True)
    try:
        t = batch.run(proj, batch.read(text), [x.strip() for x in args.results.split(",") if x.strip()] if args.results else None, progress, args.jobs)
    except batch.BatchError as exc:
        raise _fail(exc) from None
    out.write_text(t.csv(), encoding="utf-8", newline="")
    bad = [r for r in t.rows if r["status"] != "ok"]
    emit(args, {"written": str(out), "cases": len(t.rows), "failed": len(bad), "columns": t.columns()}, f"wrote {out}: {len(t.rows)} cases, {len(bad)} failed")
    return 1 if bad else 0


def _setup_report(p):
    p.add_argument("project")
    p.add_argument("--kind", default="full_review", help="full_review, flight, solid_motor, design_review, flight_card, fmea, l1_package, l2_package, l3_package, competition_pack")
    p.add_argument("--out", required=True, help="a .pdf or an .html file")
    p.add_argument("--solve", action="store_true", help="solve what is unsolved or stale first (the project file is not changed)")
    p.add_argument("--json", action="store_true")


def _run_report(args) -> int:
    from ..core.appinfo import user_data_dir
    from ..desk import Desk
    from ..io import project_file
    out = Path(args.out)
    if out.suffix.lower() not in (".pdf", ".html"):
        raise CliError({"code": "BAD_ENDING", "message": "--out must end with .pdf or .html", "field": "out"})
    d = Desk(project_file.dumps(_load_project(args.project)), Path(args.project).name, user_data_dir())
    failed = [o for o in d.solve() if o["status"] == "failed"] if args.solve else []
    try:
        r = d.report(args.kind, {"html": out.suffix.lower() == ".html"})
    except Exception as exc:  # noqa: BLE001 - ReportError and the packs' errors carry a code
        if not hasattr(exc, "code"):
            raise
        raise _fail(exc) from None
    out.write_bytes(r["html"].encode("utf-8") if out.suffix.lower() == ".html" else r["pdf"])
    emit(args, {"written": str(out), "pages": r["pages"], "numbers": len(r["manifest"]), "marks": r["marks"], "failed": [o["module"] for o in failed], "errors": r["errors"]},
         f"wrote {out}: {r['title']}, {r['pages']} pages" + "".join(f"\n{m}" for m in r["marks"]) + "".join(f"\n{o['module']} failed: {o['error']['message']}" for o in failed))
    return 1 if failed else 0


register_command("batch", "a parameter study from a CSV of cases (API-03)", _setup_batch, _run_batch)
register_command("report", "write a report of a project as PDF or HTML (RPT-01, RPT-05)", _setup_report, _run_report)
