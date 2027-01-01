"""The bench in the packaged program, and what the package gained (verify_T30a S1): python tools/t30a/built.py [<sidecar program or folder with it>]

pySerial, the bench's modules and its process are loaded only when a test starts, so a build without one of them would show only in the installed app. This starts the program as the shell does, runs a test in the
loop-back beside one from the source on the same machine, asks for the list of ports, and looks into the program's own archive for the parts of pySerial that open network connections. Needs PyInstaller (the build's
environment has it). -> results/T30a/logs/built.json, which `run_T30a.py sizes` reads; exit 1 when something is missing."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "tools"), str(ROOT / "tools" / "t30a")]
import routes  # noqa: E402

LOGS = ROOT / "results" / "T2" / "logs"          # what tools/run_T2.ps1 wrote about its build
BUILD = ROOT / "build" / "T2"
LATER = {"platformdirs"}          # a package that a later task added, with a check of its own (T32a: RocketPy 1.14.0 needs it, verify_T32a Q1)
NETWORK = ("serial.urlhandler", "serial.rfc2217")


def program_in(where: Path) -> Path | None:
    return where if where.is_file() else next((f for f in sorted(where.rglob("rocketstudio-sidecar*")) if f.is_file() and f.suffix in ("", ".exe")), None)          # its folder has the same name


def test_of(program: list[str] | None) -> dict:
    """A test in each format, in one app: what does not depend on the moment, and the verdicts."""
    a, out = routes.App("built", program), {}
    try:
        a.flown("l1-generic-h")
        for fmt in ("text", "mavlink"):
            t = a.test({**routes.QUICK, "format": fmt})
            out[fmt] = {k: t[k] for k in ("state", "lines", "lines_of_the_trace", "samples", "bytes", "from_s", "until_s", "rate_hz")} | {"events": [[e["event"], round(e["planned_s"], 9), e["verdict"]] for e in t["events"]]}
        p = a.get("/v1/bench/ports")
        out["ports"] = {"error": p["error"], "names": [x["name"] for x in p["ports"]]}
    finally:
        a.close()
    return out


def modules_of(program: Path) -> list[str]:
    """Every Python module in the packaged program."""
    from PyInstaller.archive.readers import CArchiveReader
    a = CArchiveReader(str(program))
    names: set[str] = set()
    for n in a.toc:
        if n.lower().endswith(".pyz"):
            names |= set(a.open_embedded_archive(n).toc)
    if not names:
        raise RuntimeError("no Python archive in the program")
    return sorted(names)


def main(argv: list[str]) -> int:
    where = Path(argv[0]) if argv else BUILD / "sidecar"
    program = program_in(where)
    if program is None:
        print(f"no sidecar program in {where}")
        return 2
    theirs, ours, modules = test_of([str(program)]), test_of(None), modules_of(program)
    same = all(theirs[f] == ours[f] and theirs[f]["state"] == "finished" and theirs[f]["lines"] >= 500 for f in ("text", "mavlink"))
    now = {e["name"] for e in json.loads((BUILD / "licenses" / "licences_index.json").read_text(encoding="utf-8"))["entries"] if e["kind"] == "python"} - LATER
    before = set(json.loads((ROOT / "tools" / "t30a" / "packages_before.json").read_text(encoding="utf-8"))["python"])
    out = {"sidecar_bytes": json.loads((LOGS / "sizes_sidecar.json").read_text(encoding="utf-8-sig"))["bytes"], "installer_bytes": json.loads((LOGS / "installer.json").read_text(encoding="utf-8-sig"))["installer_bytes"],
           "added": sorted(now - before), "gone": sorted(before - now), "serial_network_modules": [m for m in modules if m.startswith(NETWORK)], "bench_in_build": same,
           "ports_listed_in_build": theirs["ports"]["error"] is None and theirs["ports"] == ours["ports"] and "serial" in modules, "tests": {"packaged": theirs, "source": ours},
           "serial_modules": [m for m in modules if m.split(".")[0] == "serial"]}
    f = ROOT / "results" / "T30a" / "logs" / "built.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"built: sidecar {out['sidecar_bytes'] / 1e6:.0f} MB, installer {out['installer_bytes'] / 1e6:.0f} MB; packages added {out['added']}, gone {out['gone']}; pySerial's network parts: {out['serial_network_modules'] or 'none'}; "
          f"a test in the packaged program {'gives what the source gives' if same else 'does NOT give what the source gives'}; ports {theirs['ports']}, source {ours['ports']}")
    return 0 if same and out["ports_listed_in_build"] and out["added"] == ["pyserial"] and not out["gone"] and not out["serial_network_modules"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
