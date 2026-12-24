# Golden tests (QA-01)

`python -m rocketstudio golden run` runs every `validation/cases/*/case.yaml` whose kind has a runner, checks it against the case's independent reference with the case's frozen tolerance, and compares every value stored here (`<case id>.json`) within 1e-9 relative. `tools/verify_T5.py` runs it live, so `tools/verify_all.ps1` runs it before every merge.

- `V-THERMO-10..15, 20, 21, 30`: values measured on the laptop in T1 (`results/T1/cea_grid.json`), seeded by `tools/seed_golden_T1.py`.
- `V-THERMO-01..06`: seeded by the first laptop `golden run --seed-missing` in T5 (no per-value T1 record existed).
- Never edit by hand. A golden value changes only in a task that explains why (failure report or a deliberate, recorded engine upgrade).
