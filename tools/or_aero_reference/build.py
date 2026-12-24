"""Build tools/or_aero_reference/dist/or_aero_reference.jar (dev-only, GPL-3.0-or-later; PLAN 3 F3; T12).

Compiles src/*.java against an OpenRocket 24.12 jar with `javac -proc:none --release 17` (no
annotation processors: compiling runs none of OpenRocket's code) and packs the classes into a jar
with fixed timestamps, so the same source gives the same bytes. Writes dist/manifest.json with the
SHA-256 of each source (LF-normalised) and of the jar; verify_T12 R1 checks they still match.

The laptop's OpenRocket ships a Java runtime without javac, so the jar is committed and the laptop
only runs it.

Usage:  python tools/or_aero_reference/build.py <OpenRocket-24.12.jar>
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DIST = HERE / "dist"
FIXED = (2026, 11, 15, 0, 0, 0)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not Path(argv[1]).is_file():
        print("usage: build.py <OpenRocket-24.12.jar>")
        return 2
    srcs = sorted((HERE / "src").glob("*.java"))
    with tempfile.TemporaryDirectory() as td:
        p = subprocess.run(["javac", "-proc:none", "--release", "17", "-encoding", "UTF-8", "-cp", argv[1], "-d", td,
                            *map(str, srcs)], capture_output=True, text=True)
        if p.returncode != 0:
            print(p.stdout, p.stderr)
            return 1
        DIST.mkdir(exist_ok=True)
        jar = DIST / "or_aero_reference.jar"
        with zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as z:
            man = zipfile.ZipInfo("META-INF/MANIFEST.MF", FIXED)
            z.writestr(man, "Manifest-Version: 1.0\r\nCreated-By: tools/or_aero_reference/build.py\r\n\r\n")
            for f in sorted(Path(td).rglob("*.class")):
                zi = zipfile.ZipInfo(f.relative_to(td).as_posix(), FIXED)
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, f.read_bytes())
    m = {"jar": "tools/or_aero_reference/dist/or_aero_reference.jar", "jar_sha256": hashlib.sha256(jar.read_bytes()).hexdigest(),
         "sources": {s.relative_to(ROOT).as_posix(): hashlib.sha256(s.read_bytes().replace(b"\r\n", b"\n")).hexdigest() for s in srcs},
         "javac": subprocess.run(["javac", "-version"], capture_output=True, text=True).stdout.strip() or "javac",
         "release": 17, "compiled_against": "OpenRocket-24.12.jar (release asset of github.com/openrocket/openrocket, release-24.12)",
         "licence": "GPL-3.0-or-later (calls OpenRocket's API); dev-only, never shipped"}
    (DIST / "manifest.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(m, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
