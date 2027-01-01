# NOTICE

This product (codename in `shared/constants.json`) is released under the MIT License (see `LICENSE`), copyright (c) 2026 the app's author.

It is designed to bundle the third-party components listed below. Each is used under its own licence; the full licence texts are shipped in `licenses/` inside the installer (collected in T2 from each package's own files). Versions and sources are recorded in `docs/licences.md`. Components are added to this file in the task that first bundles them; until then the entries describe intended use. Since T2 the installer's `licenses/INDEX.md` lists every bundled Python distribution with its declared licence and licence files (generated at build time, ADR-007).

## Apache-2.0 NOTICE content (must be reproduced)

### NASA CEA (Chemical Equilibrium with Applications)
CEA – Chemical Equilibrium with Applications
Copyright (c) 2025, United States Government as represented by the Administrator of the National Aeronautics and Space Administration.
Licensed under the Apache License, Version 2.0.
Thermodynamic and transport databases (data/thermo.inp, data/trans.inp, data/thermo.lib, data/trans.lib): NASA TP-2002-211556.
RP-1311 example inputs/outputs: NASA RP-1311 Part 2.
In this repository, `validation/cases/V-THERMO-01..06/example*.out` are unmodified copies of CEA's
`test/main_interface/reference_output/` files (v3.3.4 tree, commit 2f79a64), used as test references.

Use of CEA does not imply endorsement by NASA.

### openrocket-database (component parts files)
Bundled since T11 in `data/parts/openrocket-database/`: the `.orc` files of
https://github.com/openrocket/openrocket-database at commit c2e7c29, unmodified, under the Apache License,
Version 2.0 (its `LICENSE` is shipped beside them). Compiled by Dave Cook and the openrocket-database
contributors from manufacturers' catalogue data; each file keeps its own header. The project has no NOTICE
file. `data/materials.json` is derived from its `generic_materials.orc`.

## Bundled components (planned)

| Component | Licence | Copyright holder (from its LICENSE) |
|---|---|---|
| NASA CEA (`cea`) | Apache-2.0 | United States Government as represented by the NASA Administrator |
| RocketPy 1.14.0 | MIT | Giovani Hidalgo Ceotto and RocketPy contributors |
| platformdirs (RocketPy needs it since 1.14.0) | MIT | The platformdirs developers |
| NumPy | BSD-3-Clause | NumPy Developers |
| SciPy | BSD-3-Clause | Enthought, Inc.; SciPy Developers |
| netCDF4-python | MIT | Jeffrey Whitaker |
| pydantic | MIT | Pydantic Services Inc. and contributors |
| matplotlib | Matplotlib License (PSF-based) | Matplotlib Development Team |
| reportlab | BSD-3-Clause | ReportLab Inc. |
| pyserial | BSD-3-Clause | Chris Liechti |
| ezdxf | MIT | Manfred Moitzi |
| scikit-fmm (if used) | BSD-3-Clause | the scikit-fmm team |
| CoolProp (if used) | MIT | Ian H. Bell and other CoolProp developers |
| Tauri | MIT (dual MIT/Apache-2.0) | Tauri Apps Contributors |
| Three.js | MIT | three.js authors |
| uPlot (if chosen) | MIT | Leon Sorokin |
| Plotly.js (if chosen) | MIT | Plotly Technologies Inc. |
| KaTeX | MIT | Khan Academy and other contributors |
| Mediabunny (`mediabunny`; unmodified, source: github.com/Vanilagy/mediabunny, tag v1.66.8) | MPL-2.0 | Vanilagy and contributors |
| Lucide icons | ISC; MIT for Feather-derived icons | Lucide Icons and Contributors; Cole Bemis (Feather) |
| Inter | SIL OFL 1.1 | The Inter Project Authors |
| JetBrains Mono | SIL OFL 1.1 | The JetBrains Mono Project Authors |

The frozen sidecar is built with PyInstaller, whose Bootloader Exception permits distributing the resulting executable under this product's licence.

## Not bundled
OpenRocket, openMotor and RocketCEA (GPL) are not shipped. OpenRocket `.ork` and openMotor `.ric` files are read as data; the user's own `.orc` parts files are read as data beside the bundled openrocket-database snapshot (Apache-2.0, above). The dev-only reference tool `tools/or_reference` (GPL-3.0-or-later, it calls OpenRocket) is never shipped. ThrustCurve.org files are downloaded only at the user's request and keep their own licence. No OpenStreetMap tiles are fetched.
