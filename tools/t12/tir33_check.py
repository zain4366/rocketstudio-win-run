"""Cross-check of V-AERO-01's inputs against TIR-33's own printed working (owner request, 2026-11-16).

V-AERO-01 takes its geometry from Barrowman's TIR-33 (1966). The values were read from the OCR text layer of the copy
at nakka-rocketry.net; no copy with readable page images could be fetched from this environment (the europerocketry scan
has no text layer and the shell cannot reach either site). This script is the check that does not depend on how the
pages were read: it recomputes every example with TIR-33's *own* method (original Barrowman: nose 2, conical shoulder,
fins with K_fb = 1 + R/(S+R), for six fins 1.5 x the four-fin value and K_fb = 1 + .5 R/(S+R)) from the inputs in
validation/cases/V-AERO-01/case.yaml and compares the result with the intermediate numbers TIR-33 prints in its
working (a second, independent read of pp. 23-30). If an input had been misread, the printed intermediates would not
come back.

Run: python tools/t12/tir33_check.py   (exit 0 when every printed number is reproduced within its printed rounding)
Not part of any code hash; does not change a measured result.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASE = ROOT / "validation" / "cases" / "V-AERO-01" / "case.yaml"

# TIR-33's printed working, read a second time (pp. 23-30); (value, half of the last printed digit)
PRINTED = {
    "ARCON-HI booster + sustainer": {"x_nose": (2.45, 0.005), "kfb sustainer fins": (1.191, 0.0005),
                                     "cna_f sustainer fins": (25.4, 0.05), "cna_fb sustainer fins": (30.2, 0.05),
                                     "x_f sustainer fins": (18.86, 0.005), "kfb booster fins": (1.131, 0.0005),
                                     "cna_f booster fins": (56.6, 0.05), "cna_fb booster fins": (64.0, 0.05),
                                     "x_f booster fins": (22.3, 0.05), "cna": (96.2, 0.05), "cp": (20.8, 0.05)},
    "ARCON-HI sustainer alone": {"cna": (32.2, 0.05), "cp": (17.9, 0.05)},
    "Recruiter": {"x_nose": (1.97, 0.005), "cna_shoulder": (2.36, 0.005), "x_shoulder": (9.13, 0.005),
                  "kfb fins": (1.15, 0.005), "cna_f fins": (26.9, 0.05), "cna_fb fins": (31.0, 0.05),
                  "x_f fins": (17.0, 0.05), "cna": (35.4, 0.05), "cp": (15.6, 0.05)},
}
NOSE_CP = {"ogive": 0.466, "conical": 0.666}          # TIR-33's table of X_n / L
# TIR-33's own slip: the Recruiter fin working divides by a + b = "1.75 + .8" (its 1 + sqrt(...) is printed 2.63)
# while the figure, the mid-chord length l = 1.64 and X_f use b = .85. These printed numbers are checked against a
# recomputation that makes the same slip; V-AERO-01 keeps b = .85 (the geometry).
ERRATA = {("Recruiter", "cna_f fins"): -0.05, ("Recruiter", "cna_fb fins"): -0.05}


def fins(f: dict, d: float, r: float, ab_slip: float = 0.0) -> dict:
    a, b, m, s, n = f["root_chord_in"], f["tip_chord_in"], f["sweep_in"], f["span_in"], f["n"]
    l = math.sqrt(s ** 2 + (m + b / 2 - a / 2) ** 2)
    k = 1 + (0.5 if n == 6 else 1.0) * r / (s + r)
    four = 16 * (s / d) ** 2 / (1 + math.sqrt(1 + (2 * l / (a + b + ab_slip)) ** 2))
    cna_f = four * (1.5 if n == 6 else n / 4)
    x = f["root_le_in"] + m * (a + 2 * b) / (3 * (a + b)) + ((a + b) - a * b / (a + b)) / 6
    return {"kfb": k, "cna_f": cna_f, "cna_fb": k * cna_f, "x_f": x, "l": l}


def example(e: dict, ab_slip: float = 0.0) -> dict:
    d = e["body_diameter_in"]
    nose = e["nose"]
    tip = -nose.get("imaginary_tip_ahead_in", 0.0)
    out = {"x_nose": tip + NOSE_CP[nose["shape"]] * nose["length_in"]}
    parts = [(2.0, out["x_nose"])]
    if "shoulder" in e:
        sh = e["shoulder"]
        d1, d2, L, xp = sh["fore_diameter_in"], sh["aft_diameter_in"], sh["length_in"], sh["front_in"]
        out["cna_shoulder"] = 2 * ((d2 / d) ** 2 - (d1 / d) ** 2)
        out["x_shoulder"] = xp + L / 3 * (1 + (1 - d1 / d2) / (1 - (d1 / d2) ** 2))
        parts.append((out["cna_shoulder"], out["x_shoulder"]))
    for f in e["fin_sets"]:
        r = fins(f, d, d / 2 if "shoulder" not in e else e["shoulder"]["aft_diameter_in"] / 2, ab_slip)
        for k, v in r.items():
            out[f"{k} {f['name']}"] = v
        parts.append((r["cna_fb"], r["x_f"]))
    out["cna"] = sum(c for c, _ in parts)
    out["cp"] = sum(c * x for c, x in parts) / out["cna"]
    return out


def main() -> int:
    case = json.loads(CASE.read_text(encoding="utf-8"))
    bad = 0
    for e in case["examples"]:
        name = e["example"]
        ours = example(e)
        print(f"== {name} ({e['page']})")
        for k, (v, half) in PRINTED[name].items():
            slip = ERRATA.get((name, k))
            got = example(e, ab_slip=slip)[k] if slip is not None else ours[k]
            k = k + (" (TIR-33 slip)" if slip is not None else "")
            # hand working rounds every intermediate: allow the printed rounding plus 0.5 % for carried rounding
            ok = abs(got - v) <= half + 0.005 * abs(v)
            bad += not ok
            print(f"  {k:38s} recomputed {got:9.4f}  printed {v:<7}  {'ok' if ok else 'DIFFERS'}")
    # the one difference: Recruiter fins. TIR-33's working divides by a + b = "1.75 + .8" (denominator 2.63) while its
    # figure gives b = .85; recompute with that slip to show the printed CN_alpha comes back
    rec = next(e for e in case["examples"] if e["example"] == "Recruiter")
    s = example(rec, ab_slip=-0.05)
    print(f"Recruiter with TIR-33's own a + b = 2.55 in the fin denominator: cna_f {s['cna_f fins']:.2f} (printed 26.9), "
          f"cna {s['cna']:.2f} (printed 35.4), cp {s['cp']:.2f} (printed 15.6)")
    print("tir33_check:", "PASS" if bad == 0 else f"{bad} printed numbers not reproduced")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
