"""T23 L2: the real altimeter files saved again the ways a spreadsheet program does it, made here without the importer's own code.

variant(row, raw, name) -> bytes, name in verify_T23.VARIANTS:
  semicolon                 cells apart at ';', decimal points
  decimal_comma             cells apart at ',', decimal commas, so every cell with a comma stands in quotes
  semicolon_decimal_comma   cells apart at ';', decimal commas
  no_header                 the original without any line before the data
by_hand(row, name) -> the column mapping a person would choose where nothing in the file says what the columns are."""

from __future__ import annotations

import re

FORM = {"rrc3-carl2": (";", ","), "eggtimer-euler": (";", ".")}                          # every other file: ',' and '.'
HEAD = {"perfectflite-slcf": 17}                                                        # lines before the data; every other file: 1
NUMBER = re.compile(r"[+-]?\d*[.,]?\d+([eE][+-]?\d+)?")
MANUAL = {
    "cats-camoes": [{"index": 0, "quantity": "time", "unit": "s"}, {"index": 1, "quantity": "height_m", "unit": "m"},
                    {"index": 2, "quantity": "accel_axial_m_s2", "unit": "m/s²"}],
    "raven-ndrt": [{"index": 0, "quantity": "time", "unit": "s"}, {"index": 3, "quantity": "time", "unit": "s"},
                   {"index": 1, "quantity": "accel_axial_m_s2", "unit": "g", "time": 0}, {"index": 4, "quantity": "height_m", "unit": "ft", "time": 3}],
}


def variant(row: dict, raw: bytes, name: str) -> bytes:
    delim, dec = FORM.get(row["id"], (",", "."))
    lines, head = raw.decode("latin-1").splitlines(), HEAD.get(row["id"], 1)
    if name == "no_header":
        return "\r\n".join(lines[head:]).encode("latin-1")
    d2, c2 = {"semicolon": (";", "."), "decimal_comma": (",", ","), "semicolon_decimal_comma": (";", ",")}[name]
    out = []
    for ln in lines:
        cells = []
        for c in ln.split(delim):
            if NUMBER.fullmatch(c.strip()):
                c = c.replace(dec, c2)
            cells.append(f'"{c}"' if d2 in c else c)
        out.append(d2.join(cells))
    return "\r\n".join(out).encode("latin-1")


def by_hand(row: dict) -> dict | None:
    cols = MANUAL.get(row["id"])
    return {"columns": cols, "maker": row["maker"]} if cols else None
