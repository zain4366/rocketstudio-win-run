"""Rebuild the three generic motors (data/motors/generic) from their kept inputs with our solid engine,
then solve them again and compare (verify_T10 G1). Run from the repo root:
    python tools/t10/make_generic_motors.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
from rocketstudio.motors import generic  # noqa: E402

rows = generic.build(ROOT / "data" / "motors")
for r in rows:
    print(f"{r['id']}: class {r['class']}, {r['total_impulse_Ns']:.1f} N s, thermo {r['thermo_source'][:60]}")
for c in generic.fresh_check(ROOT / "data" / "motors"):
    print(json.dumps({k: c[k] for k in ("id", "eng", "rse", "impulse_rel", "class", "class_from_curve", "label_in_file")}))
