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
| V-LIQ-01 | Liquid engine from thrust, Pc, O/F, area ratio: Isp, flows, throat, tanks, helium | Apollo LM ascent engine (NASA handbook, MSC-07230 suppl. 3) |
| V-LIQ-02 | Constant-gamma engine sizing | NASA SP-125 (Huzel & Huang 1967), sample calculations 1-2 and 1-3 |
| V-LIQ-03..04 | Regenerative cooling: a hydrogen tube jacket along its length; a copper channel wall at the throat | RL10A-3-3A (NASA TM-107318, CR-190786); NASA Lewis cylinder (TM X-73665) |
| V-LIQ-05..06 | Turbopump cycle balances; whole engines | NASA TM-107318, MIT 16.512; RL10A-3-3A, J-2, F-1 (NASA SP-8107) |
| V-LIQ-07 | Acoustic modes and the chugging limit | closed forms |
| V-MOC-01 | Prandtl-Meyer function; minimum-length nozzles by the method of characteristics | NACA Report 1135; isentropic flow |
| V-MOC-02..03 | Truncated ideal contours of two cold-flow nozzles | R. Stark, dissertation, RWTH Aachen 2010; arXiv 2007.04704 |
| V-CFD-01 | Flow field solver: shock tube | G. A. Sod, J. Comput. Phys. 27 (1978); exact solution |
| V-CFD-02 | Flow field solver: oblique shock at a wedge | NACA Report 1135 |
| V-CFD-03 | Flow field solver, laminar: Couette flow heated by friction | Schlichting and Gersten, *Boundary-Layer Theory*; exact solution |
| V-CFD-04..05 | Flow field solver: normal shock in a nozzle; choked nozzle | NACA Report 1135 |
