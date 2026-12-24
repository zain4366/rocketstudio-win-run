# data

Bundled libraries. Every record carries a `source`; rules files carry `date` and `source` (PLAN 9).

- `propellants/` performance data only (PRP-07): ingredients and propellant pairs (T1, T7)
- `materials.json` structural, fabric and line materials with densities, each with its source (T11, built by `tools/t11/make_materials.py`)
- `parts/openrocket-database/` pinned, unmodified snapshot of the openrocket-database parts files with their Apache-2.0 licence (T11, ADR-011; see its SNAPSHOT.md)
- `recovery/shear_pins.json` nylon shear-pin single-shear strengths and their environmental factors, each with its source (T14, STR-09)
- `regression_laws.json` hybrid regression laws with tested flux ranges (T19)
- `rules/cert_rules.json` organisation certification rules (NAR, TRA): levels with their motor classes and what each level usually needs, every entry dated and sourced; editable (T17, CERT-01)
- `help/` offline help (T17, HLP-01/02/05): methods pages, glossary, bibliography, About (network exceptions word for word from docs/offline.md)

No third-party thrust curves are bundled. The only third-party parts data is the openrocket-database snapshot above, under its own Apache-2.0 licence (docs/licences.md).
