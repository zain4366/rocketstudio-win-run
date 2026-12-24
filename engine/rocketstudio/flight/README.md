# rocketstudio.flight

- **Purpose:** RocketPy 6-DOF adapter (pinned, ADR-006) and own vectorised 3-DOF for live apogee.
- **Feature IDs:** FLT-01 to FLT-22
- **Built in:** T3 (baseline), T15, T23
- **Conventions:** SI internally; every function implementing a feature has the ID in its docstring (PLAN 9).

T3 contents:
- `fast3dof.py`: point-mass ascent to apogee (RK4 5/20 ms; rail; Cd(Mach); layered wind; ISA 1976);
  `simulate` (one flight) and `simulate_batch` (numpy, many flights). Method and left-out effects in `METHOD`.
- `atmosphere.py`: US Standard Atmosphere 1976, wind FROM-direction conversion, layered profiles.
- `cases.py`: case-file schema in our axis (x from nose tip, positive aft) and readers for thrust/drag files.
- `rocketpy_adapter.py`: case -> RocketPy objects -> results; `NetworkGuard`; `fast3dof_input` from a case.

Validation cases: `validation/cases/V-FLT-01..03` (measured flights), `-10/-11` (analytic), `-21..27`
(comparison set). Runner: `tools/run_T3.py`; checks: `tools/verify_T3.py`.
