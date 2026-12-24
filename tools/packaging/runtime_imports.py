"""Every third-party library the engine imports at run time (T18 I2; T17 laptop run 1 shipped a sidecar without reportlab).

A static scan of engine/rocketstudio (lazy imports inside functions included): the top-level names of every `import x` and
`from x import ...` that is neither the standard library nor rocketstudio itself. The probe (probe_imports.py) imports each of
them, and the sidecar spec stops the build when one is missing from the probe's module list (check()).
Usage: python tools/packaging/runtime_imports.py [probe_modules.json]   (prints the list; with a probe file, exit 1 if one is missing)
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def scan(root: Path = ROOT) -> list[str]:
    std = set(sys.stdlib_module_names)
    out: set[str] = set()
    for f in sorted((root / "engine" / "rocketstudio").rglob("*.py")):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for n in ast.walk(tree):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                    ([n.module] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else [])
            for nm in names:
                top = nm.split(".")[0]
                if top not in std and top != "rocketstudio":
                    out.add(top)
    return sorted(out)


def check(probe_modules: list[str], root: Path = ROOT) -> dict:
    have = {m.split(".")[0] for m in probe_modules}
    want = scan(root)
    return {"checked": True, "runtime_imports": want, "missing": [m for m in want if m not in have]}


if __name__ == "__main__":
    if len(sys.argv) > 1:
        r = check(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["modules"])
        print(json.dumps(r))
        sys.exit(1 if r["missing"] else 0)
    print(" ".join(scan()))
