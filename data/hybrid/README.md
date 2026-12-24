# data/hybrid

`grids/<pair>.json`: the hybrid thermochemistry grids (HYB-04; ADR-019 decision 6; schema `rocketstudio.hybrid-grid/2`): NASA CEA
results from our own T1 engine for each library hybrid pair on an O/F x Pc grid (Tc, M, gamma, c*, Cf_vac at the reference area
ratio), in four O/F blocks split where solid carbon leaves the chamber, throat and exit (decision 14), written on the laptop by `tools/t19/make_grids.py` (run_T19.ps1 -Stage grids) with the CEA version and the generator's code
hash. Our own computed numbers only; no third-party data file belongs here. verify_T19 G1 checks them against direct CEA.
