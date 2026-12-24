"""Write the seven extra rockets of the T3 comparison set (V-FLT-21..27). Dev tool.

The 10-rocket set (T3 prompt item 5) = the three validation flights (V-FLT-01..03) + these seven,
chosen to span subsonic/transonic/supersonic and short/long burns, with calm and layered winds:

  V-FLT-21 Calisto           RocketPy's own example rocket (first-simulation guide), M1670 3.9 s
  V-FLT-22 Dart-98           short burn (1.38 s), supersonic: M6400 in a 105 mm airframe
  V-FLT-23 Lazy-75           long burn (12.5 s), low thrust-to-weight: L395 in an 82 mm airframe
  V-FLT-24 Sustainer-75      long burn (11.5 s), supersonic: M650W in an 82 mm airframe
  V-FLT-25 Sport-102         subsonic, 2.5 s burn: K1000T in a heavy 102 mm airframe
  V-FLT-26 Punch-82          short burn (1.19 s), transonic: L2775 in an 82 mm airframe
  V-FLT-27 Dart-75 MD        high altitude, Mach > 2: M2245 minimum-diameter, strong wind shear

Motor curves are RocketPy's copies of manufacturer .eng files (MIT repository); motor masses come
from each .eng header (propellant mass, total mass). Airframes 22-27 are our own designs: masses,
geometry and the drag curve are representative, not of a real vehicle (the comparison needs only
that both engines fly the same inputs). Static margins (RocketPy, t = 0) are kept in 1.5-3.5 cal:
the first draft had V-FLT-25 at 4.49, V-FLT-26 at 5.11 and V-FLT-27 at 0.81 cal; their fin spans
were changed from 0.12 / 0.09 / 0.075 m to 0.08 / 0.06 / 0.10 m (2.70 / 2.39 / 2.81 cal).
The first-draft 3-DOF errors are recorded in results/T3/summary.md.

Usage: python tools/flight_ref/make_set_cases.py <rocketpy-checkout>
"""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "validation" / "cases"

# Representative Cd(Mach) for a fin-stabilised hobby rocket (power off); power on = 0.9 x (base
# drag partly filled by the plume). Synthetic: shape from typical RASAero/OpenRocket outputs.
CD_OFF = [[0.0, 0.55], [0.3, 0.48], [0.6, 0.47], [0.8, 0.50], [0.95, 0.62], [1.05, 0.75], [1.2, 0.72],
          [1.5, 0.62], [2.0, 0.52], [2.5, 0.46], [3.0, 0.42], [4.0, 0.38]]
CD_ON = [[m, round(0.9 * c, 4)] for m, c in CD_OFF]


def eng_masses(path: Path):
    for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = ln.split(";")[0].strip()
        if s:
            h = s.split()
            return float(h[1]) / 1000, float(h[2]) / 1000, float(h[4]), float(h[5])   # dia, len, prop, total
    raise ValueError(path)


def design(cid, name, motor_file, *, r, airframe_kg, length, nose_len, n_fins, root, tip, span,
           atmosphere, elevation, rail, inclination, heading, latitude=32.99, note=""):
    src = MOTORS / motor_file
    dia, mlen, mprop, mtot = eng_masses(src)
    mdry = round(mtot - mprop, 4)
    nozzle = length
    cg = round(0.52 * length, 4)
    i_lat = round(airframe_kg * length ** 2 / 12, 4)
    i_ax = round(0.5 * airframe_kg * r ** 2, 5)
    case = {
        "id": cid, "name": name, "kind": "set",
        "source": "tools/flight_ref/make_set_cases.py (our design; motor curve from RocketPy data); see source.md",
        "environment": {"latitude_deg": latitude, "longitude_deg": -106.97, "elevation_m": elevation,
                        "gravity_m_s2": None, "atmosphere": atmosphere},
        "launch": {"rail_length_m": rail, "inclination_deg": inclination, "heading_deg": heading},
        "rocket": {"radius_m": r, "mass_kg": airframe_kg, "cg_m": cg, "inertia_kg_m2": [i_lat, i_lat, i_ax],
                   "drag": {"power_off": {"mach_cd": CD_OFF}, "power_on": {"mach_cd": CD_ON}},
                   "nose": {"length_m": nose_len, "kind": "von karman"},
                   "fins": [{"n": n_fins, "span_m": span, "root_chord_m": root, "tip_chord_m": tip,
                             "le_root_m": round(length - root - 0.01, 4)}],
                   "rail_buttons": {"upper_m": round(0.55 * length, 4), "lower_m": round(length - 0.05, 4), "angle_deg": 45.0},
                   "parachutes": [{"name": "Drogue", "cd_s_m2": 0.8, "trigger": "apogee", "sampling_rate_hz": 100,
                                   "lag_s": 1.0, "noise": [0, 0, 0]}]},
        "motor": {"kind": "generic", "thrust": {"file": Path(motor_file).name}, "burn_time_s": None, "nozzle_m": nozzle,
                  "interpolation": "linear", "dry_mass_kg": mdry, "dry_inertia_kg_m2": [0, 0, 0],
                  "dry_cg_fwd_of_nozzle_m": round(mlen / 2, 4), "propellant_mass_kg": mprop,
                  "chamber_radius_m": round(0.45 * dia, 4), "chamber_height_m": round(0.9 * mlen, 4),
                  "chamber_cg_fwd_of_nozzle_m": round(mlen / 2, 4), "nozzle_radius_m": round(0.3 * dia, 4)},
    }
    # burn time = last point of the curve (RocketPy's default for .eng files)
    pts = [ln.split(";")[0].split() for ln in src.read_text(encoding="utf-8", errors="ignore").splitlines()]
    pts = [p for p in pts if len(p) >= 2]
    case["motor"]["burn_time_s"] = float(pts[-1][0])
    d = CASES / cid
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, d / Path(motor_file).name)
    (d / "case.yaml").write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
    (d / "source.md").write_text(
        f"# {cid} {name}\n\nComparison-set rocket (T3 item 5), designed in `tools/flight_ref/make_set_cases.py`.\n\n"
        f"- Motor: `{Path(motor_file).name}` (RocketPy repository copy of the manufacturer .eng file); propellant "
        f"{mprop} kg and total {mtot} kg from its header; burn time = last curve point.\n"
        f"- Airframe (our design, representative): radius {r} m, length {length} m, {airframe_kg} kg without motor, "
        f"CG at 52 % of length, slender-rod inertia; {n_fins} fins root {root} m, tip {tip} m, span {span} m.\n"
        f"- Drag: synthetic representative Cd(Mach) curve (power off), power on = 0.9 x power off.\n"
        f"- {note}\n", encoding="utf-8")
    return case


def wind(levels):
    return {"model": "layered", "levels": [{"z_m": z, "wind_speed_m_s": s, "wind_from_deg": d} for z, s, d in levels]}


def main(checkout: str) -> int:
    global MOTORS
    data = Path(checkout) / "data"
    MOTORS = data / "motors" / "cesaroni"

    # ---- V-FLT-21 Calisto: RocketPy's first-simulation rocket, converted to our axis
    d = CASES / "V-FLT-21"
    d.mkdir(parents=True, exist_ok=True)
    for f in ("powerOffDragCurve.csv", "powerOnDragCurve.csv"):
        shutil.copy2(data / "rockets" / "calisto" / f, d / f)
    shutil.copy2(MOTORS / "Cesaroni_M1670.eng", d / "Cesaroni_M1670.eng")
    o = 1.278
    calisto = {
        "id": "V-FLT-21", "name": "Calisto (RocketPy example rocket)", "kind": "set",
        "source": "RocketPy docs/user/first_simulation.rst at v1.13.0 (commit 9bd6ad3); see source.md",
        "environment": {"latitude_deg": 32.990254, "longitude_deg": -106.974998, "elevation_m": 1400.0,
                        "gravity_m_s2": None,
                        "atmosphere": wind([(0, 3.0, 225.0), (1000, 6.0, 240.0), (3000, 10.0, 260.0), (6000, 14.0, 270.0)])},
        "launch": {"rail_length_m": 5.2, "inclination_deg": 85.0, "heading_deg": 0.0},
        "rocket": {"radius_m": 0.0635, "mass_kg": 14.426, "cg_m": o, "inertia_kg_m2": [6.321, 6.321, 0.034],
                   "drag": {"power_off": {"file": "powerOffDragCurve.csv"}, "power_on": {"file": "powerOnDragCurve.csv"}},
                   "nose": {"length_m": 0.55829, "kind": "von karman"},
                   "fins": [{"n": 4, "span_m": 0.11, "root_chord_m": 0.12, "tip_chord_m": 0.06,
                             "le_root_m": round(o + 1.04956, 6), "cant_deg": 0.5}],
                   "tails": [{"top_radius_m": 0.0635, "bottom_radius_m": 0.0435, "length_m": 0.06, "top_m": round(o + 1.194656, 6)}],
                   "rail_buttons": {"upper_m": round(o - 0.0818, 6), "lower_m": round(o + 0.6182, 6), "angle_deg": 45.0},
                   "parachutes": [{"name": "Main", "cd_s_m2": 10.0, "trigger": 800.0, "sampling_rate_hz": 105, "lag_s": 1.5, "noise": [0, 0, 0]},
                                  {"name": "Drogue", "cd_s_m2": 1.0, "trigger": "apogee", "sampling_rate_hz": 105, "lag_s": 1.5, "noise": [0, 0, 0]}]},
        "motor": {"kind": "solid", "thrust": {"file": "Cesaroni_M1670.eng"}, "burn_time_s": 3.9, "nozzle_m": round(o + 1.255, 6),
                  "interpolation": "linear", "dry_mass_kg": 1.815, "dry_inertia_kg_m2": [0.125, 0.125, 0.002],
                  "dry_cg_fwd_of_nozzle_m": 0.317,
                  "grains": {"number": 5, "separation_m": 0.005, "density_kg_m3": 1815.0, "outer_radius_m": 0.033,
                             "initial_inner_radius_m": 0.015, "initial_height_m": 0.12, "cg_fwd_of_nozzle_m": 0.397},
                  "nozzle_radius_m": 0.033, "throat_radius_m": 0.011},
    }
    (d / "case.yaml").write_text(json.dumps(calisto, indent=2) + "\n", encoding="utf-8")
    (d / "source.md").write_text(
        "# V-FLT-21 Calisto (RocketPy example rocket)\n\n"
        "**Source:** RocketPy `docs/user/first_simulation.rst`, tag v1.13.0 (commit 9bd6ad3), MIT licence; drag "
        "curves `powerOffDragCurve.csv` / `powerOnDragCurve.csv` and motor `Cesaroni_M1670.eng` from the RocketPy repository.\n\n"
        "**Conversion to our axis.** Guide axis `tail_to_nose`, origin at the rocket CG, nose tip at 1.278 m: "
        "x = 1.278 - x_guide. CG 1.278; fins 2.32756; tail top 2.472656; nozzle 2.533; rail buttons 1.1962 and 1.8962.\n\n"
        "**Changes from the guide.** (1) The guide downloads a GFS forecast for tomorrow; that needs the network "
        "(ADR-003) and changes every day, so this case uses the standard atmosphere with a fixed layered wind "
        "(225 deg 3 m/s at the ground veering to 270 deg 14 m/s at 6 km). (2) The guide's fins use a NACA 0012 "
        "lift-curve file; our schema has no airfoil option yet (T12), so RocketPy's flat-plate default applies. "
        "Fin cant 0.5 deg kept. Parachute noise removed.\n", encoding="utf-8")

    design("V-FLT-22", "Dart-98 (short burn, supersonic)", "Cesaroni_8634M6400-P.eng", r=0.0525, airframe_kg=8.0,
           length=2.4, nose_len=0.5, n_fins=4, root=0.2, tip=0.08, span=0.12,
           atmosphere=wind([(0, 4.0, 270.0), (1000, 10.0, 270.0), (5000, 18.0, 280.0)]),
           elevation=0.0, rail=6.0, inclination=87.0, heading=90.0, latitude=30.0,
           note="Layered westerly wind 4 to 18 m/s; launched East, downwind.")
    design("V-FLT-23", "Lazy-75 (long burn, low thrust)", "Cesaroni_4937L395-P.eng", r=0.041, airframe_kg=3.0,
           length=2.0, nose_len=0.35, n_fins=3, root=0.15, tip=0.06, span=0.1,
           atmosphere={"model": "standard"}, elevation=300.0, rail=8.0, inclination=88.0, heading=180.0,
           note="Calm standard atmosphere; low thrust-to-weight (about 4.5).")
    design("V-FLT-24", "Sustainer-75 (long burn, supersonic)", "../aerotech/AeroTech_M650W.eng", r=0.041, airframe_kg=4.0,
           length=2.2, nose_len=0.4, n_fins=3, root=0.16, tip=0.06, span=0.09,
           atmosphere=wind([(0, 2.0, 20.0), (3000, 12.0, 30.0)]),
           elevation=1400.0, rail=5.2, inclination=86.0, heading=20.0,
           note="Light northerly wind increasing with height; launched into it.")
    design("V-FLT-25", "Sport-102 (subsonic, 2.5 s burn)", "../aerotech/AeroTech_K1000T.eng", r=0.051, airframe_kg=9.0,
           length=2.1, nose_len=0.4, n_fins=4, root=0.18, tip=0.08, span=0.08,
           atmosphere=wind([(0, 6.0, 300.0), (2000, 6.0, 300.0)]),
           elevation=100.0, rail=3.0, inclination=85.0, heading=300.0,
           note="Steady 6 m/s wind from 300 deg; launched into it, short rail (3 m).")
    design("V-FLT-26", "Punch-82 (short burn, transonic)", "../aerotech/AeroTech_L2775ST-PS.eng", r=0.041, airframe_kg=7.0,
           length=2.3, nose_len=0.4, n_fins=4, root=0.16, tip=0.07, span=0.06,
           atmosphere={"model": "standard"}, elevation=0.0, rail=6.0, inclination=90.0, heading=0.0,
           note="Calm standard atmosphere, vertical launch.")
    design("V-FLT-27", "Dart-75 MD (high altitude, Mach > 2)", "Cesaroni_9977M2245-P.eng", r=0.0405, airframe_kg=3.0,
           length=2.4, nose_len=0.45, n_fins=3, root=0.18, tip=0.06, span=0.1,
           atmosphere=wind([(0, 5.0, 300.0), (3000, 15.0, 290.0), (10000, 30.0, 280.0)]),
           elevation=1400.0, rail=6.0, inclination=88.0, heading=120.0,
           note="Strong wind shear (5 to 30 m/s by 10 km).")
    print("written V-FLT-21..27")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
