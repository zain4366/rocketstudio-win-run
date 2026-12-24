# tools/or_aero_reference (dev-only, GPL-3.0-or-later)

Drives a locally installed OpenRocket 24.12 to generate the drag reference T12 needs (PLAN 3, option F3:
allowed dev-only; ADR-012). Never shipped, never imported or named by the engine or the app (verify_T12 X1).
Kept apart from `tools/or_reference` (T11), whose source and manifest are in T11's code hash.

- `src/ORAeroReference.java` calls OpenRocket's API: for every example file and every flight configuration,
  the zero-angle drag coefficient on a Mach grid (0.05 to 3), total and axial, its friction, pressure and base
  parts, the same per component (OpenRocket's force analysis), and each component's CN_alpha and CP at
  Mach 0.3. OpenRocket 24.12's aerodynamic calculator has no thrust input, so it has one drag curve for
  power on and power off; the file says so (`power_on_same_as_off`).
- `dist/or_aero_reference.jar` is compiled by `build.py` (`javac -proc:none --release 17`, fixed timestamps)
  against the OpenRocket-24.12.jar release asset and committed, because OpenRocket's own Java runtime has no
  compiler. `dist/manifest.json` holds the SHA-256 of the source it was built from; verify_T12 R1 fails if
  the source changed since.
- Run by `tools\run_T12.ps1 -Stage reference` (via `tools/run_T12.py reference`). The example `.ork` files are
  read from OpenRocket's own jar at run time and written only to a temporary folder; never committed.

Rebuild after editing the source: `python tools/or_aero_reference/build.py <path to OpenRocket-24.12.jar>`.
