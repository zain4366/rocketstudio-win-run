"""Three generic motors for the examples (T10 prompt; PLAN C4: examples never use third-party curves).

Each is solved by our own solid engine (rocketstudio.solid, T8) from inputs kept in the repository,
data/motors/generic/<id>.json, with the embedded thermochemistry table (the same numbers on every
computer, with or without NASA CEA). `build` writes the shipped files from a fresh solve:
  <id>.eng, <id>.rse   rocketstudio.solid.export.to_eng / to_rse of the result, with one more comment
                       line: "generic - not a real product"
  generic.json         one row per motor: files, SHA-256, class, designation, thermo source
`fresh_check` solves again and compares with the shipped files (verify_T10 G1).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from ..io import eng, rse
from . import curve
from .library import make_record, sha256

LABEL = "generic - not a real product"
MANIFEST = "generic.json"


def inputs_files(folder: Path) -> list[Path]:
    return sorted(p for p in Path(folder, "generic").glob("generic-*.json"))


def solve(spec: dict[str, Any]) -> tuple[dict, list[str], list]:
    """The solid engine on the kept inputs (settings from the file: the thermo tier)."""
    from ..solid.module import SolidInputs, solve as solid_solve
    out = solid_solve(SolidInputs.model_validate(spec["inputs"]), {}, dict(spec.get("settings") or {}), None)
    return out.values, out.warnings, out.credibility


def texts(spec: dict[str, Any], values: dict) -> dict[str, str]:
    from ..solid import export
    note = f"{LABEL}: solved from data/motors/generic/{spec['id']}.json ({spec['name']})"
    e = export.to_eng(values)
    r = export.to_rse(values)
    r = r.replace("<comments>", "<comments>" + note.replace("&", "and") + " | ", 1)
    return {"eng": f"; {note}\n" + e, "rse": r}


def build(folder: Path) -> list[dict[str, Any]]:
    """Solve every generic motor and write its files and the manifest (tools/t10/make_generic_motors.py)."""
    rows = []
    gdir = Path(folder, "generic")
    for p in inputs_files(folder):
        spec = json.loads(p.read_text(encoding="utf-8"))
        values, warnings, _ = solve(spec)
        t = texts(spec, values)
        for kind, text in t.items():
            (gdir / f"{spec['id']}.{kind}").write_text(text, encoding="utf-8", newline="\n")
        nom = values["nominal"]
        rows.append({"id": spec["id"], "name": spec["name"], "inputs": f"data/motors/generic/{p.name}",
                     "eng": f"{spec['id']}.eng", "rse": f"{spec['id']}.rse",
                     "sha256": {k: sha256(v.encode("utf-8")) for k, v in t.items()},
                     "class": curve.stats(eng.read(t["eng"])[0]["points"])["class"],
                     "total_impulse_Ns": nom["total_impulse_Ns"], "thermo_source": values.get("source"),
                     "thermo_kind": values.get("source_kind"), "badge": values.get("badge"), "label": LABEL,
                     "warnings": warnings[:8]})
    (gdir / MANIFEST).write_text(json.dumps({"schema": "rocketstudio.generic_motors/1", "label": LABEL,
                                             "note": "Made by this app's solid engine from the inputs beside this file; "
                                                     "not a real product. Rebuilt and checked by tools/t10/make_generic_motors.py.",
                                             "motors": rows}, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return rows


def manifest(folder: Path) -> dict:
    p = Path(folder, "generic", MANIFEST)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"motors": []}


def records(folder: Path) -> list[dict[str, Any]]:
    """Library records of the shipped generic motors (from the shipped .eng; ESTIMATE, labelled)."""
    out = []
    gdir = Path(folder, "generic")
    for row in manifest(folder).get("motors") or []:
        p = gdir / str(row.get("eng", ""))
        if not p.is_file():
            continue
        data = p.read_bytes()
        try:
            m = eng.read(data)[0]
        except Exception:  # noqa: BLE001 - a broken shipped file is left out, never crashes the library
            continue
        m["manufacturer"] = "Generic"
        rec = make_record(m, key=f"generic:{row['id']}", origin="generic",
                          file={"name": p.name, "stored": f"data/motors/generic/{p.name}", "format": "RASP", "sha256": sha256(data),
                                "size": len(data)},
                          licence="app", source={"kind": "generic", "text": f"solved by this app from {row.get('inputs')}",
                                                 "inputs": row.get("inputs"), "thermo_source": row.get("thermo_source")},
                          extra={"badge": "ESTIMATE", "labels": [LABEL], "thermo_source": row.get("thermo_source"),
                                 "propellant": "KNSB (generic)", "type": "generic"})
        out.append(rec)
    return out


def _cmp_points(a: list[list[float]], b: list[list[float]], t_res: float, f_res: float) -> tuple[bool, str]:
    if len(a) != len(b):
        return False, f"{len(a)} points vs {len(b)}"
    for (t1, f1), (t2, f2) in zip(a, b):
        if abs(t1 - t2) > t_res * 1.01 or abs(f1 - f2) > max(f_res * 1.01, 1e-6 * abs(f2)):
            return False, f"point ({t1}, {f1}) vs ({t2}, {f2})"
    return True, ""


def fresh_check(folder: Path) -> list[dict[str, Any]]:
    """verify_T10 G1: solve each generic motor again and compare with the shipped files."""
    out = []
    gdir = Path(folder, "generic")
    for row in manifest(folder).get("motors") or []:
        spec = json.loads((gdir / Path(row["inputs"]).name).read_text(encoding="utf-8"))
        values, _, _ = solve(spec)
        t = texts(spec, values)
        res: dict[str, Any] = {"id": row["id"], "name": row["name"], "inputs_file": row["inputs"]}
        shipped_eng = eng.read((gdir / row["eng"]).read_bytes())[0]
        fresh_eng = eng.read(t["eng"])[0]
        hdr = all(abs(float(shipped_eng[k]) - float(fresh_eng[k])) <= 1e-4 + 1e-6 * abs(float(fresh_eng[k]))
                  for k in ("diameter_m", "length_m", "propellant_mass_kg", "total_mass_kg")) and \
            shipped_eng["designation"] == fresh_eng["designation"]
        ok, why = _cmp_points(shipped_eng["points"], fresh_eng["points"], 1e-4, 1e-3)
        res["eng"] = {"header_ok": hdr, "points_ok": ok, "detail": why}
        shipped_rse = rse.read((gdir / row["rse"]).read_bytes())[0]
        fresh_rse = rse.read(t["rse"])[0]
        hdr_r = all(abs(float(shipped_rse[k] or 0) - float(fresh_rse[k] or 0)) <= 1e-4 + 1e-6 * abs(float(fresh_rse[k] or 0))
                    for k in ("diameter_m", "length_m", "propellant_mass_kg", "total_mass_kg"))
        ok_r, why_r = _cmp_points(shipped_rse["points"], fresh_rse["points"], 1e-4, 1e-3)
        res["rse"] = {"header_ok": hdr_r, "points_ok": ok_r, "detail": why_r}
        it_ship, it_fresh = curve.impulse(shipped_eng["points"]), curve.impulse(fresh_eng["points"])
        res["impulse_rel"] = abs(it_ship - it_fresh) / it_fresh if it_fresh else math.nan
        st = curve.stats(shipped_eng["points"])
        res["class"] = row.get("class")
        res["class_from_curve"] = st["class"]
        res["designation"] = st["designation"]
        res["label_in_file"] = LABEL in (gdir / row["eng"]).read_text(encoding="utf-8") and LABEL in (gdir / row["rse"]).read_text(encoding="utf-8")
        res["thermo_source"] = values.get("source")
        res["badge"] = values.get("badge")
        res["fresh_sha_equal"] = {k: sha256(t[k].encode("utf-8")) == (row.get("sha256") or {}).get(k) for k in ("eng", "rse")}
        out.append(res)
    return out
