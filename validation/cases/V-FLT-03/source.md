# V-FLT-03 Valetudo (Projeto Jupiter, LASC 2019): measured apogee only

**Source:** RocketPy, `docs/examples/valetudo_flight_sim.ipynb`, tag v1.13.0 (commit 9bd6ad3), MIT licence.
Motor curve `keron_thrust_curve.csv` and RASAero drag tables from the RocketPy repository.

**Conversion to our axis.** Notebook axis `tail_to_nose`, origin at the rocket CG, nose tip at 1.134 m
(this notebook passes the nose position directly, unlike V-FLT-01). x = 1.134 - x_notebook: CG 1.134;
fins 1.134 + 0.906 = 2.040; nozzle 1.134 + 1.024 = 2.158; rail buttons 0.910 (upper), 2.064 (lower).

**Atmosphere.** The notebook's reanalysis call is commented out, so RocketPy's default standard
atmosphere and default (latitude- and height-dependent) gravity apply; the case says the same.

**Measured.** Only the apogee survived (860 m AGL, a rounded value); no time history.
