"""A made-up motor library for the T23a tests and measurements: seven diameters, several lengths, three thrust shapes, with the facts ThrustCurve.org's
catalogue would give (certification, availability, adjustable delay). None of them is a product; the masses and impulses are those of ordinary
composite motors of the size (1,500 kg/m3 overall, 55 % propellant, 190 s)."""

from __future__ import annotations

import math

SIZES = {18: (50, 70), 24: (70, 95), 29: (95, 125, 190), 38: (110, 150, 200, 250, 300, 390), 54: (180, 240, 330, 430, 580), 75: (300, 480, 640), 98: (330, 550, 760, 1100)}
SHAPES = {"N": (1.4, [(0.0, 0.0), (0.03, 0.95), (0.5, 1.0), (0.93, 0.95), (1.0, 0.0)]),                 # neutral
          "R": (2.2, [(0.0, 0.0), (0.02, 1.6), (0.15, 1.3), (0.6, 0.85), (0.95, 0.4), (1.0, 0.0)]),    # regressive, longer
          "P": (3.4, [(0.0, 0.0), (0.02, 0.7), (0.5, 1.05), (0.9, 1.25), (1.0, 0.0)])}                 # progressive, slow
ORGS = ("National Association of Rocketry, Inc.", "Tripoli Rocketry Association, Inc.", "Uncertified")
STATES = ("regular", "OOP", "occasional", "regular")
MAKERS = ("Northwind Test Motors", "Lakeside Test Motors", "Harbour Test Motors")
DELAYS = ("6-8-10-12", "4,7,10,P", "14", "P")


def motor(d_mm: int, l_mm: int, shape: str, i: int) -> dict:
    d, length = d_mm / 1000.0, l_mm / 1000.0
    total = 1500.0 * math.pi / 4.0 * d * d * length
    prop = 0.55 * total
    impulse = prop * 190.0 * 9.80665
    scale, pts = SHAPES[shape]
    burn = scale * (d / 0.038) ** 0.7
    area = sum(0.5 * (a[1] + b[1]) * (b[0] - a[0]) for a, b in zip(pts, pts[1:]))
    f = impulse / (area * burn)
    return {"designation": f"TX{d_mm}-{l_mm}{shape}", "manufacturer": MAKERS[i % 3], "diameter_m": d, "length_m": length, "total_mass_kg": total,
            "propellant_mass_kg": prop, "delays": DELAYS[i % 4], "points": [[t * burn, y * f] for t, y in pts]}


def catalogue(i: int) -> dict:
    return {"certOrg": ORGS[i % 3], "availability": STATES[i % 4], "delayAdjustable": i % 4 == 2}


def records() -> tuple[list[dict], dict[str, dict]]:
    """(library records, what `finder.facts` would give for them)."""
    from rocketstudio.motors import finder
    from rocketstudio.motors.library import make_record
    out, known, i = [], {}, 0
    for d, lengths in SIZES.items():
        for length in lengths:
            for s in SHAPES:
                sid = f"tx{i:04d}"
                m = motor(d, length, s, i)
                out.append(make_record(m, key=f"tc:{sid}", origin="thrustcurve", file=None, licence="free",
                                       source={"kind": "thrustcurve", "simfile_id": sid, "motor_id": f"m{i:04d}", "data_source": "cert"}))
                known[sid] = finder._facts(catalogue(i))
                i += 1
    return out, known


def second_file(rec: dict, source: str = "user") -> dict:
    """Another file of the same motor, as ThrustCurve.org often has."""
    return {**rec, "key": rec["key"] + "b", "source": {**rec["source"], "simfile_id": rec["source"]["simfile_id"] + "b", "data_source": source}}


def install(user_dir) -> int:
    """Write the made-up library into a user data folder as a finished ThrustCurve.org download leaves it (index and catalogue); how many motors."""
    import json
    from pathlib import Path
    from rocketstudio.motors.library import Library
    recs, _ = records()
    lib = Library(Path(user_dir))
    lib.motors_dir.mkdir(parents=True, exist_ok=True)
    lib.tc_dir.mkdir(parents=True, exist_ok=True)
    lib._set_index(recs)
    files = [{"simfile_id": r["source"]["simfile_id"], "motor_id": r["source"]["motor_id"], "catalogue": catalogue(i)} for i, r in enumerate(recs)]
    (lib.tc_dir / "manifest.json").write_text(json.dumps({"files": files, "last_download_utc": "2026-12-01T00:00:00Z"}), encoding="utf-8")
    return len(recs)
