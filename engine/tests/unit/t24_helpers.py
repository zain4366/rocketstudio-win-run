"""What the T24 unit tests share: the project's design cases (tools/t24/designs.py) and a library of motors scaled from the built-in ones."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "t24"))
import designs  # noqa: E402,F401


def scaled_motors() -> list[dict]:
    """The built-in generic motors with their thrust, size and mass scaled: enough different motors to choose from, none of them a product."""
    from rocketstudio.motors.library import Library, make_record
    out = []
    for r in Library(None).generic():
        for i, k in enumerate((0.06, 0.12, 0.25, 0.5, 0.75, 1.0)):                     # impulse and mass by k, diameter and length by its cube root
            c = k ** (1 / 3)
            m = {"designation": f"T{i}{r['designation'][-1]}", "manufacturer": "Test", "diameter_m": round(r["diameter_m"] * c, 3), "length_m": round(r["length_m"] * c, 3),
                 "total_mass_kg": r["total_mass_kg"] * k, "propellant_mass_kg": r["propellant_mass_kg"] * k, "delays": "P", "points": [[t * c, f * k / c] for t, f in r["points"]]}
            out.append(make_record(copy.deepcopy(m), key=f"user:t{i}{r['designation'][-1].lower()}", origin="user", file=None, licence="user", source={"text": "test"}))
    return out
