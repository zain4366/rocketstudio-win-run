# rocketstudio.design

Rocket model (T11; ADR-011) and the Rocket Designer's engine (T13; ADR-013). SI units, x from the nose tip, positive aft
(PLAN 9).

- `model.py` DES-01 component tree: types, fields and defaults, positions, normalisation with typed errors; T13 adds
  `hidden`, `locked` and `appearance` (colour, opacity) to every component
- `shapes.py` DES-02 nose and transition profiles (conical, ogive tangent/secant, ellipsoid, power,
  parabolic, Haack LD/LV), clipping, wall thickness, body-of-revolution mass properties
- `fins.py`, `airfoil.py` DES-03 planforms, cross-sections, tabs, fillets, airfoil `.dat` (Selig, Lednicer)
- `massprops.py` DES-05 placement, automatic radii, mass, CG and inertia tensor, overrides, motors
- `checks.py` DES-12 geometry warnings naming the components
- `ork.py` DES-13 OpenRocket `.ork` import with coverage statuses (RQ12)
- `presets.py` DES-06 / CERT-06 parts from the bundled openrocket-database snapshot (read through `data_dir()`) and the
  user's `.orc` files
- `materials.py` DES-04 the materials list of `data/materials.json` (read through `data_dir()`)
- `inputs.py` (T13) pydantic input model `DesignInputs` with quick mode (DES-10); writes only the fields given
- `edit.py` (T13) UX-RD1, RD2, UX-X4, UX-X6 edit commands over immutable snapshots, refusals with reasons, the Add
  palette with disabled reasons, the starter rocket of the new-project wizard
- `scene.py` (T13) DES-08 2-D side and back views in metres (outlines, fin planforms with roll angles, back-view rings)
- `mounts.py` (T13) motor mounts linked to the motor configurations by component id; .ork motor lookup in the library
- `live.py` (T13) DES-09, DES-10, QA-04 the live mass, CG, CP, margin and apogee estimate
- `module.py` the design module's solver, a pipeline provider from T13 (depends on motor_library when the rocket has a
  motor mount)
- `cli.py` (T13) `python -m rocketstudio design import|mass`; T24 adds `export`

T24 (ADR-024):
- `mesh.py` one closed triangle mesh per part from the same shapes as the mass; `meshfiles.py` STL and OBJ; `scene3d.py` what the 3-D
  page draws, a mesh sent once per content
- `interchange.py` what both exchange formats share: safe XML reading with limits, the report that names every loss;
  `rocksim.py` `.rkt`, `rasaero.py` `.CDX1`, each read and written
- `aids.py` DES-11 fins for a margin, a vehicle around a motor, a vehicle for an apogee: proposals, applied as one undo step
- `build.py` DES-14 to DES-16 budgets, margins, iterations, parts list, checklist and log
- `drawings.py` STR-07 what is drawn (fin, nose, wrap, rings, guide, flat pattern, side view); `drawfiles.py` SVG, DXF and the 1:1 PDF

Later: a photo studio, `.ork` export, user presets (PLAN 15).
