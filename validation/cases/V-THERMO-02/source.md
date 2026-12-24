# V-THERMO-02 source

- Problem: NASA RP-1311 Example 11 (Gordon & McBride, NASA RP-1311, 1994/1996), input
  `test/main_interface/example11.inp` in github.com/nasa/cea.
- Reference values: `example11.out` (copied here unchanged, sha256 in reference.json), the
  output of NASA CEA's legacy text interface, last regenerated in the CEA repository at
  v3.3.3 (commit 059439a, 2026-08-24). Extracted to SI by `tools/thermo_ref/extract_rp1311.py`.
- Licence: NASA CEA is Apache-2.0; the example files are redistributed with attribution
  (see NOTICE.md).
- What this checks: our Python wrapper (`rocketstudio.thermo`) against the same solver run
  through a different interface: input handling, station mapping and every unit conversion.
  It does not check physics; V-THERMO-10..15 (Cantera) and 20..21 (published tables) do.
- Tolerance: 0.0005 relative (T1 proposal, written before the first run; see case.yaml).
- Also checks viscosity (millipoise -> Pa s), conductivity and Prandtl number.
