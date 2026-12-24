# T23 results

Source: github-actions · code 5723fd363431 · 2026-12-24T05:53:25

| Check | Result |
|---|---|
| B1 RocketPy's air-brake example (V-FLT-30, FLT-07) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| B2 air-brake control laws (FLT-07) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| S1 staging against the closed form (FLT-05) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| S2 staging bookkeeping, dropped parts (FLT-05) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| S3 OpenRocket's three-stage example (dev-only) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| Z1 unstaged flights as before T23, bit for bit | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| D1 pods and boosters (DES-01) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| G1 KML valid and equal (FLT-11) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| L1 real altimeter logs of every maker (FLT-22) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| L2 re-saved logs give identical traces (FLT-22) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| L3 paired log files (FLT-22) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| L4 tracker tracks (FLT-22) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| W1 HRRR profile equal to the source file, flown offline (FLT-02) | FAIL: online.json measured in 'github-actions-online', only 'laptop-online' counts |
| W2 GFS, ERA5, sounding, terrain (FLT-02) | FAIL: online.json measured in 'github-actions-online', only 'laptop-online' counts |
| W3 refusals and hosts (FLT-02, ADR-003) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| E1 magnetic declination, WMM2025 (FLT-20) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| E2 Coriolis and geodesy (FLT-08) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| A1 avionics export (FLT-21) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| C1 flight comparison (FLT-13) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| T2 simulation table (FLT-14) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| Q1 sequence of events (FLT-19) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| M1 module and API | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| X2 three-stage example (SH-09) | FAIL: engine.json measured in 'github-actions', only 'laptop' counts |
| P1 page run: T23 IDs and features, 0 console errors | FAIL: results/T23/ui.json not measured yet (laptop: tools\run_T23.ps1 -Stage all) |
| P2 page switch < 150 ms on every new tab | FAIL: results/T23/ui.json not measured yet (laptop: tools\run_T23.ps1 -Stage all) |
| P3 contrast in four themes | FAIL: results/T23/ui.json not measured yet (laptop: tools\run_T23.ps1 -Stage all) |
| P4 keyboard reachable | FAIL: results/T23/ui.json not measured yet (laptop: tools\run_T23.ps1 -Stage all) |
| O1 offline capture of the page run | FAIL: capture of the page run not made (laptop: tools\run_T23.ps1 -Stage all) |
| X1 case V-FLT-30, pinned logs, WMM2025 | PASS: 1 case, 11 pinned logs (5 in the repository, MIT), WMM2025 |
| K1 one way out, buttons as ADR-003 lists them | FAIL: ADR-003 does not list weather.hrrr with noaa-hrrr-bdp-pds.s3.amazonaws.com; ADR-003 does not list weather.gfs with noaa-gfs-bdp-pds.s3.amazonaws.com; ADR-003 does not list weather.era5 with storage.googleapis.com; ADR-003 does not list weather.sounding with mesonet.agron.iastate.edu (+1 more) |
| Q2 carry-overs and frozen rows | FAIL: crashed: FileNotFoundError: [Errno 2] No such file or directory: 'D:\\a\\rocketstudio-win-run\\rocketstudio-win-run\\PLAN.md' |
| T1 only laptop measurements count | FAIL: engine.json from 'github-actions' (only 'laptop' counts); online.json from 'github-actions-online' (only 'laptop-online' counts); ui.json not measured |
| H2 results current | PASS: metrics 5723fd363431 vs code 5723fd363431 |
