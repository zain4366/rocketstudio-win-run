"""CLI commands of the solid motor (API-01): `python -m rocketstudio solid <command>`.

  simulate <inputs.json>      burnback and ballistics of a motor given as solid module inputs
  size <inputs.json>          sizing mode (the file holds the sizing targets)
  import-ric <file.ric>       openMotor file -> solid inputs (--out file.json and/or --project p)
  import-dxf <file.dxf>       port outlines of a DXF file as custom-grain polygons
  export <project> --out dir  .eng, .rse, .csv and .dxf files from the solved motor of a project
  shapes | burn-rates         the grain library and the burn-rate library
A motor inside a project is solved with the general `solve solid <project>`.
Exit codes as for every command: 0 success, 1 solved with a failed check, 2 usage or file error.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..cli.main import CliError, emit, register_command

MAX_JSON = 20_000_000


def _fail(exc: BaseException) -> CliError:
    if hasattr(exc, "as_dict"):
        return CliError(exc.as_dict())
    from pydantic import ValidationError
    if isinstance(exc, ValidationError):
        e = exc.errors()[0]
        loc = ".".join(str(x) for x in e.get("loc", ()))
        return CliError({"code": "BAD_INPUTS", "message": f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")), "field": loc,
                         "fix": "correct the inputs named above"})
    return CliError({"code": type(exc).__name__.upper(), "message": str(exc)})


def _read_json(path: str) -> dict:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_JSON:
            raise CliError({"code": "FILE_TOO_LARGE", "message": f"{p.name} is too large"})
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise CliError({"code": "FILE_NOT_FOUND", "message": f"cannot read {path}", "why": str(exc)}) from None
    except ValueError as exc:
        raise CliError({"code": "BAD_JSON", "message": f"{p.name} is not valid JSON", "why": str(exc)[:200]}) from None
    if not isinstance(doc, dict):
        raise CliError({"code": "BAD_JSON", "message": f"{p.name} must hold a JSON object"})
    return doc


def _read_bytes(path: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise CliError({"code": "FILE_NOT_FOUND", "message": f"cannot read {path}", "why": str(exc)}) from None


def _settings(args) -> dict:
    s = {}
    if getattr(args, "map_size", None):
        s["map_size"] = args.map_size
    if getattr(args, "web_steps", None):
        s["web_steps"] = args.web_steps
    if getattr(args, "backend", None):
        s["fmm_backend"] = args.backend
    if getattr(args, "no_transients", False):
        s["transients"] = False
    return s


def _summary_text(v: dict, warnings: list[str]) -> str:
    n = v["nominal"]
    lines = [f"class {n['class']['designation']}   total impulse {n['total_impulse_Ns']:.1f} N s (vacuum {n['total_impulse_vac_Ns']:.1f})",
             f"burn time {n['burn_time_s']:.3f} s (ignition {n['t_ignition_s'] * 1e3:.1f} ms, tail-off {n['t_tailoff_s'] * 1e3:.1f} ms)",
             f"peak Pc {n['pc_max_Pa'] / 1e6:.3f} MPa at {n['peak_pressure_instant']['t_s']:.3f} s   Kn {n['kn_initial']:.1f} to {n['kn_max']:.1f}",
             f"Isp {n['isp_s']:.1f} s   propellant {n['propellant_mass_kg']:.4f} kg   average thrust {n['average_thrust_N']:.1f} N",
             f"thermo source: {v['source']}", f"badge: {v['badge']}"]
    if v.get("sizing"):
        p = v["sizing"]["proposal"]
        lines.insert(0, f"proposal: {p['segments']} BATES segments x {p['segment_length_m'] * 1e3:.1f} mm, core {p['core_diameter_m'] * 1e3:.2f} mm, "
                        f"throat {p['throat_diameter_m'] * 1e3:.2f} mm, expansion ratio {p['expansion_ratio']:.2f}")
        for c in v["sizing"]["comparison"]:
            lines.append(f"  target {c['target']:18s} asked {c['asked']:.5g}  result {c['result']:.5g}  {c['deviation']:+.2%}  "
                         f"{'met' if c['met'] else 'NOT MET'}")
    lines += [f"warning: {w}" for w in warnings]
    return "\n".join(lines)


def _solve_file(args, mode: str) -> int:
    from . import module
    doc = _read_json(args.inputs)
    inputs = doc.get("inputs") if isinstance(doc.get("inputs"), dict) and "propellant" not in doc else doc
    settings = dict(doc.get("settings") or {}) if inputs is not doc else {}
    settings.update(_settings(args))
    try:
        m = module.SolidInputs.model_validate(dict(inputs, mode=mode))
        out = module.solve(m, {}, settings, None)
    except Exception as exc:  # noqa: BLE001 - every engine error has the sidecar shape
        raise _fail(exc) from None
    result = {"values": out.values, "warnings": out.warnings,
              "credibility": [c.model_dump(mode="python") for c in out.credibility]}
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(result, indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    n = out.values["nominal"]
    brief = {"summary": {k: n[k] for k in ("total_impulse_Ns", "burn_time_s", "pc_max_Pa", "isp_s", "propellant_mass_kg", "average_thrust_N")},
             "class": n["class"]["designation"], "source": out.values["source"], "badge": out.values["badge"],
             "sizing": out.values.get("sizing"), "warnings": out.warnings, "out": args.out}
    emit(args, brief, _summary_text(out.values, out.warnings))
    if mode == "sizing" and not out.values["sizing"]["all_met"]:
        return 1
    return 0


def _run(args) -> int:
    cmd = args.solid_cmd
    if cmd == "simulate":
        return _solve_file(args, "grain")
    if cmd == "size":
        return _solve_file(args, "sizing")
    if cmd == "shapes":
        from . import grains
        rows = [{"shape": s, "burnback": "closed form" if s in grains.ANALYTIC else "fast marching"} for s in grains.SHAPES]
        emit(args, rows, "\n".join(f"{r['shape']:12s} {r['burnback']}" for r in rows))
        return 0
    if cmd == "burn-rates":
        from . import burnrate
        rows = [{"id": k, "propellant": r.get("propellant"), "status": r.get("status", "available"),
                 "ranges": len(r.get("ranges") or []), "source": r.get("source")} for k, r in burnrate.library().items()]
        emit(args, rows, "\n".join(f"{r['id']:16s} {r['status']:12s} {r['ranges']} ranges  {str(r['source'])[:90]}" for r in rows))
        return 0
    if cmd == "import-ric":
        from . import ric
        try:
            r = ric.read(_read_bytes(args.file), Path(args.file).name)
            from . import module
            module.SolidInputs.model_validate(r["inputs"])
        except CliError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _fail(exc) from None
        written = []
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps({"inputs": r["inputs"], "settings": r["settings"]}, indent=1) + "\n", encoding="utf-8")
            written.append(args.out)
        if args.project:
            from ..core.schema import ModuleData, new_project
            from ..io import project_file
            p = Path(args.project)
            try:
                proj = project_file.load(p) if p.exists() else new_project(p.stem)
            except project_file.ProjectFileError as exc:
                raise CliError(exc.as_dict()) from None
            proj.modules["solid"] = ModuleData(inputs=r["inputs"])
            if r["settings"]:
                proj.settings.solver["solid"] = dict(proj.settings.solver.get("solid") or {}, **r["settings"])
            project_file.save(proj, p)
            written.append(str(p))
        emit(args, {"meta": r["meta"], "warnings": r["warnings"], "settings": r["settings"], "written": written},
             f"read {len(r['inputs']['segments'])} grains ({', '.join(r['meta']['grain_types'])}), propellant "
             f"{r['meta']['propellant']!r}" + "".join(f"\nnote: {w}" for w in r["warnings"])
             + "".join(f"\nwrote {w}" for w in written))
        return 0
    if cmd == "import-dxf":
        from ..io import dxf_min
        try:
            doc = dxf_min.read(_read_bytes(args.file), unit=args.unit)
            polys, warnings = dxf_min.port_polygons(doc)
        except Exception as exc:  # noqa: BLE001
            raise _fail(exc) from None
        out = {"polygons": polys, "warnings": warnings, "unit_m": doc["unit_m"]}
        if args.out:
            Path(args.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
        emit(args, out, f"{len(polys)} closed outlines" + "".join(f"\nnote: {w}" for w in warnings))
        return 0
    if cmd == "export":
        from ..core import state
        from ..io import project_file
        from . import export, module
        try:
            proj = project_file.load(args.project)
        except project_file.ProjectFileError as exc:
            raise CliError(exc.as_dict()) from None
        res = proj.results.get("solid")
        if "solid" not in proj.modules or res is None or res.status != "solved":
            raise CliError({"code": "NO_RESULT", "message": "the project has no solved solid motor",
                            "fix": "run: python -m rocketstudio solve solid <project>"})
        if state.status(proj, "solid") == "stale" and not args.allow_stale:
            raise CliError({"code": "STALE_RESULT", "message": "the solid motor result is stale (inputs changed since it was solved)",
                            "fix": "solve it again, or pass --allow-stale"})
        try:
            inputs = res.values["sizing"]["proposed_inputs"] if res.values.get("mode") == "sizing" else None
            if inputs is None:
                m = module.SolidInputs.model_validate(proj.modules["solid"].inputs)
                inputs = {"segments": [s.geometry() for s in m.segments], "nozzle": m.nozzle.model_dump(mode="python")}
            paths = export.write_all(res.values, inputs, args.out, args.stem)
        except Exception as exc:  # noqa: BLE001
            raise _fail(exc) from None
        emit(args, {"written": paths}, "\n".join(f"wrote {p}" for p in paths.values()))
        return 0
    raise CliError({"code": "USAGE", "message": f"unknown solid command {cmd}"})


def _setup(p):
    sub = p.add_subparsers(dest="solid_cmd", required=True)
    for name, h in (("simulate", "burnback and ballistics of a motor (solid module inputs as JSON)"),
                    ("size", "sizing mode: targets -> proposed motor, compared with every target")):
        a = sub.add_parser(name, help=h)
        a.add_argument("inputs", help="JSON file: the solid inputs, or {inputs, settings}")
        a.add_argument("--out", help="write the full result (JSON) here")
        a.add_argument("--map-size", type=int)
        a.add_argument("--web-steps", type=int)
        a.add_argument("--backend", choices=("auto", "scikit-fmm", "own"))
        a.add_argument("--no-transients", action="store_true", help="classic quasi-steady curve only")
        a.add_argument("--json", action="store_true")
    a = sub.add_parser("import-ric", help="read an openMotor .ric file as solid motor inputs")
    a.add_argument("file")
    a.add_argument("--out", help="write {inputs, settings} as JSON")
    a.add_argument("--project", help="put the inputs into this project file (created if missing)")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("import-dxf", help="closed outlines of a DXF file as custom-grain polygons")
    a.add_argument("file")
    a.add_argument("--unit", default="mm", choices=("mm", "cm", "m", "in", "ft"), help="unit when the file states none")
    a.add_argument("--out")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("export", help="write .eng, .rse, .csv and .dxf from the solved motor of a project")
    a.add_argument("project")
    a.add_argument("--out", required=True, help="folder")
    a.add_argument("--stem", default="motor")
    a.add_argument("--allow-stale", action="store_true")
    a.add_argument("--json", action="store_true")
    for name, h in (("shapes", "the grain library"), ("burn-rates", "the burn-rate library")):
        a = sub.add_parser(name, help=h)
        a.add_argument("--json", action="store_true")


register_command("solid", "solid motor: simulate, size, import-ric, import-dxf, export (SOL-01..SOL-11)", _setup, _run)
