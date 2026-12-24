# V-FLT-01 Bella Lui (EPFL Rocket Team, 2020): measured flight

**Source:** RocketPy, `docs/examples/bella_lui_flight_sim.ipynb`, tag v1.13.0 (commit 9bd6ad3), MIT licence.
Measured data: `bella_lui_flight_data_filtered.csv` (EPFL Rocket Team, via the RocketPy repository).
Weather: ERA5 reanalysis extract `bella_lui_weather_data_ERA5.nc` (RocketPy repository).
Motor: AeroTech K828FJ (`AeroTech_K828FJ.eng`, RocketPy repository).

**Conversion to our axis (x from nose tip, positive aft).** The notebook uses `tail_to_nose` with the
origin at the rocket's centre of mass, and places the nose tip at 1.3 + 0.242 = 1.542 m. So x = 1.542 - x_notebook:
CG 1.542; fin root leading edge 1.542 + 0.75 = 2.292; tail top 1.542 + 1.0856 = 2.6276; nozzle
1.542 + 1.1356 = 2.6776; rail buttons 1.442 (upper) and 2.042 (lower).

**Drag.** The notebook builds the rocket with Cd = 0.43 (power on and off) and later assigns
Cd(Mach) tables to `rocket.power_off_drag` / `power_on_drag`. In RocketPy 1.13.0 those attributes are
plain values: the drag used in flight (`power_off_drag_7d`) is set only in the constructor, so the
notebook flies with Cd = 0.43. Our case uses 0.43 so it describes the rocket RocketPy actually flies
(finding recorded in ADR-006). The notebook's table varies between 0.43 and 0.46 over the flight's
Mach range, plus 0.46-0.51 below Mach 0.02.

**Parachute noise.** The notebook adds random pressure noise to the drogue trigger; our case uses none,
so runs are repeatable. Deployment is after apogee, so none of the compared numbers changes.

**References used by verify_T3:** `published.json` (stored notebook outputs), `notebook_rocketpy.py`
(the notebook's own code, re-run with the pinned RocketPy), `measured` above (notebook method:
458.97 m apogee AGL, 90.0 m/s max vertical speed).
