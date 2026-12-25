# rocketstudio.aero

Aerodynamics of the rocket model (`rocketstudio.design`): extended Barrowman normal force and CP, drag
build-up against Mach, roll and pitch damping, stability through the burn and dynamic stability.
Built in T12 (ADR-012); T22 adds the rest of AER-01..12.

- **Feature IDs:** AER-01, AER-02, AER-03, AER-05, AER-06, AER-07, AER-08, UX-AE1..AE3, CERT-05 (CP, margin)
- **Method source:** S. Niskanen, *Development of an Open Source model rocket simulation software*, M.Sc.
  thesis, Helsinki University of Technology, 2009/2013 revision (OpenRocket technical documentation),
  chapter 3 and appendix B; J. Barrowman, *The theoretical prediction of the center of pressure*, NARAM-8,
  1966 / TIR-33 (worked examples, `validation/cases/V-AERO-01`); J. Barrowman, *FIN*, NASA Goddard
  X-721-66-162, 1966 (fin lift and roll damping above Mach 1, `validation/cases/V-AERO-05`, ADR-012 decision 15); Mandell, Caporaso & Bengen, *Topics in
  Advanced Model Rocketry* (1973) and Box, Bishop & Hunt (2009) for the dynamic-stability coefficients.
- **Conventions:** SI internally; x from the nose tip, aft positive; angles in radians; every public
  function names its feature ID in its docstring (PLAN 9).

| File | What |
|---|---|
| `geometry.py` | Design → `AeroModel`: body parts, fin sets (MAC, mid-chord sweep, interference counts), tube fins, lugs and rail buttons, reference length and area, surface finish (`data/aero/roughness.json`, Niskanen Table 3.2) |
| `barrowman.py` | Normal-force slope and CP per component (eqs 3.19–3.56), compressibility (Prandtl–Glauert ≤ M 0.9, Busemann on both sides of the fin with the tip's Mach-line loss ≥ M 1.5, Hermite blend), fin–fin and body interference, badges and validity warnings |
| `drag.py` | ISA air (Sutherland viscosity), skin friction with roughness and compressibility, nose/transition/boattail pressure, fin leading/trailing edge, base drag power-off and power-on, lugs and buttons; one row per component |
| `dynamics.py` | Roll forcing (cant) and damping, equilibrium roll rate, pitch damping, corrective and damping moment coefficients, natural frequency, damping ratio, roll–pitch resonance warning |
| `stability.py` | Mass state through the burn, static margin vs time, angle of attack from crosswind, margin at that angle |
| `sweep.py` | One analysis point and sweeps over Mach, α or roll rate; CSV with units (UX-AE2) |
| `module.py` | Entry points used by the sidecar (`api/t12.py`) and `tools/run_T12.py` |

Badges (PLAN 8.13): VERIFIED below M 0.8, α ≤ 10° and length/diameter ≥ 6; ESTIMATE at M ≥ 0.8;
OUTSIDE VALIDATED RANGE otherwise. Multiple fin sets and tube fins are always marked approximate.
