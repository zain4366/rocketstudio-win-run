"""Inputs of the page run (e2e_T21a.cjs): our own test motors, nothing measured. The mixed motor is made in the page itself, from the KNSB example."""

from __future__ import annotations

from pathlib import Path


def write(folder: Path) -> dict:
    import parts
    folder.mkdir(parents=True, exist_ok=True)
    old = folder / "before_T21a.rocketstudio"
    parts.write_old(old)
    level = {"none": "wide_core", "caution": "narrow_core", "strong": "very_narrow_core"}
    return {"example": "knsb-dual-deploy", "old_project": str(old.resolve()), "levels": {k: parts._bore_motor(parts.CORES[c]) for k, c in level.items()},
            "note": "made-up propellant values of tools/t21a/segment_sum.py; the example is the app's own"}
