"""Extract reference values from NASA CEA RP-1311 sample outputs (T1, V-THERMO-01..06).

Standard library only. Reads the legacy-format text outputs shipped in the NASA CEA
repository (test/main_interface/reference_output/exampleN.out, Apache-2.0) and writes
the numbers our wrapper is compared against, converted to SI, into
validation/cases/<case>/reference.json.

These outputs are produced by the CEA solver itself through its legacy text interface,
so they check our *wrapper* (inputs, station mapping, unit conversion), not the physics.
Independent physics checks are the Cantera cases (V-THERMO-10..15) and published tables
(V-THERMO-20..21).

Usage:  python tools/thermo_ref/extract_rp1311.py <path to nasa/cea checkout>
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "validation" / "cases"

CAL = 4.184            # J per cal (thermochemical calorie, as CEA uses)
ATM = 1.01325          # bar per atm
G0 = 9.80665           # m/s2, converts lbf-s/lbm to m/s
FT = 0.3048            # m per ft

NUM = re.compile(r"[-+]?\d*\.\d+(?:[EeDd][-+]?\d+)?")

# label (first 17 chars, stripped) -> (key, factor to SI). None factor = keep as is.
LABELS = {
    "Pinf/P": ("pinf_p", 1.0),
    "P, BAR": ("p_Pa", 1.0e5),
    "P, ATM": ("p_Pa", ATM * 1.0e5),
    "T, K": ("T_K", 1.0),
    "RHO, KG/CU M": ("rho_kg_m3", 1.0),
    "RHO, G/CC": ("rho_kg_m3", 1000.0),
    "H, KJ/KG": ("h_J_kg", 1.0e3),
    "H, CAL/G": ("h_J_kg", CAL * 1.0e3),
    "S, KJ/(KG)(K)": ("s_J_kgK", 1.0e3),
    "S, CAL/(G)(K)": ("s_J_kgK", CAL * 1.0e3),
    "M, (1/n)": ("M_kg_mol", 1.0e-3),
    "MW, MOL WT": ("MW_kg_mol", 1.0e-3),
    "Cp, KJ/(KG)(K)": ("cp_J_kgK", 1.0e3),
    "Cp, CAL/(G)(K)": ("cp_J_kgK", CAL * 1.0e3),
    "GAMMAs": ("gamma_s", 1.0),
    "SON VEL,M/SEC": ("a_m_s", 1.0),
    "MACH NUMBER": ("mach", 1.0),
    "VISC,MILLIPOISE": ("mu_Pa_s", 1.0e-4),
    # Printed in mW/(cm K) = 0.1 W/(m K). Checked against the printed Prandtl number:
    # example 11 chamber mu 1.4409e-4 Pa s, cp_eq 6741.8 J/(kg K), Pr 0.6728 -> k 1.444 W/(m K).
    "CONDUCTIVITY": ("k_W_mK", 0.1),
    "PRANDTL NUMBER": ("Pr", 1.0),
    "Ae/At": ("eps", 1.0),
    "CSTAR, M/SEC": ("cstar_m_s", 1.0),
    "CSTAR, FT/SEC": ("cstar_m_s", FT),
    "CF": ("Cf", 1.0),
    "Ivac, M/SEC": ("c_vac_m_s", 1.0),
    "Ivac,LB-SEC/LB": ("c_vac_m_s", G0),
    "Isp, M/SEC": ("c_e_m_s", 1.0),
    "Isp, LB-SEC/LB": ("c_e_m_s", G0),
}
PERF_KEYS = {"eps", "cstar_m_s", "Cf", "c_vac_m_s", "c_e_m_s"}


def _nums(text: str) -> list[float]:
    return [float(x.replace("D", "E").replace("d", "e")) for x in NUM.findall(text)]


def parse_blocks(text: str) -> list[dict]:
    """Return one dict per printed table block: kind, columns {key: [values]}, fractions."""
    lines = text.splitlines()
    blocks: list[dict] = []
    cur = None
    section = ""          # "", "eq", "fr" for transport sub-tables
    frac_mode = None
    for line in lines:
        s = line.strip()
        m = re.search(r"THEORETICAL ROCKET PERFORMANCE ASSUMING (EQUILIBRIUM|FROZEN)", s)
        if m or s in ("THERMODYNAMIC PROPERTIES", "THERMODYNAMIC EQUILIBRIUM PROPERTIES AT ASSIGNED"):
            kind = ("rocket_" + m.group(1).lower()) if m else "equilibrium"
            if s.startswith("THERMODYNAMIC EQUILIBRIUM"):
                continue  # title line; the table starts at "THERMODYNAMIC PROPERTIES"
            cur = {"kind": kind, "rows": {}, "fractions": {}, "of": None}
            blocks.append(cur)
            section, frac_mode = "", None
            continue
        if cur is None:
            continue
        if s.startswith("O/F="):
            v = _nums(s)
            cur["of"] = v[0] if v else None
            continue
        if s.startswith("WITH EQUILIBRIUM REACTIONS"):
            section = "eq"; continue
        if s.startswith("WITH FROZEN REACTIONS"):
            section = "fr"; continue
        if s in ("MOLE FRACTIONS", "MASS FRACTIONS"):
            frac_mode = "mole" if s.startswith("MOLE") else "mass"
            cur["frac_mode"] = frac_mode
            continue
        if frac_mode:
            if not s or s.startswith("*") and "THERMODYNAMIC PROPERTIES FITTED" in s:
                if s.startswith("* THERMODYNAMIC"):
                    frac_mode = None
                continue
            if s.startswith("PRODUCTS WHICH") or s.startswith("NOTE.") or s.startswith("DBG"):
                frac_mode = None
                continue
            # species rows: "*CO   0.67E-01 ..." (long format, one species per row) or
            # several "name value" pairs per row (massf short format)
            toks = s.split()
            if len(toks) >= 2 and not NUM.fullmatch(toks[0]):
                vals = []
                for t in toks[1:]:
                    if NUM.fullmatch(t):
                        vals.append(float(t.replace("D", "E")))
                    else:
                        vals = None
                        break
                if vals is not None:
                    cur["fractions"].setdefault(toks[0].lstrip("*"), []).extend(vals)
            continue
        label = line[:17].strip()
        if label in LABELS:
            key, fac = LABELS[label]
            if label.startswith("Cp,") and section:
                key = f"cp_{section}_J_kgK"
            elif label in ("CONDUCTIVITY", "PRANDTL NUMBER"):
                key = f"{key}_{section or 'eq'}"
            vals = [v * fac for v in _nums(line[17:])]
            if key in PERF_KEYS:
                vals = [None] + vals        # no chamber column for performance rows
            cur["rows"][key] = vals
    return blocks


def merge(blocks: list[dict], kind: str) -> dict:
    """Merge continuation tables (CEA repeats CHAMBER and THROAT on each page)."""
    sel = [b for b in blocks if b["kind"] == kind]
    if not sel:
        return {}
    out = {k: list(v) for k, v in sel[0]["rows"].items()}
    for b in sel[1:]:
        for k, v in b["rows"].items():
            out.setdefault(k, [])
            out[k].extend(v[2:] if kind.startswith("rocket") else v)
    fr = {}
    for b in sel:
        for sp, v in b["fractions"].items():
            if kind.startswith("rocket") and fr.get(sp):
                v = v[2:]
            fr.setdefault(sp, []).extend(v)
    return {"rows": out, "fractions": fr, "of": sel[0]["of"],
            "frac_mode": sel[0].get("frac_mode")}


def main(cea_root: str) -> int:
    src = Path(cea_root) / "test" / "main_interface" / "reference_output"
    commit = (Path(cea_root) / ".git" / "HEAD")
    mapping = {
        "V-THERMO-01": (8, ["rocket_equilibrium"]),
        "V-THERMO-02": (11, ["rocket_equilibrium"]),
        "V-THERMO-03": (12, ["rocket_frozen"]),
        "V-THERMO-04": (13, ["rocket_equilibrium"]),
        "V-THERMO-05": (5, ["equilibrium"]),
        "V-THERMO-06": (14, ["equilibrium"]),
    }
    for case, (ex, kinds) in mapping.items():
        f = src / f"example{ex}.out"
        raw = f.read_bytes()
        blocks = parse_blocks(raw.decode("latin-1"))
        ref = {"source_file": f"nasa/cea test/main_interface/reference_output/example{ex}.out",
               "sha256": hashlib.sha256(raw).hexdigest(), "units": "SI", "tables": {}}
        for k in kinds:
            ref["tables"][k] = merge(blocks, k)
        d = CASES / case
        d.mkdir(parents=True, exist_ok=True)
        (d / "reference.json").write_text(json.dumps(ref, indent=2) + "\n", encoding="utf-8")
        (d / f"example{ex}.out").write_bytes(raw)
        n = {k: len(next(iter(v["rows"].values()), [])) for k, v in ref["tables"].items() if v}
        print(f"{case}: example{ex}.out -> {n} columns")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "../cea"))
