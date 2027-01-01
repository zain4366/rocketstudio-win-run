"""What the installed program carries, and how large it is (verify_T32 S1): python tools/t32/built.py [<sidecar program or folder with it>]

The help, the examples with their stored results and the pages are data to the packager: a file that it leaves out shows only in the installed app. Every one of them is looked for in the package, byte for byte, and
the packaged program is asked for each guide, tutorial and example. The Python packages are compared with those of the build before T32. -> results/T32/logs/built.json, which `run_T32.py sizes` reads; exit 1 when
something is missing."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "tools"), str(ROOT / "tools" / "t30")]
import routes  # noqa: E402

LOGS = ROOT / "results" / "T2" / "logs"          # what tools/run_T2.ps1 wrote about its build
BUILD = ROOT / "build" / "T2"
PAGES = ROOT / "app" / "ui" / "shell"
HELP = ("guide", "fields", "evaluate", "index", "glossary", "tutorials", "validation")
LATER = {"platformdirs"}          # a package that a later task added, with a check of its own (T32a: RocketPy 1.14.0 needs it, verify_T32a Q1)
NOT_SHIPPED = ("bench/", "vendor/echarts/")      # app/sidecar/rocketstudio-sidecar.spec


def program_in(where: Path) -> Path | None:
    return where if where.is_file() else next((f for f in sorted(where.rglob("rocketstudio-sidecar*")) if f.is_file() and f.suffix in ("", ".exe")), None)          # its folder has the same name


def left_out(inside: Path, sources: list[tuple[Path, str]]) -> list[str]:
    """The files of the source that the package lacks or holds in another version. inside: the folder with the program's data."""
    out = []
    for f, rel in sources:
        g = inside / rel
        if not g.is_file():
            out.append(f"{rel}: not in the package")
        elif g.read_bytes() != f.read_bytes():
            out.append(f"{rel}: another version")
    return out


def files(folder: Path, base: str, skip: tuple[str, ...] = ()) -> list[tuple[Path, str]]:
    return [(f, f"{base}/{r}") for f in sorted(folder.rglob("*")) if f.is_file() and "__pycache__" not in f.parts and not (r := f.relative_to(folder).as_posix()).startswith(skip or ("\0",))]


def asked(program: list[str]) -> dict:
    """What the packaged program itself says it has: its version, the examples, the help."""
    a = routes.App("built", program)
    try:
        ex, opened = a.get("/v1/examples"), []
        for e in ex["examples"]:
            a.post("/v1/examples/open", {"id": e["id"]})
            opened.append(e["id"])
        out = {"version": a.get("/v1/help/about")["app"]["version"], "examples": opened}
        for k in HELP:
            s, v = a.ask("GET", f"/v1/help/{k}")
            out[k] = {"status": s, "bytes": len(json.dumps(v))}
        return out
    finally:
        a.close()


def main(argv: list[str]) -> int:
    where = Path(argv[0]) if argv else BUILD / "sidecar"
    program = program_in(where)
    if program is None:
        print(f"no sidecar program in {where}")
        return 2
    inside = program.parent / "_internal"
    help_gone = left_out(inside, files(ROOT / "data" / "help", "data/help"))
    examples_gone = left_out(inside, files(ROOT / "examples", "examples"))
    pages_gone = left_out(inside, files(PAGES, "ui", NOT_SHIPPED))
    says = asked([str(program)])
    now = {e["name"] for e in json.loads((BUILD / "licenses" / "licences_index.json").read_text(encoding="utf-8"))["entries"] if e["kind"] == "python"} - LATER
    before = set(json.loads((ROOT / "tools" / "t32" / "packages_before.json").read_text(encoding="utf-8"))["python"])
    want = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_VERSION"]
    n = len(json.loads((ROOT / "examples" / "index.json").read_text(encoding="utf-8"))["examples"])
    out = {"sidecar_bytes": json.loads((LOGS / "sizes_sidecar.json").read_text(encoding="utf-8-sig"))["bytes"], "installer_bytes": json.loads((LOGS / "installer.json").read_text(encoding="utf-8-sig"))["installer_bytes"],
           "help_in_build": not help_gone and not pages_gone and all(says[k]["status"] == 200 and says[k]["bytes"] > 1000 for k in HELP),
           "examples_in_build": not examples_gone and len(says["examples"]) == n, "version_in_build": says["version"], "packages_as_before": now == before, "added": sorted(now - before), "gone": sorted(before - now),
           "left_out": (help_gone + examples_gone + pages_gone)[:40], "says": says}
    f = ROOT / "results" / "T32" / "logs" / "built.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    ok = out["help_in_build"] and out["examples_in_build"] and out["packages_as_before"] and says["version"] == want
    print(f"built: sidecar {out['sidecar_bytes'] / 1e6:.0f} MB, installer {out['installer_bytes'] / 1e6:.0f} MB; version {says['version']}; {len(says['examples'])} examples and the help {'in it' if ok else 'NOT as they should be'}; "
          f"packages {'as before' if out['packages_as_before'] else 'added ' + str(out['added']) + ', gone ' + str(out['gone'])}{'; left out: ' + ', '.join(out['left_out'][:5]) if out['left_out'] else ''}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
