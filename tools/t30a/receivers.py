"""Three receivers that share no code with the app (verify_T30a C1, C2, J2):

  own        reads the text lines as docs/flight_computer_bench.md describes them, with its own check values
  compiled   the example of the Format tab, built with this machine's C++ compiler; reads the same bytes and prints what it understood
  pymavlink  the MAVLink project's own Python code (a development tool; not in the app). It may live in a venv of its own: $ROCKET_PYMAVLINK names its Python

Each takes the bytes as they arrived at the far end and gives one dict per line or message, with the names of the header line and the values as sent."""

from __future__ import annotations

import binascii
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SEP = {"comma": ",", "semicolon": ";", "tab": "\t", "space": " "}


def own(data: bytes, fmt: dict, names: list[str]) -> tuple[list[dict], int]:
    """(lines, how many were not readable). `fmt`: separator, prefix, check."""
    out, bad = [], 0
    for raw in data.replace(b"\r\n", b"\n").split(b"\n")[:-1]:
        if raw[:1] == b"#":
            continue
        try:
            body = raw
            if fmt["check"] != "none":
                body, given = raw[:raw.rindex(b"*")], raw[raw.rindex(b"*") + 1:].decode()
                part = body[1:] if body[:1] == b"$" else body
                if fmt["check"] == "xor":
                    x = 0
                    for b in part:
                        x ^= b
                    want = "%02X" % x
                else:
                    want = "%04X" % binascii.crc_hqx(part, 0xFFFF)                  # the standard library's CRC-CCITT with 0xFFFF before
                if want != given:
                    raise ValueError("check value")
            cells = body.decode("ascii").split(SEP[fmt["separator"]])
            if fmt["prefix"]:
                if cells.pop(0) != fmt["prefix"]:
                    raise ValueError("start")
            if len(cells) != len(names):
                raise ValueError("cells")
            out.append({k: float(c) for k, c in zip(names, cells) if c not in ("", "nan")})
        except (ValueError, UnicodeDecodeError):
            bad += 1
    return out, bad


MAIN = r'''
#include <stdio.h>
int main() {
  static char buffer[4096];
  long good = 0, bad = 0;
  while (fgets(buffer, sizeof buffer, stdin)) {
    if (buffer[0] == '#') continue;
    BenchLine now;
    double *f = (double *)&now;
    const size_t n = sizeof now / sizeof(double);
    for (size_t i = 0; i < n; i++) f[i] = strtod("nan", 0);
    if (!benchRead(buffer, &now)) { bad++; continue; }
    good++;
    for (size_t i = 0; i < n; i++) printf(i ? " %.17g" : "%.17g", f[i]);
    printf("\n");
  }
  fprintf(stderr, "%ld %ld\n", good, bad);
}
'''


def compiler() -> str | None:
    import shutil
    return next((c for c in (os.environ.get("CXX"), "g++", "clang++", "c++") if c and shutil.which(c)), None)


def compiled(data: bytes, source: str, names: list[str]) -> tuple[list[dict], int]:
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "receiver.cpp", Path(tmp) / ("receiver.exe" if os.name == "nt" else "receiver")
        src.write_text(source + MAIN, encoding="utf-8")
        subprocess.run([compiler() or "g++", "-std=c++11", "-Wall", "-Wextra", "-Werror", "-O1", "-o", str(exe), str(src)], check=True, capture_output=True, text=True, timeout=120)
        if os.name == "nt":
            data = data.replace(b"\r\n", b"\n")
        r = subprocess.run([str(exe)], input=data, capture_output=True, timeout=120, check=True)
    rows = [{k: float(x) for k, x in zip(names, line.split()) if x.strip("-") != "nan"} for line in r.stdout.decode().splitlines()]
    return rows, int(r.stderr.split()[1])


READ = r'''
import json, sys, struct
from pymavlink.dialects.v20 import common as m
mav = m.MAVLink(None)
mav.robust_parsing = True
out, bad = [], 0
for x in mav.parse_buffer(sys.stdin.buffer.read()) or []:
    if x.get_type() == "BAD_DATA":
        bad += 1
        continue
    d = x.to_dict()
    d["seq"], d["system"], d["component"] = x.get_seq(), x.get_srcSystem(), x.get_srcComponent()
    out.append({k: (v if isinstance(v, (int, str)) or v == v else None) for k, v in d.items() if isinstance(v, (int, float, str))})
json.dump({"messages": out, "bad": bad}, sys.stdout)
'''


def pymavlink(data: bytes) -> tuple[list[dict], int]:
    r = subprocess.run([os.environ.get("ROCKET_PYMAVLINK") or sys.executable, "-I", "-c", READ], input=data, capture_output=True, timeout=300)
    if r.returncode:
        raise RuntimeError(f"pymavlink could not read the stream: {r.stderr.decode(errors='replace')[-300:]}")
    d = json.loads(r.stdout)
    return d["messages"], d["bad"]
