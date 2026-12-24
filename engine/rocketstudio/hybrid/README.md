# rocketstudio.hybrid

Hybrid motor engine (T19; ADR-019). The pages, Test Data and the hybrid examples are T20.

- **Purpose:** N2O properties (CoolProp), four oxidizer feeds (constant, self-pressurising N2O blowdown with the vapour phase,
  regulated GOX, pressurant-topped N2O), the Dyer injector with SPI and HEM, regression laws with tested ranges, a quasi-steady
  chamber on a precomputed NASA CEA O/F x Pc grid, outputs, N2O hazard flags (guidance) and sizing.
- **Feature IDs:** HYB-01..05, HYB-08, HYB-09 (HYB-06 export and HYB-07 multi-port are T20 / backlog)
- **Modules:** n2o, injector, regression, grid, feeds, motor, results, hazards, sizing, module (pipeline), golden (V-HYB cases)
- **Validation:** validation/cases/V-HYB-01..07; tools/verify_T19.py; PLAN 8.5 (frozen at T19)
- **Conventions:** SI internally; every function implementing a feature has the ID in its docstring (PLAN 9).
