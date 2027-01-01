"""T32a N1: the burn-rate laws of KNSB and KNDX against the tables they come from, range by range.

The tables are pictures (read on 2027-01-01 at 3 times their size): R. Nakka, KN-Dextrose & KN-Sorbitol Propellants, Burn rate Experimentation, nakka-rocketry.net/bntest.html,
Table 1 (pix/bndxtab3.gif) and Table 2 (pix/bnsotab3.gif). Each is printed twice side by side, in psi and in MPa; both halves and the page's own four example rates are compared."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ("data/propellants/burn_rates.json", "engine/rocketstudio/solid/burnrate.py")
PSI = 6894.757
# range in psi; a, n in inches per second and psi; range in MPa; a, n in mm/s and MPa; as printed
TABLE = {
    "KNDX": [((15, 113), ("0.016", 0.619), ("0.103", "0.779"), (8.88, 0.619)), ((113, 373), ("0.311", -0.009), ("0.779", "2.57"), (7.55, -0.009)), ((373, 860), ("0.005", 0.688), ("2.57", "5.93"), (3.84, 0.688)),
             ((860, 1233), ("1.416", -0.148), ("5.93", "8.50"), (17.2, -0.148)), ((1233, 1625), ("0.021", 0.442), ("8.50", "11.20"), (4.78, 0.442))],
    "KNSB": [((15, 117), ("0.019", 0.625), ("0.103", "0.807"), (10.71, 0.625)), ((117, 218), ("1.648", -0.314), ("0.807", "1.50"), (8.763, -0.314)), ((218, 550), ("0.330", -0.013), ("1.50", "3.79"), (7.852, -0.013)),
             ((550, 1020), ("0.011", 0.535), ("3.79", "7.03"), (3.907, 0.535)), ((1020, 1548), ("0.277", 0.064), ("7.03", "10.67"), (9.653, 0.064))]}
EXAMPLES = {"KNDX": [(14.7, 0.084), (1000.0, 0.509)], "KNSB": [(14.7, 0.102), (1000.0, 0.443)]}            # below the tables: psi, inches per second. KNSB's two follow from the left half's rounded a


def measure() -> dict:
    from rocketstudio.solid import burnrate
    out: dict = {"source": "nakka-rocketry.net/bntest.html, Tables 1 and 2", "read_on": "2027-01-01", "examples": []}
    for prop, rows in TABLE.items():
        law = burnrate.from_library(f"{prop} (Nakka)")
        ours = law.as_dict()["ranges"]
        assert len(ours) == len(rows)
        out[prop] = []
        for r, (psi, (a_in, n_in), mpa, (a, n)) in zip(ours, rows):
            lo, hi = r["p_min_Pa"], r["p_max_Pa"]
            limits = max(min(abs(v / (q * PSI) - 1), abs(v / (float(m) * 1e6) - 1)) for v, q, m in ((lo, psi[0], mpa[0]), (hi, psi[1], mpa[1])))      # either half: each is rounded in its own unit
            # the table's law and ours at the ends of the range and between
            rel = max(abs(r["a_m_s_Pa_n"] * p ** r["n"] * 1000.0 / (a * (p / 1e6) ** n) - 1) for p in (lo + (hi - lo) * i / 50 for i in range(51)))
            shown = len(a_in.split(".")[1])
            inches = r["a_m_s_Pa_n"] / 0.0254 * PSI ** r["n"]                                               # our a in the units of the left half
            out[prop].append({"range": f"{mpa[0]} to {mpa[1]} MPa", "a_printed_mm_s": a, "n_printed": n, "a_ours_mm_s": r["a_m_s_Pa_n"] * 1000.0 * 1e6 ** r["n"], "n_ours": r["n"], "worst_rel": max(rel, limits),
                              "rate_rel": rel, "limits_rel": limits, "a_printed_in_s": float(a_in), "a_ours_in_s": inches, "left_half_agrees": abs(inches - float(a_in)) <= max(1.01 * 10.0 ** -shown, 0.002 * float(a_in)) and n_in == n, "verified": r["verified"] is True})
        for p, rate in EXAMPLES[prop]:
            v = law.rate(p * PSI) / 0.0254
            out["examples"].append({"propellant": prop, "psi": p, "printed_in_s": rate, "ours_in_s": v, "rel": v / rate - 1})
    return out
