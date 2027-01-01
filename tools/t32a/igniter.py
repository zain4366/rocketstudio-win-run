"""Igniter sizing (SOL-16; verify_T32a I1; ADR-037 decision 24): the charge against the gas law done by hand, the free volume against the bores of a BATES motor, and a published worked example."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ("engine/rocketstudio/solid/igniter.py", "engine/rocketstudio/solid/burnback.py", "engine/rocketstudio/solid/motor.py", "engine/rocketstudio/recovery/charge.py", "app/ui/shell/js/pages/solid_igniter.js",
         "data/help/methods.json", "tools/t32a/igniter.py")
# R. Nakka, Experimental Rocketry Web Site, Appendix E: 0.600 g burned in a tube of 3.48 cm by 22.0 cm, R = 192.3 J/(kg K), T = 1725 K, 139 psi
EXAMPLE = {"mass_kg": 0.6e-3, "diameter_m": 0.0348, "length_m": 0.22, "R_J_kgK": 192.3, "T_K": 1725.0, "pressure_Pa": 139 * 6894.757293168}
RECIPE = re.compile(r"\d\s*%\s*(potassium|charcoal|sul|boron|magnesium)|\bparts (of|by)\b|charcoal|sulphur|sulfur|\bgrind|\bsieve|\bbinder\b|by weight", re.I)


def _motor(segments: int, outer: float, core: float, length: float, head: float) -> dict:
    """A BATES motor and the sizes the check needs to know without the solver."""
    from rocketstudio.solid import checks
    d = dict(checks.demo_motors()["BATES x3"], free_volume_m3=head)
    d["segments"] = [dict(d["segments"][0], outer_diameter_m=outer, core_diameter_m=core, length_m=length) for _ in range(segments)]
    d["nozzle"] = {"throat_diameter_m": 0.014 * math.sqrt(segments / 3 * outer * length / 0.0075), "exit_diameter_m": 0.04 * math.sqrt(segments / 3 * outer * length / 0.0075)}
    return {"inputs": d, "free_m3": segments * math.pi / 4 * core ** 2 * length + head}


def measure() -> dict:
    from rocketstudio.solid import checks, igniter as I
    rows = []
    for name, m in (("three grains, no head space", _motor(3, 0.075, 0.022, 0.1, 0.0)), ("three grains, 50 cm3", _motor(3, 0.075, 0.022, 0.1, 5e-5)), ("five grains, 200 cm3", _motor(5, 0.098, 0.035, 0.15, 2e-4))):
        values = checks.solve(m["inputs"]).values
        mot = I.motor(values, m["inputs"])
        for material, force in (("black_powder", 22.16 * 1.3558179483314004 / 0.45359237 * 3307.0), ("bkno3", 334000.0), ("own", 512345.0)):
            r = I.size(mot, I.check({"material": material, **({"force_J_kg": force} if material == "own" else {})}))
            hand = (r["target_Pa"] - 101325.0) * m["free_m3"] / force                          # by hand: the volume from the drawing, the force from its source
            rows.append({"motor": name, "material": material, "free_volume_rel": abs(r["free_volume_m3"] / m["free_m3"] - 1), "charge_g": 1e3 * r["charge_kg"], "by_hand_g": 1e3 * hand, "charge_rel": abs(r["charge_kg"] / hand - 1),
                         "rule_g": 1e3 * r["rule_kg"], "target_MPa": r["target_Pa"] / 1e6})
    e = EXAMPLE
    V = math.pi / 4 * e["diameter_m"] ** 2 * e["length_m"]
    got = I.charge_kg(e["pressure_Pa"], 0.0, V, e["R_J_kgK"] * e["T_K"])
    seen = json.dumps(I.MATERIALS) + I.LABEL + (ROOT / "app/ui/shell/js/pages/solid_igniter.js").read_text(encoding="utf-8")
    seen += "".join(b.get("text", "") for p in json.loads((ROOT / "data/help/methods.json").read_text(encoding="utf-8"))["pages"] if p["module"] == "solid" for b in p["blocks"])
    return {"rows": rows, "charge_rel": max(r["charge_rel"] for r in rows), "free_volume_rel": max(r["free_volume_rel"] for r in rows), "example": {**e, "charge_kg": got, "source": "R. Nakka, Appendix E"},
            "example_rel": abs(got / e["mass_kg"] - 1), "source_named": all(m["source"] for m in I.MATERIALS.values()) and "SP-8051" in seen and "Salama" in seen,
            "says_estimate": I.LABEL == "estimate: confirm with a test firing" and "r.label" in seen, "no_recipe": not RECIPE.search(seen)}
