"""AER-04: external aerodynamic tables (RASAero II exports, wind-tunnel or CFD tables as CSV) for the flight.

`parse(data, name)` reads Cd against Mach (power off, and on when the file has it), CN_alpha against Mach and, when present,
the centre of pressure. Column names are matched tolerantly: RASAero II's own ("Mach", "Alpha", "CD Power-Off",
"CD Power-On", "CNalpha (0 to 4 deg) (per rad)", "CP (0 to 4 deg)"), this app's sweep CSV ("mach_1", "cd_1",
"cd_power_on_1", "cn_alpha_per_rad", "cp_m") and plain ones ("Mach, Cd"). With an angle-of-attack column the rows at the
angle nearest zero are used. A file that cannot be read raises AeroTableError naming the problem, the row and the column;
nothing is guessed or skipped.

`flight_curves(...)` turns the chosen curves into what the flight takes. Drag: the table itself. CN_alpha: the nose,
shoulders and boattails keep their slender-body values (Barrowman, independent of Mach) and the fins carry the rest, as a
factor on their own CN_alpha at each Mach number; so a lower imported CN_alpha moves the centre of pressure forward.
Outside the table the end values are held. An imported curve is an ESTIMATE (PLAN 8.6): the app cannot check its source.
"""

from __future__ import annotations

import csv
import io
import math
import re

import numpy as np

MAX_BYTES = 4_000_000
MAX_ROWS = 6000
MIN_ROWS = 2
MACH_MAX = 30.0
CD_MAX = 20.0
CNA_MAX = 200.0
FACTOR_POINTS_MAX = 240
FACTOR_MACH_MAX = 5.0                  # the built-in method's own upper end (barrowman)
IN = 0.0254


class AeroTableError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "file"):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def _key(head: str) -> str:
    return re.sub(r"[^a-z0-9%]+", " ", head.lower()).strip()


def _column(head: str) -> tuple[str, float] | None:
    """The quantity a column holds and its factor to our units, or None (the column is left out)."""
    k = _key(head)
    w = k.split()
    if not w:
        return None
    if w[0] in ("mach", "m", "ma") and not any(x in w for x in ("alpha", "cd", "cn")):
        return "mach", 1.0
    if w[0] in ("alpha", "aoa") or k.startswith("angle of attack"):
        return "alpha", (180.0 / math.pi if "rad" in w else 1.0)
    joined = k.replace(" ", "")
    if re.match(r"^(cnalpha|cna\b|cna[^a-z]|clalpha|cla\b)", joined) or k == "cna" or "normal force slope" in k:
        return "cna", (180.0 / math.pi if ("per deg" in k or w[-1] == "deg") else 1.0)
    if w[0] == "cp" or k.startswith("center of pressure") or k.startswith("centre of pressure"):
        if "%" in k or "percent" in w:
            return "cp_percent", 1.0
        unit = next((f for u, f in (("mm", 1e-3), ("cm", 1e-2), ("m", 1.0), ("ft", 0.3048), ("in", IN), ("inches", IN)) if u in w[1:]), None)
        return "cp", (unit if unit is not None else IN)                      # RASAero II prints inches and no unit
    if w[0] in ("cd", "cdrag") or k.startswith("drag coefficient"):
        rest = " ".join(w[1:])
        if any(x in rest for x in ("friction", "pressure", "base", "wave", "nose", "fin", "body")):
            return None
        if "on" in w or "poweron" in joined:
            return "cd_on", 1.0
        return ("cd_off", 1.0) if ("off" in w or "poweroff" in joined) else ("cd", 1.0)
    return None


def _number(cell: str, comma_decimal: bool) -> float:
    s = cell.strip()
    if comma_decimal and "," in s and "." not in s:
        s = s.replace(",", ".")
    v = float(s)
    if not math.isfinite(v):
        raise ValueError(cell)
    return v


def parse(data: bytes | str, name: str = "table") -> dict:
    """AER-04: {"name", "mach": [...], "cd_off", "cd_on", "cna_per_rad", "cp_m" or "cp_percent" (each a list or None), "rows",
    "alpha_deg", "columns": {quantity: the file's column name}, "notes"}."""
    from ..io.errors import MotorFileError, decode
    try:
        text = decode(data, "aero table", MAX_BYTES)
    except MotorFileError as exc:
        raise AeroTableError(exc.code, exc.message, exc.why, exc.fix) from None
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        raise AeroTableError("AERO_TABLE_EMPTY", f"{name}: the file is empty", "", "export the table again, with a header line and numbers")
    # the header is the first line with a Mach column; titles above it are passed over
    head_at, delim, cols = None, ",", []
    for i, ln in enumerate(lines[:40]):
        d = max((",", ";", "\t"), key=ln.count)
        got = [_column(c) for c in next(csv.reader([ln], delimiter=d))]
        if any(g and g[0] == "mach" for g in got):
            head_at, delim, cols = i, d, got
            break
    if head_at is None:
        raise AeroTableError("AERO_TABLE_NO_MACH", f"{name}: no Mach column", "the first line of the table names its columns, and one of "
                             "them must be the Mach number", "name the columns, for example: Mach, Cd, CNalpha")
    heads = next(csv.reader([lines[head_at]], delimiter=delim))
    where: dict[str, int] = {}
    for i, g in enumerate(cols):
        if g:                                           # RASAero II: "CP" at the row's alpha, then "CP (0 to 4 deg)": the latter
            if g[0] not in where or "0 to 4" in _key(heads[i]):
                where[g[0]] = i
    if "cd" in where and "cd_off" not in where:
        where["cd_off"] = where["cd"]
    where.pop("cd", None)
    if "cd_off" not in where and "cd_on" in where:
        where["cd_off"] = where["cd_on"]
    if "cd_off" not in where and "cna" not in where:
        raise AeroTableError("AERO_TABLE_NO_CURVE", f"{name}: no Cd and no CN_alpha column beside Mach",
                             "columns found: " + ", ".join(h.strip() for h in heads if h.strip()),
                             "name the drag column Cd (or CD Power-Off, CD Power-On) and the normal-force slope CNalpha")
    rows = []
    comma = delim == ";"
    rd = csv.reader(io.StringIO("\n".join(lines[head_at + 1:])), delimiter=delim)
    for n, row in enumerate(rd, start=1):
        if not any(c.strip() for c in row):
            continue
        rec = {}
        for q, i in where.items():
            try:
                rec[q] = _number(row[i], comma) * cols[i][1]
            except (ValueError, IndexError):
                cell = row[i].strip() if i < len(row) else ""
                raise AeroTableError("AERO_TABLE_NOT_A_NUMBER", f"{name}: row {n}, column {heads[i].strip()}: "
                                     + (f"{cell[:40]!r} is not a number" if cell else "the cell is empty"), "",
                                     "correct the cell or delete the row") from None
        rows.append((n, rec))
        if len(rows) > 4 * MAX_ROWS:
            raise AeroTableError("AERO_TABLE_TOO_LONG", f"{name}: more than {4 * MAX_ROWS} rows", "", "export fewer Mach numbers")
    notes = []
    alpha = None
    if "alpha" in where and rows:
        alpha = min((abs(r["alpha"]), r["alpha"]) for _, r in rows)[1]
        kept = [(n, r) for n, r in rows if r["alpha"] == alpha]
        if len(kept) < len(rows):
            notes.append(f"the rows at {alpha:g} deg angle of attack are used ({len(kept)} of {len(rows)})")
        rows = kept
    if len(rows) < MIN_ROWS:
        raise AeroTableError("AERO_TABLE_TOO_FEW_ROWS", f"{name}: {len(rows)} row{'' if len(rows) == 1 else 's'} of numbers",
                             "a curve against Mach needs at least two", "add rows at more Mach numbers")
    if len(rows) > MAX_ROWS:
        raise AeroTableError("AERO_TABLE_TOO_LONG", f"{name}: {len(rows)} Mach numbers (at most {MAX_ROWS})", "", "export fewer Mach numbers")
    lim = {"mach": (0.0, MACH_MAX, "Mach"), "cd_off": (0.0, CD_MAX, "Cd"), "cd_on": (0.0, CD_MAX, "Cd power on"),
           "cna": (0.0, CNA_MAX, "CN_alpha")}
    for n, r in rows:
        for q, (lo, hi, label) in lim.items():
            if q in r and not (lo <= r[q] <= hi and (q == "mach" or r[q] > 0.0)):
                raise AeroTableError("AERO_TABLE_RANGE", f"{name}: row {n}: {label} {r[q]:g} is outside "
                                     f"{'0' if q == 'mach' else 'above 0'} to {hi:g}", "", "check the column and its unit")
    rows.sort(key=lambda t: t[1]["mach"])
    for (n0, a), (n1, b) in zip(rows, rows[1:]):
        if a["mach"] == b["mach"]:
            raise AeroTableError("AERO_TABLE_DUPLICATE_MACH", f"{name}: rows {n0} and {n1} both give Mach {a['mach']:g}",
                                 "a curve has one value at each Mach number", "keep one of the rows")

    def col(q):
        return [r[q] for _, r in rows] if q in where else None
    out = {"name": str(name)[:120], "mach": col("mach"), "cd_off": col("cd_off"), "cd_on": col("cd_on"), "cna_per_rad": col("cna"),
           "cp_m": col("cp"), "cp_percent": col("cp_percent"), "rows": len(rows), "alpha_deg": alpha,
           "columns": {q: heads[i].strip() for q, i in where.items()}, "notes": notes}
    if out["cd_off"] and not out["cd_on"]:
        notes.append("one drag curve: it is used with the motor burning and after burnout")
    if out["cp_m"] or out["cp_percent"]:
        notes.append("the centre of pressure is shown beside ours; the flight keeps the built-in positions of each surface")
    return out


def has_curve(table: dict | None, curve: str) -> bool:
    """Whether the imported table holds 'cd' or 'cna'."""
    return bool(table and table.get({"cd": "cd_off", "cna": "cna_per_rad"}[curve]))


def fin_factor(model, table: dict) -> dict:
    """AER-04: the factor on the fins' CN_alpha at each Mach number that makes the rocket's total the imported one.
    {"mach", "factor", "body_cna", "warnings"}; no fins: no factor, with a warning."""
    from . import barrowman as bm
    mach = [m for m in table["mach"] if m <= FACTOR_MACH_MAX]
    if len(mach) > FACTOR_POINTS_MAX:
        idx = sorted({round(i * (len(mach) - 1) / (FACTOR_POINTS_MAX - 1)) for i in range(FACTOR_POINTS_MAX)})
        mach = [mach[i] for i in idx]
    if not mach:
        mach = [FACTOR_MACH_MAX]
    want = np.interp(mach, table["mach"], table["cna_per_rad"])
    fin_ids = {f.id for f in model.fins} | {f.id for f in model.tube_fins}
    factor, warnings, low = [], [], []
    body = 0.0
    for m, w in zip(mach, want):
        a = bm.analyze(model, float(m), 0.0)
        body = sum(r["cna"] for r in a["rows"] if r["id"] not in fin_ids)
        fins = sum(r["cna"] for r in a["rows"] if r["id"] in fin_ids)
        if fins <= 0:
            return {"mach": [], "factor": [], "body_cna": body, "warnings": [{"code": "IMPORT_NO_FINS", "message":
                    "the rocket has no fins to carry the imported CN_alpha: the built-in values are used"}]}
        f = 1.0 if float(w) == body + fins or float(w) == a["cna"] else (float(w) - body) / fins
        if f <= 0.0:
            low.append(float(m))
            f = 0.0
        factor.append(f)
    if low:
        warnings.append({"code": "IMPORT_CNA_BELOW_BODY", "message": f"the imported CN_alpha is below the body's own {body:.2f} per rad at Mach "
                         f"{low[0]:g}: the fins give no lift there; check the column's unit (per radian or per degree)"})
    return {"mach": [float(m) for m in mach], "factor": factor, "body_cna": body, "warnings": warnings}


def flight_curves(model, table: dict | None, source: dict) -> tuple[dict, list]:
    """AER-04: what the flight takes instead of the built-in curves ({} when both are built-in), and the warnings."""
    out, warns = {}, []
    if source.get("cd") == "imported":
        if not has_curve(table, "cd"):
            raise AeroTableError("IMPORT_MISSING", "the flight's drag is set to the imported table, but no table with a Cd column is stored",
                                 "", "import a table, or choose the built-in estimate", "flight_source.cd")
        out["cd"] = {"name": table["name"], "mach": list(table["mach"]), "power_off": list(table["cd_off"]),
                     "power_on": list(table["cd_on"] or table["cd_off"])}
    if source.get("cna") == "imported":
        if not has_curve(table, "cna"):
            raise AeroTableError("IMPORT_MISSING", "the flight's CN_alpha is set to the imported table, but no table with a CN_alpha column is "
                                 "stored", "", "import a table, or choose the built-in estimate", "flight_source.cna")
        f = fin_factor(model, table)
        warns += f.pop("warnings")
        if f["mach"]:
            out["cna"] = {"name": table["name"], **f}
    if out:
        m = table["mach"]
        warns.append({"code": "IMPORT_RANGE", "message": f"imported table {table['name']}: Mach {m[0]:g} to {m[-1]:g}; outside it the end "
                      "values are held"})
    return out, warns


def fin_factor_at(aero_values: dict, mach: float) -> float:
    c = ((aero_values or {}).get("flight_curves") or {}).get("cna")
    return float(np.interp(mach, c["mach"], c["factor"])) if c else 1.0


def _scaled(old, ms, fs):
    """A fin set's CN_alpha(Mach) times the factor, and the lift coefficient made from it."""
    def slope(mach):
        return old.get_value_opt(mach) * float(np.interp(mach, ms, fs))

    def lift(alpha, mach):
        return alpha * slope(mach)
    return slope, lift


def apply_to_rocket(rocket, aero_values: dict) -> None:
    """AER-04: scale the CN_alpha of a RocketPy rocket's fin sets by the imported table's factor (nothing when built-in).
    Roll forcing and damping keep RocketPy's own values."""
    c = ((aero_values or {}).get("flight_curves") or {}).get("cna")
    if not c:
        return
    from rocketpy import Function
    from rocketpy.rocket.aero_surface.fins.fins import Fins
    ms, fs = np.asarray(c["mach"], float), np.asarray(c["factor"], float)
    for surface, _ in rocket.aerodynamic_surfaces:
        if not isinstance(surface, Fins):
            continue
        slope, lift = _scaled(surface.clalpha, ms, fs)
        surface.clalpha = Function(slope, "Mach", "Lift coefficient derivative (imported table)")
        surface.cl = Function(lift, ["Alpha (rad)", "Mach"], "Lift coefficient")
    rocket.evaluate_center_of_pressure()
    rocket.evaluate_stability_margin()
    rocket.evaluate_static_margin()
