"""An altimeter log of a flight that was never flown (verify_T23a C1, L1 and the page run): the case's own 6-DOF flight with a known factor on its
drag, sampled as a small barometric altimeter does and written in one maker's file form, so that it goes through the app's own importer."""

from __future__ import annotations

import random

FT = 0.3048
RATE_HZ = 20.0
NOISE_M = 0.25                     # one standard deviation of the height, as of a good barometric sensor
PAD_S = 0.4                        # the clock of the log starts when the altimeter notices the launch


def flight(case: dict, factor: float) -> dict:
    """{t, height_m, speed_m_s, apogee_m} of the 6-DOF flight with this factor on the drag, to 5 s after apogee."""
    import numpy as np
    from rocketstudio.flight import calibrate, module
    inp = calibrate.corrected(calibrate.bare(case["inputs"]), factor)
    fl, _, _ = module.run_6dof(case["design"], case["ml"], case["aero"], case["env"], inp)
    z0 = float(case["env"]["site"]["elevation_m"])
    t = np.arange(0.0, float(fl.apogee_time) + 5.0, 1.0 / RATE_HZ)
    return {"t": t.tolist(), "height_m": [float(fl.z(x)) - z0 for x in t], "speed_m_s": [float(fl.vz(x)) for x in t], "apogee_m": float(fl.apogee) - z0}


def eggtimer(f: dict, seed: int = 0) -> str:
    """The flight as an Eggtimer Quantum's CSV file: seconds, whole feet, feet per second."""
    r = random.Random(seed)
    out = ["T,Alt,Veloc,FAlt,FVeloc,LDA,LowV,Apogee,NO,Drogue,Main"]
    top, said = max(range(len(f["t"])), key=lambda i: f["height_m"][i]), False
    for i, (t, z, v) in enumerate(zip(f["t"], f["height_m"], f["speed_m_s"])):
        if t < PAD_S:
            continue
        apogee = 0
        if i >= top and not said:
            apogee, said = round(z / FT), True
        out.append(f"{t - PAD_S:.2f},{round((z + r.gauss(0.0, NOISE_M)) / FT)},{v / FT:.0f},{z / FT:.0f},{v / FT:.0f},{int(t < PAD_S + 0.06)},0,{apogee},0,0,0")
    return "\n".join(out) + "\n"
