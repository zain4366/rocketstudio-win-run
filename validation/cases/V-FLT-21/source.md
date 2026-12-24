# V-FLT-21 Calisto (RocketPy example rocket)

**Source:** RocketPy `docs/user/first_simulation.rst`, tag v1.13.0 (commit 9bd6ad3), MIT licence; drag curves `powerOffDragCurve.csv` / `powerOnDragCurve.csv` and motor `Cesaroni_M1670.eng` from the RocketPy repository.

**Conversion to our axis.** Guide axis `tail_to_nose`, origin at the rocket CG, nose tip at 1.278 m: x = 1.278 - x_guide. CG 1.278; fins 2.32756; tail top 2.472656; nozzle 2.533; rail buttons 1.1962 and 1.8962.

**Changes from the guide.** (1) The guide downloads a GFS forecast for tomorrow; that needs the network (ADR-003) and changes every day, so this case uses the standard atmosphere with a fixed layered wind (225 deg 3 m/s at the ground veering to 270 deg 14 m/s at 6 km). (2) The guide's fins use a NACA 0012 lift-curve file; our schema has no airfoil option yet (T12), so RocketPy's flat-plate default applies. Fin cant 0.5 deg kept. Parachute noise removed.
