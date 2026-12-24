"""CLI commands of the rocket design (API-01; T13, ADR-011 decision 8): `python -m rocketstudio design <command>`.

  import <file.ork> [--project p] [--out design.json] [--library DIR]
                         DES-13: an OpenRocket file as a design; motors resolved against the motor library (T10: the
                         bundled generic motors and the user's own, in DIR or the app's user folder); with --project
                         the rocket goes into modules.design and its motor configurations into modules.motor_library
                         (each mount named by the component that holds it), like the sidecar's import
  mass <project | design.json> [--configuration ID]
                         DES-05: mass, CG and inertia of the rocket (with the motors of the active configuration when
                         the project has one), the same numbers the Designer shows
Exit codes as for every command: 0 success, 2 usage or file error.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..cli.main import CliError, emit, register_command


def _fail(exc: BaseException) -> CliError:
    if hasattr(exc, "as_dict"):
        return CliError(exc.as_dict())
    return CliError({"code": type(exc).__name__.upper(), "message": str(exc)})


def _setup(p):
    sub = p.add_subparsers(dest="design_cmd", required=True, metavar="design_cmd")
    a = sub.add_parser("import", help="an OpenRocket .ork file as a design (DES-13)")
    a.add_argument("file")
    a.add_argument("--project", help="write the rocket (and motor configurations) into this project file")
    a.add_argument("--out", help="write the design JSON here")
    a.add_argument("--library", help="the app's user folder holding the motor library (default: this computer's)")
    a.add_argument("--json", action="store_true")
    b = sub.add_parser("mass", help="mass, CG and inertia of a project's rocket (DES-05)")
    b.add_argument("source", help="a project file or a design JSON file")
    b.add_argument("--json", action="store_true")


def _library(folder: str | None):
    from ..core.appinfo import user_data_dir
    from ..motors.library import Library
    return Library(Path(folder) if folder else user_data_dir())


def _run_import(args) -> int:
    from ..api.t13 import ork_motor_configs
    from ..design import mounts, ork
    p = Path(args.file)
    if not p.is_file():
        raise CliError({"code": "NOT_FOUND", "message": f"no file {args.file}"})
    lib = _library(args.library)
    try:
        d = ork.import_ork(p.read_bytes(), p.name, mounts.library_lookup(lib))
    except ork.OrkError as exc:
        raise _fail(exc) from None
    ml, warns = ork_motor_configs(d, lib)
    out = {"name": d["rocket"]["name"], "counts": d.get("counts"), "warnings": d.get("warnings", []) + warns,
           "unresolved_motors": d.get("unresolved_motors"), "configurations": len((ml or {}).get("configurations") or []),
           "resolved_motors": sorted({m["motor"] for c in (ml or {}).get("configurations") or [] for s in c["stages"] for m in s["mounts"]})}
    design = {k: d[k] for k in ("schema", "rocket", "configurations", "source", "warnings", "counts", "unresolved_motors") if k in d}
    if args.out:
        Path(args.out).write_text(json.dumps(design, indent=1) + "\n", encoding="utf-8")
    if args.project:
        from ..core.schema import ModuleData, new_project
        from ..io import project_file
        from ..motors.module import MotorLibraryInputs
        pp = Path(args.project)
        proj = project_file.load(pp) if pp.is_file() else new_project(d["rocket"]["name"])
        proj.modules["design"] = ModuleData(inputs=design)
        if ml is not None:
            proj.modules["motor_library"] = ModuleData(inputs=MotorLibraryInputs.model_validate(ml).model_dump(mode="json"))
        from ..core.modules import Registry
        reg = Registry.default()
        proj.modules = {m: proj.modules[m] for m in sorted(proj.modules, key=reg.sort_key)}
        project_file.save(proj, pp)
        out["project"] = str(pp)
    emit(args, out, f"imported {out['name']}: {out['counts']}; {out['configurations']} motor configurations, "
                    f"{len(out['resolved_motors'])} motors found, {len(out['unresolved_motors'] or [])} not in the library"
                    + "".join(f"\n  warning: {w}" for w in out["warnings"][:20]))
    return 0


def mass_report(source: Path) -> dict:
    """DES-05 for a project file (with its motor configurations) or a bare design JSON."""
    from ..design import inputs as dinputs
    from ..design import massprops, mounts
    doc = json.loads(source.read_text(encoding="utf-8-sig"))
    ml_vals = None
    if isinstance(doc.get("modules"), dict):
        raw = (doc["modules"].get("design") or {}).get("inputs")
        mli = (doc["modules"].get("motor_library") or {}).get("inputs")
        if isinstance(mli, dict) and mli.get("configurations"):
            ml_vals = mounts.solved_configurations(mli)
    else:
        raw = doc.get("design", doc)
    if not isinstance(raw, dict) or "rocket" not in raw:
        raise CliError({"code": "NO_ROCKET", "message": f"{source.name} holds no rocket", "fix": "import an .ork file first"})
    design = dinputs.validate(raw)
    link = mounts.link(design, ml_vals) if ml_vals else {"motors": {}, "warnings": [], "linked": []}
    r = massprops.compute(design, link["motors"] or None)
    out = {"name": design["rocket"]["name"], "structure": r["structure"], "length_m": r["length_m"],
           "reference_diameter_m": r["reference_diameter_m"], "motors": link.get("linked"), "warnings": link.get("warnings")}
    for k in ("launch", "burnout"):
        if k in r:
            out[k] = r[k]
    return out


def _run_mass(args) -> int:
    from ..design.model import DesignError
    p = Path(args.source)
    if not p.is_file():
        raise CliError({"code": "NOT_FOUND", "message": f"no file {args.source}"})
    try:
        out = mass_report(p)
    except (DesignError, ValueError) as exc:
        raise _fail(exc) from None
    s = out["structure"]
    txt = f"{out['name']}: structure {s['mass_kg'] * 1000:.1f} g, CG {s['cg_m'][0] * 1000:.1f} mm, length {out['length_m'] * 1000:.1f} mm"
    if "launch" in out:
        txt += f"; lift-off {out['launch']['mass_kg'] * 1000:.1f} g, CG {out['launch']['cg_m'][0] * 1000:.1f} mm"
    emit(args, out, txt)
    return 0


def _run(args) -> int:
    return {"import": _run_import, "mass": _run_mass}[args.design_cmd](args)


register_command("design", "the rocket: import an .ork file, mass properties (DES-05, DES-13)", _setup, _run)
