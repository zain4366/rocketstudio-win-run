# tools/or_reference (dev-only, GPL-3.0-or-later)

Drives a locally installed OpenRocket 24.12 to generate reference numbers (PLAN 3, option F3: allowed
dev-only; ADR-011). Never shipped, never imported or named by the engine or the app (verify_T11 X1).

- `src/ORReference.java` calls OpenRocket's API: for every example file it writes mass, CG and inertia
  (structure, launch, burnout) for every flight configuration, each motor's mass, length and CG, the
  Barrowman CP and margin at Mach 0.3 / AOA 0, OpenRocket's per-component masses (CM analysis) and the
  apogee of each stored simulation re-run. Because it links OpenRocket, these files are GPL-3.0-or-later.
- `dist/or_reference.jar` is the compiled tool (`build.py`: `javac -proc:none --release 17`, fixed
  timestamps), committed because OpenRocket's own Java runtime has no compiler. `dist/manifest.json`
  holds the SHA-256 of the source it was built from; verify_T11 R1 fails if the source changed since.
- Run by `tools\run_T11.ps1 -Stage reference` (via `tools/run_T11.py reference`). The example `.ork` files
  are read from OpenRocket's own jar at run time and written only to a temporary folder; they are never
  committed (GPL data).

Rebuild after editing the source: `python tools/or_reference/build.py <path to OpenRocket-24.12.jar>`.
