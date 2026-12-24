# rocketstudio.solid

Solid motor (T8): SOL-01 to SOL-08, SOL-10, SOL-11, STR-03 (case part); a propellant per segment and the core Mach
number (T21a): SOL-14, SOL-15. SI internally; every result names its
thermo source and burn-rate source and carries ESTIMATE (no validation against firings yet, PLAN 8.13).

| Module | Does |
|---|---|
| `grains.py` | grain library (SOL-02): BATES, tubular, star, finocyl, moon, C-slot, slotted, end burner, rod-and-tube, custom outlines (from DXF); inhibited faces; signed-distance port maps; closed-form burnback of the four simple shapes |
| `fmm.py` | fast marching (SOL-03): scikit-fmm (shipped), our own code as fallback and cross-check |
| `burnback.py` | perimeter and port area against web from the map, segment and motor tables, contour polylines; cancellable, cached |
| `burnrate.py` | r = a p^n by pressure range, temperature sensitivity, quasi-steady pressure with the range that holds it (SOL-04, SOL-11); library `data/propellants/burn_rates.json` under the PRP-07 guard |
| `thermo_link.py` | combustion properties only through the T7 fallback chain (`rocketstudio.propellants.sources`) |
| `ballistics.py` | ignition fill, quasi-steady march with chamber lag, tail-off; Kn, mass flux, port/throat, port Mach, thrust vac/ambient, Cf, separation flag (SOL-05) |
| `stack.py` | the same ballistics for a motor whose segments hold different propellants: one web per propellant, one chamber pressure, gases mixed by mass flow (SOL-14, ADR-026). With one propellant it agrees with `ballistics.py`, which still solves such motors |
| `bore.py` | what each segment gives (mass, impulse, shares of pressure and Kn) and the core Mach number, port-to-throat ratio and mass flux at its aft end; the guidance alert against the project's limits (SOL-14, SOL-15) |
| `erosive.py` | Mukunda-Paul screening, only with a viscosity (SOL-06) |
| `case.py` | hoop stress, safety factors, bolt and snap-ring retention screening (SOL-07, STR-03) |
| `motor.py`, `sizing.py` | grain definition mode and sizing mode (SOL-01), hot/nominal/cold curves, delivered-performance inputs from the motor |
| `module.py` | project inputs (pydantic) and the pipeline solver "solid" |
| `export.py` | .eng, .rse, .csv, .dxf (SOL-10); readers in `rocketstudio.io` (eng, ric, dxf_min) |
| `jobs.py`, `cli.py`, `project_link.py`, `golden.py`, `checks.py` | job kinds for T9, `python -m rocketstudio solid ...`, loss inputs for the Propellants page, V-SOL runners, reference motors for the checks |
