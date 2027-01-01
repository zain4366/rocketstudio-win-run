"""The Explorer, the replay and the video writer in the packaged program, and how large it is (verify_T31 S1): python tools/t31/built.py [<sidecar program or folder with it>]

What the packager leaves out would show only in the installed app: a module that is loaded when the replay is asked for (RocketPy's motors, the grain of a finished burn), the page's own files, the
video writer. This starts the program as the shell does, flies, asks for the replay, restores a stored case and works it out again, and compares every number with the source on the same machine; every
page file it serves is compared with the repository's. -> results/T31/logs/built.json, which `run_T31.py sizes` reads; exit 1 on a difference above 1e-9."""

from __future__ import annotations

import hashlib
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "tools"), str(ROOT / "tools" / "t31")]
import routes  # noqa: E402
from t26.packaged import compare  # noqa: E402

TOL = 1e-9
LATER = {"pyserial", "platformdirs"}          # packages that later tasks added, each with a check of its own (T30a: verify_T30a S1; T32a: RocketPy 1.14.0 needs platformdirs, verify_T32a Q1); T31 itself added none
LOGS = ROOT / "results" / "T2" / "logs"          # what tools/run_T2.ps1 wrote about its build
BUILD = ROOT / "build" / "T2"
UI = ROOT / "app" / "ui" / "shell"
PAGE = ("js/replay/*.js", "js/video/*.js", "js/pages/explorer*.js", "js/pages/flight_replay*.js", "js/pages/flowfield*.js")


def flown(program: list[str] | None) -> dict:
    """What the replay and the Explorer give in one app: the numbers, without times."""
    a, out = routes.App("built", program), {}
    try:
        for name in (routes.L1, routes.KNSB):
            d = routes.flown(a, name)
            q = a.job("/v1/flight/replay/attitude")
            out[f"replay {name}"] = {k: d[k] for k in ("t", "vars", "grains", "motors", "deployments", "end_s")} | {"attitude": q["e"], "same": int(q["same"])}
        first = a.runs("?module=flight&limit=100")["rows"][-1]["id"]
        a.fins(0.09)
        a.post("/v1/explorer/restore", {"run": first})
        out["restored"] = {"design": json.loads(a.document())["modules"]["design"]["inputs"]}
        again = a.job("/v1/explorer/rerun", {"run": first})
        out["run again"] = {"same": int(bool(again["identical"]))}
        out["_files"] = served(a) if program else {}
    finally:
        a.close()
    return out


def served(a) -> dict:
    """{page file: True if the program serves the repository's bytes}; the video writer is one of them."""
    rel = sorted({f.relative_to(UI).as_posix() for p in PAGE for f in UI.glob(p)}) + writer()
    return {r: (lambda s, b: s == 200 and digest(b) == digest((UI / r).read_bytes()))(*a.raw("GET", f"/static/{r}")) for r in rel}


def digest(b: bytes) -> str:
    return hashlib.sha256(b.replace(b"\r\n", b"\n")).hexdigest()


def writer() -> list[str]:
    parts = json.loads((UI / "vendor" / "manifest.json").read_text(encoding="utf-8"))["packages"]
    return [f["path"] for p in parts if p["name"] == "mediabunny" for f in p["files"]]


def main(argv: list[str]) -> int:
    where = Path(argv[0]) if argv else BUILD / "sidecar"
    program = where if where.is_file() else next((f for f in sorted(where.rglob("rocketstudio-sidecar*")) if f.is_file() and f.suffix in ("", ".exe")), None)          # its folder has the same name
    if program is None:
        print(f"no sidecar program in {where}")
        return 2
    with ThreadPoolExecutor(2) as both:
        theirs, ours = both.map(flown, ([str(program)], None))
    rows = {}
    files = theirs.pop("_files")
    ours.pop("_files")
    for k in ours:
        n, worst, at = compare(ours[k], theirs[k])
        rows[k] = {"numbers": n, "difference": worst if math.isfinite(worst) else None, "at": at, "equal": n > 0 and worst <= TOL}
        print(k, rows[k], flush=True)
    other = [f for f, same in files.items() if not same]
    print(f"{len(files)} page files served, not the repository's: {', '.join(other) or 'none'}")
    index = json.loads((BUILD / "licenses" / "licences_index.json").read_text(encoding="utf-8"))
    now = {e["name"] for e in index["entries"] if e["kind"] == "python"} - LATER
    before = set(json.loads((ROOT / "tools" / "t31" / "packages_before.json").read_text(encoding="utf-8"))["python"])
    video = writer()
    out = {"sidecar_bytes": json.loads((LOGS / "sizes_sidecar.json").read_text(encoding="utf-8-sig"))["bytes"], "installer_bytes": json.loads((LOGS / "installer.json").read_text(encoding="utf-8-sig"))["installer_bytes"],
           "replay_in_build": all(r["equal"] for r in rows.values()) and theirs["run again"]["same"] == 1 and all(same for f, same in files.items() if f not in video),
           "video_writer_in_build": bool(video) and all(files.get(f) for f in video) and any(e["name"] == "mediabunny" for e in index["entries"]),
           "packages_as_before": now == before, "added": sorted(now - before), "gone": sorted(before - now), "compared": rows, "page_files": len(files), "page_files_differ": other}
    f = ROOT / "results" / "T31" / "logs" / "built.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    ok = out["replay_in_build"] and out["video_writer_in_build"] and out["packages_as_before"]
    print(f"built: sidecar {out['sidecar_bytes'] / 1e6:.0f} MB, installer {out['installer_bytes'] / 1e6:.0f} MB; replay and Explorer {'as the source' if out['replay_in_build'] else 'NOT as the source'}; video writer "
          f"{'in the build' if out['video_writer_in_build'] else 'MISSING'}; packages {'as before' if out['packages_as_before'] else 'NOT as before'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
