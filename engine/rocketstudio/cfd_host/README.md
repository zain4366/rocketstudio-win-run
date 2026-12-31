# rocketstudio.cfd_host

The engine's side of the flow fields (CFD-01 to CFD-11, SOL-09; ADR-031 for the nozzle, ADR-032 for the port and the body).

- **Case and result:** `module.py` (inputs, one case from the project's nozzle, solid motor or rocket, the stored result), `case.py` (the block of bytes that goes to the page and back), `post.py` (fields, probes, lines, flow
  lines), `vtk.py`, `monitor.py` (when a run has settled; the page has the same rules in `app/ui/shell/js/cfd/monitor.js`).
- **Solver:** `flow.py` in NumPy with 64 bits. The page runs the same equations on the graphics card with 32 bits (`app/ui/shell/js/cfd/kernels.wgsl`, `solver.js`); verify_T28 and verify_T29 compare them.
- **Meshes:** `mesh.py` (nozzle and plume), `port.py` (grain at an instant of the burn, with the wall that makes gas), `body.py` (outside of the rocket).
- **Sweeps:** `sweep.py` (Mach number after Mach number on one mesh, the drag table, what "Send to Aerodynamics" stores; `aero/flowfield.py` makes the flight's curve of it).
- **Checks:** `known_flows.py` and `golden.py` hold flows with an exact or a published answer (validation cases V-CFD-01 to V-CFD-09).

SI at every boundary; inside a case lengths are in throat radii or calibres and pressures in units of the total or the outside pressure. Every function that implements a feature names its ID (PLAN 9).
