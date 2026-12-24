# rocketstudio.mc

- **Purpose:** Monte Carlo dispersion, ellipses, convergence, sensitivity.
- **Feature IDs:** MC-01 to MC-09
- **Built in:** T16 (MC-01, MC-02, MC-03, MC-05, MC-08), T21 (MC-04 sensitivity, MC-06 motor rows and the split by source,
  MC-07 correlated inputs and Latin hypercube, MC-09 auto-stop)
- **Conventions:** SI internally; every function implementing a feature has the ID in its docstring (PLAN 9).
- **Decisions:** docs/adr/ADR-016-monte-carlo.md, docs/adr/ADR-021-mc-advanced-throat-erosion.md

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

T21 contents (ADR-021):
- `sobol.py` (MC-04): the Sobol design (A, B, A_B^g blocks), Saltelli 2010 first-order and Jansen 1999 total indices with a
  pooled variance, on outputs centred on their mean, and percentile bootstrap intervals, grouped (correlated) inputs; the Ishigami
  function (V-MC-01).
- `design.py` (MC-07): Latin hypercube with per-column permutation streams and the truncated inverse CDF; Iman-Conover rank
  correlation with rank-space refinement; `MC_CORRELATION_INVALID` / `MC_CORRELATION_NOT_PSD`.
- `autostop.py` (MC-09): the PLAN 8.9 rule on the contiguous prefix of runs by index, the stop mark, the pool drain.
- `propulsion.py` (MC-06): motor rows from the TST-07/TST-08 records and the grain temperature, the joint motor block, the
  per-run solid re-solve, the split by source and the linearised estimate.
- `sampling.py`, `runner.py`, `module.py`: the design kinds ("mc_design": explicit, matrix, sobol), the drain registry, the
  T21 inputs (`sampling`, `correlation`, `auto_stop`, `propulsion`, `sensitivity`); absent, a T16 project is solved as before.

Sidecar routes: `rocketstudio.api.t21` (`/v1/mc/advanced`, `/v1/mc/correlation/check`). Runner: `tools/run_T21.py`; checks:
`tools/verify_T21.py`.
