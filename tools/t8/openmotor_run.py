"""Dev-only: run openMotor's own solver on .ric files and print its results as JSON (verify_T8
X1, PLAN 8.4). Runs in the openMotor dev venv (D:\\rocket\\venv-om, made by run_T8.ps1 -Stage
openmotor) with an openMotor checkout on sys.path. openMotor is GPL-3.0: it is never imported by
the app, never bundled and never copied into this repository (docs/licences.md); this script only
calls it.

For a like-with-like comparison of the two solvers each motor is run with the nozzle divergence
half-angle set to 0 (openMotor applies divergence to the whole thrust coefficient, ours to the
momentum term only). openMotor's remaining fixed thrust factors (throat aspect ratio, skin
friction) are reported per motor so that our side can apply the same delivered factor.

Usage: python openmotor_run.py <openMotor checkout> <out.json> <file.ric> [...]
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path


def load_ric(path: Path) -> dict:
    import yaml

    class Loader(yaml.SafeLoader):
        pass
    Loader.add_constructor("tag:yaml.org,2002:python/tuple", lambda ld, n: ld.construct_sequence(n))
    Loader.add_constructor("tag:yaml.org,2002:python/object/apply:uilib.fileIO.fileTypes", lambda ld, n: ld.construct_sequence(n))
    return yaml.load(path.read_text(encoding="utf-8"), Loader=Loader)["data"]


def main(repo: Path, out: Path, files: list[Path]) -> int:
    sys.path.insert(0, str(repo))
    import motorlib  # noqa: F401  (openMotor's library, from the checkout)
    from motorlib.motor import Motor
    commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rows = []
    for f in files:
        data = load_ric(f)
        data["nozzle"]["divAngle"] = 0.0
        m = Motor(data)
        t0 = time.perf_counter()
        res = m.runSimulation()
        dt = time.perf_counter() - t0
        errs = [str(a.description) for a in res.alerts if str(a.level).endswith("ERROR")]
        pc = res.channels["pressure"].getData()
        t = res.channels["time"].getData()
        p_avg = sum(0.5 * (pc[i] + pc[i + 1]) * (t[i + 1] - t[i]) for i in range(len(t) - 1)) / t[-1]
        _, _, gamma, _, _ = m.propellant.getCombustionProperties(p_avg)
        amb = m.config.getProperty("ambPressure")
        cf_ideal = m.nozzle.getIdealThrustCoeff(p_avg, amb, gamma, 0)
        throat, skin = m.nozzle.getThroatLosses(0), m.nozzle.getSkinLosses()
        eff = m.nozzle.getProperty("efficiency")
        rows.append({"file": f.name, "seconds": dt, "errors": errs,
                     "pc_max_Pa": res.getMaxPressure(), "it_Ns": res.getImpulse(), "burn_time_s": res.getBurnTime(),
                     "propellant_mass_kg": res.getPropellantMass(), "isp_s": res.getISP(), "pc_average_Pa": p_avg,
                     "factors": {"efficiency": eff, "throat_aspect": throat, "skin": skin, "cf_ideal_at_average_pressure": cf_ideal,
                                 "delivered_factor": eff * throat * (skin + (1.0 - skin) / cf_ideal)},
                     "config": {k: m.config.getProperty(k) for k in ("burnoutThrustThres", "mapDim", "timestep", "ambPressure")}})
        print(f"{f.name}: Pc,max {rows[-1]['pc_max_Pa'] / 1e6:.4f} MPa, It {rows[-1]['it_Ns']:.2f} N s, "
              f"burn time {rows[-1]['burn_time_s']:.4f} s ({dt:.1f} s){' ERRORS ' + '; '.join(errs) if errs else ''}")
    out.write_text(json.dumps({"openmotor_commit": commit, "python": sys.version.split()[0], "motors": rows}, indent=1) + "\n",
                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), [Path(a) for a in sys.argv[3:]]))
