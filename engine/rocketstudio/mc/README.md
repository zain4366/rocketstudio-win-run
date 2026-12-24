# rocketstudio.mc

- **Purpose:** Monte Carlo dispersion, ellipses, convergence, sensitivity.
- **Feature IDs:** MC-01 to MC-08
- **Built in:** T16 (MC-01, MC-02, MC-03, MC-05, MC-08), T21 (sensitivity, correlated inputs, Latin hypercube)
- **Conventions:** SI internally; every function implementing a feature has the ID in its docstring (PLAN 9).
- **Decisions:** docs/adr/ADR-016-monte-carlo.md

T16 contents:
- `params.py`: the stochastic-input table (MC-01): 12 parameters, scale (factor) or delta (added amount), normal, uniform
  or custom; defaults, some relative to the rocket; `resolve` against the solved project.
- `sampling.py`: per-run seed = SHA-256(master, index); one PCG64 stream per (run, parameter); truncated factors.
- `perturb.py`: a run's draws applied to the environment, the rail, T15's `project_adapter.Variant` and the flight inputs.
- `stats.py`: statistics table, ellipses (Mahalanobis radii 1, 2, 3, 2.4477), exact field fit by whitening, convergence,
  histograms.
- `runner.py`: one run (`run_one`), the case file, the warm persistent pool of engine processes with a watchdog
  (`WorkerPool`), serial and pooled runs assembled by run index (bit-identical for any pool size).
- `module.py`: `McInputs` (AsGiven), the pipeline provider (`solve`: reuse by case key, cancel keeps runs, resume), the
  read-time field and ceiling checks, the Flight page's ±1σ.
- `crosscheck.py`: development only, never used by the app: the same dispersion flown by RocketPy 1.13.0's own
  MonteCarlo (verify_T16 R1), with RocketPy's plotting blocked and counted.

Sidecar routes: `rocketstudio.api.t16` (`/v1/mc/*`). Runner: `tools/run_T16.py`; checks: `tools/verify_T16.py`.
