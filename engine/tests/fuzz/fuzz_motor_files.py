"""QA-02 fuzzer for the motor-library importers (T10): .eng read leniently (files from other programs
and ThrustCurve.org), .rse, and ThrustCurve download items (JSON with a Base64 file). Used by
test_motors_files.py (a few hundred inputs per kind) and by tools/run_T10.py (>= 1,000 per kind,
verify_T10 F1).

Seeds: generated fixture motors (rocketstudio.net.fixture, not ThrustCurve data), the shipped generic
motors, and hand-made edge files (multi-motor, a point at t = 0, a missing final zero, inline
comments). Mutations as in fuzz_importers.py plus XML attacks (entity bombs, DTDs, deep nesting) and
JSON/Base64 damage for the download items. Outcome per input: accepted, typed error (MotorFileError),
other exception (a crash), or over the time limit.
"""

from __future__ import annotations

import base64
import json
import random
import time
from pathlib import Path
from typing import Callable

from fuzz_importers import TIME_LIMIT_S, mutate as mutate_text
from rocketstudio.io.errors import MotorFileError
from rocketstudio.motors import library, thrustcurve
from rocketstudio.net import fixture

ROOT = Path(__file__).resolve().parents[3]
EDGE_ENG = [
    b"; two motors\nA8 18 70 3-5 0.0033 0.0161 FX\n 0.0 0.0\n 0.1 10\n 0.5 4 ; inline\n 0.7 0\nB6 18 70 0-4 0.006 0.02 FX\n 0.05 12\n 0.8 0\n",
    b"C6 18 70 P 0.012 0.024 FX\n 0 14\n 0.2 6\n 1.6 5\n",
    b"D12 24 70 3-5-7 0.021 0.042 FX\n 0.1 25\n 0.1 20\n 0.5 0\n 1.2 10\n 1.6 0\n",
]


def seeds() -> dict[str, list[bytes]]:
    ms = fixture.make_motors(seed=11, n=12)
    eng = [fixture.eng_text(m, m["_files"][0]["points"]).encode() for m in ms[:6]] + EDGE_ENG
    for p in sorted((ROOT / "data/motors/generic").glob("*.eng")):
        eng.append(p.read_bytes())
    rse = [fixture.rse_text(m, m["_files"][0]["points"]).encode() for m in ms[:6]]
    for p in sorted((ROOT / "data/motors/generic").glob("*.rse")):
        rse.append(p.read_bytes())
    tc = []
    tr = fixture.FixtureTransport(seed=11, motors=12)
    st, _, raw, _ = tr.request("POST", "https://www.thrustcurve.org/api/v1/download.json", {},
                               json.dumps({"motorIds": [m["motorId"] for m in tr.motors[:6]], "data": "both"}).encode(), 5, 10**7)
    for item in json.loads(raw)["results"]:
        tc.append(json.dumps(item).encode())
    return {"eng": eng, "rse": rse, "tc": tc}


XML_ATTACKS = [
    b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><engine-database>&b;</engine-database>',
    b'<!DOCTYPE x SYSTEM "file:///etc/passwd"><engine-database/>',
    b"<engine-database>" + b"<x>" * 5000 + b"</x>" * 5000 + b"</engine-database>",
    b'<engine-database><engine-list><engine code="X" dia="1e400" len="nan"><data><eng-data t="inf" f="-1"/></data></engine></engine-list></engine-database>',
    b"<engine-database><engine-list>" + b'<engine code="X" dia="18" len="70"><data><eng-data t="0.1" f="1"/><eng-data t="0.2" f="0"/></data></engine>' * 80
    + b"</engine-list></engine-database>",
]


def mutate(data: bytes, rng: random.Random, kind: str) -> bytes:
    if kind == "rse" and rng.random() < 0.08:
        return rng.choice(XML_ATTACKS)
    if kind == "tc":
        return _mutate_item(data, rng)
    return mutate_text(data, rng, "eng" if kind == "eng" else "dxf")


def _mutate_item(data: bytes, rng: random.Random) -> bytes:
    op = rng.randrange(9)
    if op <= 2:
        return mutate_text(data, rng, "eng")                       # raw JSON damage
    try:
        item = json.loads(data)
    except ValueError:
        return data
    if op == 3 and item.get("data"):                                 # damage the file inside the Base64
        f = base64.b64decode(item["data"])
        item["data"] = base64.b64encode(mutate_text(f, rng, "eng")).decode()
    elif op == 4:                                                    # break the Base64
        s = item.get("data") or ""
        i = rng.randrange(len(s) + 1)
        item["data"] = s[:i] + rng.choice(["*", "=", "é", "", "===="]) + s[i:]
    elif op == 5:                                                    # wrong types
        k = rng.choice(["format", "license", "source", "data", "samples", "simfileId", "motorId"])
        item[k] = rng.choice([None, 5, [], {}, "x" * 300, True, -1.5])
    elif op == 6:                                                    # damage the samples
        item["samples"] = rng.choice([[{"time": "x", "thrust": 1}], [{"time": 1}], [{"time": 2, "thrust": 1}, {"time": 1, "thrust": 1}],
                                      "nope", [None], [{"time": float("1e308"), "thrust": 1e308}] * 3])
    elif op == 7:                                                    # unknown format
        item["format"] = rng.choice(["CSV", "RASP ", "rasp", "RockSim2", ""])
    else:                                                            # an RSE file declared RASP and the other way round
        item["format"] = "RockSim" if item.get("format") == "RASP" else "RASP"
    return json.dumps(item).encode()


def read_tc(data: bytes):
    """A download item as the download job takes it: JSON, decode, parse leniently, ThrustCurve's
    own points integrated (never raises anything but MotorFileError)."""
    try:
        item = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise MotorFileError("TC_BAD_JSON", "the download result is not JSON") from None
    fmt, raw = thrustcurve.decode_item(item)
    motors = library.parse_file(raw, fmt)
    thrustcurve.samples_impulse(item.get("samples"))
    return [library.make_record(m, key="k", origin="thrustcurve", file=None, licence=thrustcurve.licence_class(item),
                                source={"kind": "thrustcurve"}) for m in motors]


def readers() -> dict[str, Callable[[bytes], object]]:
    def rd_eng(b: bytes):
        return [library.make_record(m, key="k", origin="user", file=None, licence="own", source={})
                for m in library.parse_file(b, "RASP")]

    def rd_rse(b: bytes):
        return [library.make_record(m, key="k", origin="user", file=None, licence="own", source={})
                for m in library.parse_file(b, "RockSim")]
    return {"eng": rd_eng, "rse": rd_rse, "tc": read_tc}


def run(kind: str, n: int, seed: int = 10, time_limit: float = TIME_LIMIT_S) -> dict:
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


def library_import(folder: Path, n: int = 250, seed: int = 12) -> dict:
    """Import n mutated files in one job into a fresh library: no crash, and the index afterwards
    holds exactly the files that parsed (consistent)."""
    rng = random.Random(seed)
    sd = seeds()
    items = []
    for k in range(n):
        kind = rng.choice(["eng", "rse"])
        items.append({"name": f"m{k}.{kind}", "data": mutate(rng.choice(sd[kind]), rng, kind)})
    lib = library.Library(folder)
    crashed = 0
    try:
        res = lib.import_files(items)
    except Exception as exc:  # noqa: BLE001
        crashed, res = 1, {"error": f"{type(exc).__name__}: {exc}"}
    recs = lib.stored()
    udir = Path(folder) / "motors" / "user"
    stored = sorted(p for p in udir.rglob("*") if p.is_file()) if udir.is_dir() else []
    files_in_index = {r["file"]["stored"] for r in recs}
    consistent = (not crashed and files_in_index == {p.relative_to(udir).as_posix() for p in stored} and len(recs) == res.get("added")
                  and lib.staging_left() == 0)
    return {"inputs": n, "crashed": crashed, "added": res.get("added"), "errors": res.get("error_count"),
            "index_consistent": bool(consistent)}

