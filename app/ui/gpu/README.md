# app/ui/gpu

WGSL compute kernels for the 2-D (planar and axisymmetric) finite-volume Euler solver. Spike in T4,
production in T28.

| File | What it is |
|---|---|
| `euler2d.wgsl` | Kernels: local time step, HLLC face fluxes with MUSCL-minmod reconstruction (i and j faces), 2-stage SSP Runge-Kutta updates, residual reduction. f32. |
| `solver.js` | WebGPU host: buffers, pipelines, iteration blocks sized under the Windows GPU watchdog, residual monitoring, stall detection. |
| `cases.js` | Test cases and body-fitted structured grids (Sod tube, quasi-1D nozzle with and without a normal shock, wedge, 15° conical nozzle with a spherical exit cap), boundary conditions, geometry. Runs in the page and in Node. |
| `spike.js`, `index.html`, `spike.css` | T4 driver page: reports both WebGPU adapters, runs the cases and the 25k/100k/200k presets, saves one JSON dump per case through the host window (`app/gpu-spike`). |

Scheme (PLAN 8.10): cell-centred finite volume on a structured grid; axisymmetric in per-radian
form with the radial source p·A (keeps a uniform pressure exact); MUSCL on primitive variables with
minmod, first order at a face if the reconstruction is not positive; HLLC with Davis wave speeds;
characteristic subsonic inflow (total enthalpy, entropy and direction fixed, outgoing invariant from
inside); 2-stage SSP Runge-Kutta; CFL 0.5; local time stepping for steady cases.

The NumPy reference `tools/t4/euler_ref.py` implements the same scheme line by line (f64 or f32);
on the same Sod case the WGSL kernels agree with NumPy f32 to 5e-9 (SwiftShader, cloud test).

Run on the laptop: `tools\run_T4.ps1 -Stage all`. Results: `results/T4/`.
