"""rocketstudio.core: shared foundation (T5).

schema       project file schema v1 (SH-03, SH-12)
modules      module registry and declared dependency graph (SH-06, API-01)
state        input hashes; Unsolved / Solved / Stale / Failed (SH-04 engine side)
pipeline     solve with upstream, cache and provenance (SH-06, EXP-03)
store        SQLite run history and cache (EXP-01, EXP-03)
jobs         job id, progress events, cancel (sidecar API)
credibility  credibility records and PLAN 8.13 badges (HLP-07 data)
golden       validation-case regression harness (QA-01)
"""
