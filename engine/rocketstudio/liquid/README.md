# rocketstudio.liquid

Liquid engine (T26; ADR-029). The pages are T27.

- **Purpose:** one solve from a propellant pair and one target to a whole engine: performance, chamber and contour, injector, feed pressures, tanks and pressurant, wall cooling, pump cycle, stability screening and dry mass.
  Every answer is a screening or an estimate and carries that label.
- **Feature IDs:** LIQ-01 to LIQ-08, LIQ-10, LIQ-12 (liquid and hybrid), LIQ-14 to LIQ-17, STR-03 (tanks)
- **Modules:** library (data/liquid and CoolProp), performance, chamber, injector, feed (budget and the coupled solve), tanks, heat (Bartz, Gnielinski, the jacket), film, cycles, stability, drymass, engine (the whole solve),
  module (pipeline inputs), golden (V-LIQ cases)
- **Validation:** validation/cases/V-LIQ-01..07; tools/verify_T26.py; PLAN 8.16
- **Not here:** propellant formulations (PRP-07), impeller or blade geometry (LIQ-09), transients.
- **Conventions:** SI internally, angles in rad; every function implementing a feature has the ID in its docstring (PLAN 9).
