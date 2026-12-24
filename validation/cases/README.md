# validation/cases

One folder per case: `V-<area>-<nn>/` containing `case.yaml` (inputs, tolerances), reference
values or the tool that produces them, and `source.md` (citation).

`case.yaml` files are written as JSON, which is valid YAML 1.2, so every tool reads them with
the Python standard library (no PyYAML dependency). Generate or change thermochemistry cases
with `tools/thermo_ref/make_cases.py`, never by hand.

| Cases | What they check | Reference |
|---|---|---|
| V-THERMO-01..06 | Our CEA wrapper (inputs, stations, units) | NASA CEA RP-1311 example outputs (`reference.json` extracted by `tools/thermo_ref/extract_rp1311.py`) |
| V-THERMO-10..15 | Tc, M, gamma, c*, Isp for LOX/RP-1, LOX/LH2, LOX/CH4, N2O/HTPB, N2O/paraffin, KNSB (KNSB frozen: must be refused, FR-T1-02) | Independent Cantera calculation (`tools/thermo_ref/cantera_ref.py`, dev venv) |
| V-THERMO-20..21 | LOX/RP-1 (4 O/F), LOX/LH2 against a published table | NASA SP-125 (Huzel & Huang 1967), Tables 1-9/1-10, p. 27 (FR-T1-01 decision; open item FR-T1-03) |
| V-THERMO-30 | Custom reactant path (RQ3) | CEA's own database species KNO3(a) |
