"""QA-02 fuzzer for the motor-file importers (.eng, .ric, DXF). Used by test_fuzz_importers.py
(a few hundred inputs per importer) and by tools/run_T8.py (>= 2000 per importer, verify_T8 Q1).

Each input is a valid seed file mutated by one to three of: byte flips, truncation, line deletion,
line duplication, line swap, number replacement (NaN, inf, huge, negative, empty, text), random
bytes inserted, whole-file random bytes, deep nesting and alias bombs (YAML), very long lines.
Outcome per input: accepted (read without error), typed error (the importer's MotorFileError),
other exception (a crash: QA-02 failure), or over the time limit.
"""

from __future__ import annotations

import os
import random
import re
import tempfile
import time
from pathlib import Path
from typing import Callable

from rocketstudio.io import dxf_min, eng
from rocketstudio.solid import ric
from rocketstudio.io.errors import MotorFileError

DATA = Path(__file__).resolve().parents[1] / "data"
TIME_LIMIT_S = 2.0
NUM = re.compile(rb"-?\d+(\.\d+)?([eE][-+]?\d+)?")
REPLACEMENTS = [b"nan", b"inf", b"-inf", b"1e308", b"-1", b"0", b"", b"x", b"1e-320", b"99999999999999999999", b"0.0.0"]


def seeds() -> dict[str, list[bytes]]:
    ric_files = sorted((DATA / "ric").glob("*.ric"))
    e1 = eng.write({"designation": "K500", "diameter_m": 0.054, "length_m": 0.3, "propellant_mass_kg": 0.9, "total_mass_kg": 1.6,
                    "manufacturer": "Test", "points": [[0.01, 300.0], [0.2, 520.0], [1.5, 480.0], [1.8, 0.0]], "comments": ["seed"]})
    e2 = e1 + eng.write({"designation": "J300", "diameter_m": 0.038, "length_m": 0.25, "propellant_mass_kg": 0.5, "total_mass_kg": 0.9,
                         "manufacturer": "Test", "points": [[0.05, 350.0], [1.2, 250.0], [1.4, 0.0]]})
    d1 = dxf_min.write([("circle", 0.0, 0.0, 0.01, "PORT"), ("polyline", [[0, 0], [0.01, 0], [0.01, 0.01]], True, "PORT"),
                        ("line", 0, 0, 0.01, 0.01, "X")])
    d2 = ("0\nSECTION\n2\nENTITIES\n0\nLWPOLYLINE\n8\nPORT\n90\n4\n70\n1\n10\n-5\n20\n-5\n42\n0.4\n10\n5\n20\n-5\n10\n5\n20\n5\n"
          "10\n-5\n20\n5\n0\nARC\n8\n0\n10\n0\n20\n0\n40\n3\n50\n0\n51\n180\n0\nLINE\n8\n0\n10\n-3\n20\n0\n11\n3\n21\n0\n0\nENDSEC\n0\nEOF\n")
    return {"eng": [e1.encode(), e2.encode()], "ric": [p.read_bytes() for p in ric_files],
            "dxf": [d1.encode(), d2.encode()]}


def mutate(data: bytes, rng: random.Random, kind: str) -> bytes:
    for _ in range(rng.randint(1, 3)):
        op = rng.randrange(12)
        lines = data.split(b"\n")
        if op == 0 and data:                                       # byte flips
            b = bytearray(data)
            for _ in range(rng.randint(1, 8)):
                b[rng.randrange(len(b))] = rng.randrange(256)
            data = bytes(b)
        elif op == 1 and data:                                     # truncate
            data = data[:rng.randrange(len(data))]
        elif op == 2 and len(lines) > 1:                           # delete a line
            del lines[rng.randrange(len(lines))]
            data = b"\n".join(lines)
        elif op == 3 and lines:                                    # duplicate a line
            i = rng.randrange(len(lines))
            lines.insert(i, lines[i])
            data = b"\n".join(lines)
        elif op == 4 and len(lines) > 1:                           # swap two lines
            i, j = rng.randrange(len(lines)), rng.randrange(len(lines))
            lines[i], lines[j] = lines[j], lines[i]
            data = b"\n".join(lines)
        elif op in (5, 6):                                         # replace numbers
            nums = list(NUM.finditer(data))
            if nums:
                m = rng.choice(nums)
                data = data[:m.start()] + rng.choice(REPLACEMENTS) + data[m.end():]
        elif op == 7:                                              # insert random bytes
            i = rng.randrange(len(data) + 1)
            data = data[:i] + bytes(rng.randrange(256) for _ in range(rng.randint(1, 40))) + data[i:]
        elif op == 8:                                              # random file
            data = bytes(rng.randrange(256) for _ in range(rng.randint(0, 400)))
        elif op == 9:                                              # very long line
            i = rng.randrange(len(data) + 1)
            data = data[:i] + b"9" * rng.randint(1000, 50000) + data[i:]
        elif op == 10 and kind == "ric":                           # YAML structure attacks
            data = rng.choice([b"a: &a [" + b"*a," * 50 + b"]\n" + data, b"[" * 3000 + b"]" * 3000,
                               data.replace(b"!!python/tuple", b"!!python/object/apply:os.getcwd"), b"data: !!set {a, b}\n",
                               b"data:\n  grains: " + b"[" * 200 + b"]" * 200 + b"\n"])
        elif op == 11 and kind == "dxf":                           # huge counts and codes
            data = data.replace(b"\n90\n4\n", b"\n90\n999999999\n").replace(b"\n0\nENDSEC", b"\n0\nVERTEX\n10\n1\n20\n1" * rng.randint(1, 50) + b"\n0\nENDSEC")
    return data


def readers() -> dict[str, Callable[[bytes], object]]:
    def read_dxf(b: bytes):
        doc = dxf_min.read(b)
        try:
            dxf_min.port_polygons(doc)
        except MotorFileError:
            pass
        return doc
    return {"eng": eng.read, "ric": ric.read, "dxf": read_dxf}


def run(kind: str, n: int, seed: int = 8, time_limit: float = TIME_LIMIT_S) -> dict:
    rng = random.Random(seed)
    base = seeds()[kind]
    read = readers()[kind]
    out = {"inputs": 0, "accepted": 0, "typed_errors": 0, "other_exceptions": 0, "timeouts": 0, "codes": {},
           "slowest_s": 0.0, "example": ""}
    for _ in range(n):
        data = mutate(rng.choice(base), rng, kind)
        t0 = time.perf_counter()
        try:
            read(data)
            out["accepted"] += 1
        except MotorFileError as exc:
            out["typed_errors"] += 1
            out["codes"][exc.code] = out["codes"].get(exc.code, 0) + 1
        except Exception as exc:  # noqa: BLE001 - this is what QA-02 looks for
            out["other_exceptions"] += 1
            if not out["example"]:
                out["example"] = f"{type(exc).__name__}: {str(exc)[:120]} | input {data[:80]!r}"
        dt = time.perf_counter() - t0
        out["slowest_s"] = max(out["slowest_s"], dt)
        out["timeouts"] += int(dt > time_limit)
        out["inputs"] += 1
    return out


YAML_PROBES = {
    "os.system": "data: !!python/object/apply:os.system ['echo x > {marker}']\n",
    "subprocess": "data: !!python/object/apply:subprocess.call [['touch', '{marker}']]\n",
    "object/new": "data: !!python/object/new:pathlib.Path ['{marker}']\n",
    "name": "data: !!python/name:os.remove\n",
    "module": "data: !!python/module:os\n",
    "builtins.open": "data: !!python/object/apply:builtins.open ['{marker}', 'w']\n",
    "custom tag": "data: !mytag {{x: 1}}\n",
}


def yaml_tag_probes() -> dict:
    """Every probe must be refused with a MotorFileError and leave no file behind."""
    out = {"probes": 0, "refused": 0, "side_effects": 0, "codes": {}}
    with tempfile.TemporaryDirectory() as td:
        marker = Path(td) / "marker"
        for name, text in YAML_PROBES.items():
            out["probes"] += 1
            try:
                ric.read(text.format(marker=marker.as_posix()))
            except MotorFileError as exc:
                out["refused"] += 1
                out["codes"][name] = exc.code
            except Exception as exc:  # noqa: BLE001
                out["codes"][name] = f"crash {type(exc).__name__}"
            if marker.exists() or os.path.exists("x"):
                out["side_effects"] += 1
    return out
