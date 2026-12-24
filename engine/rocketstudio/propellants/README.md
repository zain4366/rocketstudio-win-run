# rocketstudio.propellants

- **Purpose:** The thermo module of the project pipeline (T5); from T7 the propellant library, custom propellants, fallback chain, sweeps, delivered-performance loss build-up. Performance data only (PRP-07).
- **Feature IDs:** PRP-01, PRP-02 through the pipeline (T5); PRP-01 to PRP-08 (T7)
- **Built in:** T5 (`module.py`, `golden.py`), T7
- `module.py`: input model (schema order), solver over `rocketstudio.thermo.rocket`, engine versions, credibility record. `golden.py`: QA-01 runners for the V-THERMO cases.
