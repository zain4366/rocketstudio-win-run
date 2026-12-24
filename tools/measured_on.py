"""Where a result was measured, and whether it counts for the check scripts (verify_T<n>).

The laptop is the reference computer (PLAN 11.0 rule 3). For T20 to T23, and for the earlier tasks their final checks repeat, a result
from one of GitHub's own Windows machines counts as well (owner's decision 2026-12-24, ADR-020 decision 20). Such a result keeps its own
label, never the laptop's, and names the run and the machine that made it. Limits are the same for both. A result from Linux, from an
unnamed run or with any other label is still a dry run.

Usage on a GitHub Windows machine, after a measurement and before its report: python tools/measured_on.py <result files or folders>
"""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from pathlib import Path

# the laptop's label -> the label of the same measurement on GitHub's Windows machines
GITHUB = {"laptop": "github-windows", "laptop-cea": "github-windows-cea", "laptop-openmotor": "github-windows-openmotor",
          "laptop-online": "github-windows-online", "webview2": "github-windows-webview2"}


def counts(doc, label: str) -> bool:
    """True if a result is from the laptop (label) or the same measurement from a named run on GitHub's Windows machines."""
    if not isinstance(doc, dict):
        return False
    if doc.get("source") == label:
        return True
    ci = doc.get("ci") if isinstance(doc.get("ci"), dict) else {}
    return (label in GITHUB and doc.get("source") == GITHUB[label] and str(ci.get("run_id") or "").isdigit()
            and str(ci.get("os") or "").startswith("Windows"))


def github_run() -> dict | None:
    """The run and the machine this is, or None anywhere but on a GitHub Windows machine."""
    e = os.environ
    if e.get("GITHUB_ACTIONS") != "true" or not str(e.get("GITHUB_RUN_ID") or "").isdigit() or platform.system() != "Windows":
        return None
    return {"run_id": e["GITHUB_RUN_ID"], "run_attempt": e.get("GITHUB_RUN_ATTEMPT"), "job": e.get("GITHUB_JOB"), "commit": e.get("GITHUB_SHA"),
            "image": e.get("ImageOS"), "image_version": e.get("ImageVersion"), "os": platform.platform(), "processor": e.get("PROCESSOR_IDENTIFIER"),
            "cpus": os.cpu_count(), "maths_code_path": e.get("OPENBLAS_CORETYPE") or "chosen by the libraries"}


def stamp(paths: list[Path], run: dict, since: float = 0.0) -> list[Path]:
    """Name the run in every result file that has none yet. A result that carries a laptop label stops the stamping: it isn't one."""
    done = []
    files = [f for p in paths for f in (sorted(p.rglob("*.json")) if p.is_dir() else [p])]
    for f in files:
        if f.stat().st_mtime < since:
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8-sig"))
        except ValueError:
            continue
        if not isinstance(doc, dict) or "ci" in doc:
            continue
        if doc.get("source") in GITHUB:
            raise SystemExit(f"measured_on: {f} says {doc['source']!r}, but this is a GitHub machine")
        doc["ci"] = run
        f.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        done.append(f)
    return done


def main() -> int:
    run = github_run()
    if run is None:
        print("measured_on: not a GitHub Windows machine; nothing is labelled")
        return 2
    since = float(os.environ.get("ROCKET_MEASURED_SINCE") or 0.0)
    done = stamp([Path(a) for a in sys.argv[1:]], run, since)
    print(f"measured_on: {len(done)} results name run {run['run_id']} ({time.strftime('%Y-%m-%d %H:%M:%S')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
