"""The .ork export (DES-13; verify_T32a O1, O2; ADR-037 decision 25).

Ten rockets: the six examples of the app that hold a rocket, and four of OpenRocket's own example files, read with our reader, which have what ours do not (boosters, pods, a cluster, two motors side by side). Each is
written, read back by our reader (O1) and opened by OpenRocket 24.12 itself (O2, tools/or_reference: development only, never shipped). The other example files of OpenRocket go through the same and
stand in the results beside the ten,
with one more comparison that no difference between two models can touch: OpenRocket's numbers for its own file against its numbers for ours (`same`). "Tube fin rocket" is among those: our CP of tube
fins is another method's, 5.3 % of the length in front of OpenRocket's (ADR-012 decision 3)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools")]
FILES = ("engine/rocketstudio/design/ork_write.py", "engine/rocketstudio/design/ork.py", "engine/rocketstudio/design/interchange.py", "engine/rocketstudio/design/massprops.py", "engine/rocketstudio/aero/barrowman.py",
         "tools/t32a/ork.py")
ORIGINAL = "original - "
OURS = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
THEIRS = ("Parallel booster staging", "Pods--powered with recovery deployment", "Clustered motors", "Airstart timing")


def numbers(design: dict) -> dict:
    """Mass, CG, CP at Mach 0.3 and length of the whole rocket without motors."""
    from rocketstudio.aero import module as aero
    from rocketstudio.design import massprops as mp
    m = mp.structure({"rocket": design["rocket"]})["body"]
    a = aero.analyze({"schema": 1, "rocket": design["rocket"], "configurations": [], "source": {}}, None, None, 0.3)
    return {"mass_kg": m.m, "cg_m": float(m.c[0]), "cp_m": a["cp_x_m"], "length_m": a["length_m"]}


def designs() -> tuple[dict[str, dict], dict[str, bytes]]:
    """The rockets by name, and OpenRocket's own files."""
    import run_T11 as T
    from rocketstudio.design import ork
    out = {n: json.loads((ROOT / "examples" / f"{n}.rocketstudio").read_text(encoding="utf-8"))["modules"]["design"]["inputs"] for n in OURS}
    jar = T.find_or_jar()
    theirs = {n.removesuffix(".ork"): data for n, data in (T.examples(jar) if jar else [])}
    return out | {n: ork.import_ork(data) for n, data in theirs.items()}, theirs


def openrocket(files: list[Path], folder: Path) -> dict:
    """What OpenRocket 24.12 reads in the files: {name: default configuration}, its version and its complaints."""
    import run_T11 as T
    jar = T.find_or_jar()
    java = T.find_java(jar)
    out = folder / "or.json"
    subprocess.run([str(java), "-Djava.awt.headless=true", "-cp", f"{jar}{os.pathsep}{ROOT / 'tools/or_reference/dist/or_reference.jar'}", "ORReference", str(out), "cloud", *map(str, files)], check=True, capture_output=True, timeout=600)
    d = json.loads(out.read_text(encoding="utf-8"))
    got = {}
    for f in d["files"]:
        c = next((c for c in f.get("configs") or [] if c["default"]), (f.get("configs") or [None])[0])
        got[f["file"].removesuffix(".ork")] = {"error": f.get("error"), "warnings": f.get("load_warnings"), "configs": len(f.get("configs") or []), "config": c}
    return {"version": d["openrocket_version"], "files": got}


def measure() -> dict:
    from rocketstudio.design import ork_write
    rel = lambda a, b: abs(a - b) / abs(b) if b else abs(a)  # noqa: E731
    back, files, want, said = {}, [], {}, {}
    with tempfile.TemporaryDirectory(prefix="t32a_ork_") as td:
        rockets, theirs = designs()
        for name, d in rockets.items():
            x = ork_write.write(d)
            a, b = numbers(d), numbers(x["back"])
            want[name] = a
            back[name] = {"case": name, **{f"{k}_rel": rel(b[f], a[f]) for k, f in (("mass", "mass_kg"), ("cg", "cg_m"), ("cp", "cp_m"), ("length", "length_m"))}}
            said[name] = [ln["text"] for ln in x["report"]]
            f = Path(td) / f"{name}.ork"
            f.write_bytes(x["data"])
            files.append(f)
            if name in theirs:
                f = Path(td) / f"{ORIGINAL}{name}.ork"
                f.write_bytes(theirs[name])
                files.append(f)
        o = openrocket(files, Path(td))
    rows, same = {}, []
    for name, a in want.items():
        g = o["files"].get(name) or {}
        c = g.get("config")
        if not c:
            rows[name] = {"case": name, "error": g.get("error") or "not opened"}
            continue
        L = c["length_m"]
        rows[name] = {"case": name, "mass_rel": rel(c["structure"]["mass_kg"], a["mass_kg"]), "cg_of_length": abs(c["structure"]["cg_m"][0] - a["cg_m"]) / L, "cp_of_length": abs(c["cp"]["x_m"] - a["cp_m"]) / L,
                      "ours": a, "openrocket": {"mass_kg": c["structure"]["mass_kg"], "cg_m": c["structure"]["cg_m"][0], "cp_m": c["cp"]["x_m"], "length_m": L}, "warnings": g["warnings"], "motors": [m["designation"] for m in c["motors"]]}
        if name in theirs:
            t = o["files"][ORIGINAL + name]["config"]
            same.append({"case": name, "mass_rel": rel(c["structure"]["mass_kg"], t["structure"]["mass_kg"]), "cg_of_length": abs(c["structure"]["cg_m"][0] - t["structure"]["cg_m"][0]) / L,
                         "cp_of_length": abs(c["cp"]["x_m"] - t["cp"]["x_m"]) / L, "cna_rel": rel(c["cp"]["cna"], t["cp"]["cna"]), "length_rel": rel(L, t["length_m"]),
                         "motors": [m["designation"] for m in c["motors"]] == [m["designation"] for m in t["motors"]], "configurations": g["configs"] == o["files"][ORIGINAL + name]["configs"]})
    ten = (*OURS, *THEIRS)
    return {"back": [back[n] for n in ten], "openrocket": [rows[n] for n in ten], "openrocket_version": o["version"], "same": same, "others": {"back": [r for n, r in back.items() if n not in ten], "openrocket": [r for n, r in rows.items() if n not in ten]},
            "report": {n: said[n] for n in ten}}
