# rocketstudio.core

- **Purpose:** Shared foundation: project data model, stale-dependency graph, provenance, run store, job system, credibility records and badge logic, golden harness.
- **Feature IDs:** SH-03, SH-04 (engine side), SH-06, SH-12, EXP-01, EXP-03, API-01, QA-01, HLP-07 (data)
- **Built in:** T5
- `schema.py` project file schema v1 (pydantic); `modules.py` registry + declared dependency graph (motor -> flight -> MC -> structures); `state.py` input hashes and Unsolved/Solved/Stale/Failed; `pipeline.py` solve with upstream, cache, provenance, credibility; `store.py` SQLite run history + cache; `jobs.py` job id, progress events, cancel; `credibility.py` PLAN 8.13 badges from `data/credibility/methods.json`; `golden.py` QA-01 harness; `appinfo.py`, `canonical.py`.
- Later tasks register their module solver in `modules.PROVIDERS`, their golden runners in `golden.RUNNER_PROVIDERS` and CLI commands in `cli.main.COMMAND_PROVIDERS`.
