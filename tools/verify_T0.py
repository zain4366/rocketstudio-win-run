"""verify_T0: repository bootstrap checks (PLAN 11.0 rule 4, T0 "Checks first").

Standard library only, so it runs on the laptop's base Python (D:\\flex) before
the venv exists, and in the cloud workspace.

Checks
  C1  every path in PLAN section 9 exists (directories are represented by a README.md)
  C2  docs/licences.md: the "Licence" column of every table has no "unknown" and no empty cell
  C3  engine/requirements.txt: every active line is pinned "name==version";
      cea (since T1) and rocketpy (since T3) are pinned exactly.
      (T0 required both as TODO; T1 and T3 each changed their package from "must be TODO" to
      "must be pinned", a stricter condition, recorded in STATUS.md 2026-11-06.)
  C4  shared/constants.json parses, has APP_NAME, and the APP_NAME string is not
      written as a literal in any code/config file outside shared/constants.json.
      Scope: code and config files (.py .ps1 .ts .tsx .js .mjs .rs .json .toml .yaml
      .yml .html .css .wgsl). Markdown/docs are prose about the project and are
      excluded. The lower-case package/codename `rocketstudio` is allowed (PLAN 4.5).

Exit code 0 and a final line "verify_T0: PASS" when all checks pass; 1 otherwise.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# PLAN section 9 repository layout, expanded to concrete files.
REQUIRED = [
    "PLAN.md", "STATUS.md", "UI_SPEC.md", "KICKOFF.md",
    "CHANGELOG.md", "LICENSE", "NOTICE.md",
    "docs/adr/ADR-001-licence.md",
    "docs/adr/ADR-002-thermochemistry.md",
    "docs/adr/ADR-003-offline.md",
    "docs/adr/ADR-004-platform.md",
    "docs/adr/ADR-005-name-process.md",
    "docs/licences.md",
    "docs/name_shortlist.md",
    "docs/screenshot_audit.md",
    "engine/README.md",
    "engine/requirements.txt",
    *[f"engine/rocketstudio/{m}/README.md" for m in (
        "core", "units", "net", "thermo", "propellants", "solid", "hybrid",
        "liquid", "nozzle", "motors", "design", "aero", "recovery",
        "structures", "flight", "mc", "opt", "cfd_host", "reports", "io",
        "api", "cli")],
    "engine/tests/unit/README.md",
    "engine/tests/golden/README.md",
    "engine/tests/fuzz/README.md",
    "app/src-tauri/README.md",
    "app/ui/README.md",
    "app/ui/gpu/README.md",
    "data/README.md",
    "data/propellants/README.md",
    "data/materials.json",
    "data/regression_laws.json",
    "data/rules/cert_rules.json",
    "validation/cases/README.md",
    "examples/README.md",
    "shared/constants.json",
    "tools/setup_env.ps1",
    "tools/offline_check.ps1",
    "tools/verify_all.ps1",
    "tools/verify_T0.ps1",
    "tools/contrast_check.py",
    "tools/or_reference/README.md",
    "results/T0/metrics.json",
    "results/T0/summary.md",
]

CODE_SUFFIXES = {".py", ".ps1", ".ts", ".tsx", ".js", ".mjs", ".rs", ".json",
                 ".toml", ".yaml", ".yml", ".html", ".css", ".wgsl"}
SKIP_DIRS = {".git", "node_modules", "target", "dist", "build", "__pycache__",
             ".venv", "venv"}
TODO_PKGS = ()                   # none left (T0 had cea, rocketpy)
PINNED_PKGS = ("cea", "rocketpy")   # must be pinned exactly
PIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*(\[[A-Za-z0-9,._\-]+\])?==[0-9][^\s;#]*(\s*;.*)?$")


def check_c1() -> tuple[bool, str]:
    missing = [p for p in REQUIRED if not (ROOT / p).is_file()]
    if missing:
        return False, f"{len(missing)} missing: " + ", ".join(missing)
    return True, f"{len(REQUIRED)} required files present"


def _licence_cells(text: str) -> list[tuple[int, str]]:
    """Return (line number, cell) for the 'Licence' column of every markdown table."""
    cells: list[tuple[int, str]] = []
    col = None
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s.startswith("|"):
            col = None
            continue
        parts = [c.strip() for c in s.strip("|").split("|")]
        if col is None:
            hdr = [p.lower() for p in parts]
            idx = [i for i, h in enumerate(hdr) if h.startswith("licence") or h.startswith("license")]
            col = idx[0] if idx else -1
            continue
        if col < 0 or set(s.replace("|", "").strip()) <= set("-: "):
            continue
        cells.append((n, parts[col] if col < len(parts) else ""))
    return cells


def check_c2() -> tuple[bool, str]:
    p = ROOT / "docs/licences.md"
    if not p.is_file():
        return False, "docs/licences.md missing"
    cells = _licence_cells(p.read_text(encoding="utf-8"))
    if not cells:
        return False, "no table with a Licence column found"
    bad = [f"line {n}: '{c}'" for n, c in cells if not c or "unknown" in c.lower()]
    if bad:
        return False, "bad licence cells: " + "; ".join(bad)
    return True, f"{len(cells)} licence cells, none unknown/empty"


def check_c3() -> tuple[bool, str]:
    p = ROOT / "engine/requirements.txt"
    if not p.is_file():
        return False, "engine/requirements.txt missing"
    unpinned, seen_todo, seen_pinned = [], set(), set()
    for n, raw in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            low = line.lower()
            for pkg in TODO_PKGS:
                if re.search(rf"\b{pkg}\b", low) and "todo" in low:
                    seen_todo.add(pkg)
            continue
        name = re.split(r"[=<>!~\[;\s]", line, maxsplit=1)[0].lower()
        if name in TODO_PKGS:
            unpinned.append(f"line {n}: {name} must stay a TODO comment")
        elif not PIN_RE.match(line):
            unpinned.append(f"line {n}: '{line}'")
        else:
            seen_pinned.add(name)
    missing_todo = [p for p in TODO_PKGS if p not in seen_todo]
    missing_pin = [p for p in PINNED_PKGS if p not in seen_pinned]
    if unpinned or missing_todo or missing_pin:
        msg = "; ".join(unpinned)
        if missing_todo:
            msg += ("; " if msg else "") + "missing TODO for " + ", ".join(missing_todo)
        if missing_pin:
            msg += ("; " if msg else "") + "not pinned: " + ", ".join(missing_pin)
        return False, msg
    return True, "all active lines pinned (cea and rocketpy included)"


def check_c4() -> tuple[bool, str]:
    p = ROOT / "shared/constants.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 - report any parse failure
        return False, f"constants.json does not parse: {e}"
    name = data.get("APP_NAME")
    if not isinstance(name, str) or not name:
        return False, "APP_NAME missing or empty"
    hits = []
    for f in ROOT.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in CODE_SUFFIXES:
            continue
        rel = f.relative_to(ROOT)
        if set(rel.parts) & SKIP_DIRS or rel.as_posix() == "shared/constants.json":
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if name in line:
                hits.append(f"{rel.as_posix()}:{n}")
    if hits:
        return False, f"APP_NAME literal '{name}' found in: " + ", ".join(hits)
    return True, f"constants.json parses; APP_NAME used as literal nowhere else"


def main() -> int:
    checks = [
        ("C1 layout (PLAN 9)", check_c1),
        ("C2 licences.md has no unknown licence", check_c2),
        ("C3 requirements pinned", check_c3),
        ("C4 constants.json / APP_NAME literal", check_c4),
    ]
    ok_all = True
    for label, fn in checks:
        ok, msg = fn()
        ok_all &= ok
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}")
    print(f"verify_T0: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
