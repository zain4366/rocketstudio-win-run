"""Licences of the Rust crates linked into the shell (T18, HLP-04; the T2 note "Rust crate licences are T18's job").

Input: `cargo metadata --format-version 1 --filter-platform x86_64-pc-windows-msvc --locked --offline` of app/src-tauri (run by
tools\\run_T2.ps1 -Stage sidecar). From the root package, follows the resolve graph's normal dependencies only (build-script and dev
dependencies are not linked into the shipped executable). For each crate, copies its LICENSE*/COPYING*/NOTICE*/COPYRIGHT* files
from its source folder in the cargo registry to <out>/rust/<name>-<version>/; a crate that ships none gets the full standard text
of each SPDX licence its manifest declares (data/licences/<SPDX>.txt, under <out>/standard). Adds the crates to
<out>/licences_index.json (kind "rust") and writes <summary> (results/T2/logs/crates.json).
Usage: python tools/packaging/collect_crate_licences.py <cargo_metadata.json> <out_dir> <summary.json>
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIC = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE|COPYRIGHT|UNLICENSE)", re.I)
STD = ROOT / "data" / "licences"


def linked(meta: dict) -> list[dict]:
    pkgs = {p["id"]: p for p in meta["packages"]}
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}
    root = meta["resolve"].get("root") or next(p["id"] for p in meta["packages"] if p["name"] == "rocketstudio")
    seen, todo = set(), [root]
    while todo:
        i = todo.pop()
        if i in seen:
            continue
        seen.add(i)
        for d in nodes[i].get("deps") or []:
            kinds = [k.get("kind") for k in d.get("dep_kinds") or [{"kind": None}]]
            if any(k is None for k in kinds):
                todo.append(d["pkg"])
    return [pkgs[i] for i in sorted(seen) if i != root]


def spdx_ids(expr: str) -> list[str]:
    return sorted({t for t in re.split(r"[\s()/]+|\bOR\b|\bAND\b|\bWITH\b", expr or "") if t and t not in ("OR", "AND", "WITH")})


def main(meta_path: Path, out: Path, summary_path: Path) -> int:
    meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
    rows, missing = [], []
    rust = out / "rust"
    if rust.exists():
        shutil.rmtree(rust)
    for p in linked(meta):
        src = Path(p["manifest_path"]).parent
        tag = f"{p['name']}-{p['version']}"
        files = []
        for f in sorted(src.iterdir()) if src.is_dir() else []:
            if f.is_file() and LIC.match(f.name):
                dst = rust / tag / f.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                files.append(f"rust/{tag}/{f.name}")
        std = []
        if not files:
            for sid in spdx_ids(p.get("license") or ""):
                if (STD / f"{sid}.txt").is_file():
                    std.append(f"standard/{sid}.txt")
            if not std:
                missing.append(tag)
        rows.append({"name": p["name"], "version": p["version"], "kind": "rust", "licence": p.get("license") or "not declared",
                     "files": files + std, "standard_only": bool(std and not files), "family": "Tauri and its Rust dependencies"})
    idx_p = out / "licences_index.json"
    idx = json.loads(idx_p.read_text(encoding="utf-8")) if idx_p.is_file() else {"entries": []}
    idx["entries"] = [e for e in idx.get("entries") or [] if e.get("kind") != "rust"] + rows
    idx_p.parent.mkdir(parents=True, exist_ok=True)
    idx_p.write_text(json.dumps(idx, indent=1) + "\n", encoding="utf-8")
    summary = {"crates": [{k: r[k] for k in ("name", "version", "licence", "files", "standard_only")} for r in rows], "without_text": missing,
               "count": len(rows)}
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print(f"{len(rows)} crates linked into the shell; without any licence text: {missing or 'none'}")
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])))
