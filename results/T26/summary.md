# T26 results

Source: github-windows · code 377e8881c1c9 · 2027-01-01T17:58:19

| Check | Result |
|---|---|
| L1 Apollo LM ascent engine (V-LIQ-01) | PASS: 8 numbers, worst mdot_fuel_kg_s +2.33 % of 3 % allowed; Isp 305.9 s (published 311.8); helium loaded lies between the two estimates (4.6 to 7.7 kg) |
| L2 Huzel and Huang sample calculations (V-LIQ-02) | PASS: 18 printed numbers, worst mach_exit -0.72 % of 1 % allowed |
| L3 one sizing target at a time (LIQ-02) | PASS: 3 designs, each found from 5 targets: worst 6.7e-16 (<= 1e-06) |
| L4 coupled solve and mass balance (LIQ-03) | PASS: 32 designs of 8 propellant pairs converged: mass balance worst 8.3e-10 (<= 0.001); two impossible feeds refused |
| L5 injector, feed, tanks, pressurant (LIQ-05, 06, 10, STR-03) | PASS: 65 numbers of 6 injector elements, valves, tanks and pressurants agree with the formulas worked out here |
| H1 RL10A-3-3A cooling jacket (LIQ-14, V-LIQ-03) | PASS: coolant rise 187 K (test 212), hottest wall 1144 K (published predictions 1096), greatest flux 27.9 MW/m2 (32.5); worst coolant_rise_K -11.60 % of 15 % allowed; jacket pressure drop 41 psi (test 226, not judged) |
| H2 NASA Lewis channel-wall cylinder (LIQ-14, V-LIQ-04) | PASS: throat wall 819 K (published 778), flux 48.4 MW/m2 (54); worst flux_W_m2 -10.31 % of 20 % allowed |
| H3 heat balance and station convergence | PASS: 4 chambers: heat balance worst 4.4e-16 (<= 0.001); stations doubled worst 0.25 % (<= 1 %) |
| H4 film cooling (LIQ-15) | PASS: 24 points equal the published formulas; 10 % of film: wall 1014 to 487 K, Isp 300.7 to 264.6 s |
| C1 pump and turbine power at every point (LIQ-17) | PASS: 47 points of 5 cycles: pump power identity worst 0.0e+00 (<= 1e-09), turbine against pumps worst 7.0e-12 (<= 0.001) |
| C2 published cycle power balances (LIQ-17, V-LIQ-05) | PASS: 8 numbers of the RL10A-3-3A cycle table and 2 of the MIT example, worst RL10 fuel_pump_2_W -4.77 % of 5 % allowed |
| C3 published expander and gas-generator engines (LIQ-17, V-LIQ-06) | PASS: RL10A-3-3A at 5 test points, J-2 and F-1: worst J-2 oxidizer_pump_W -3.89 % of 5 % allowed |
| C4 cycle limits, labels, no geometry (LIQ-17, LIQ-09) | PASS: 3 impossible cycles refused with a reason; 'screening: not turbomachinery design' on all 5; no turbomachinery geometry among 300 keys |
| S1 acoustic modes and chugging (LIQ-12) | PASS: 34 frequencies and limits agree with the closed forms (modes 1e-09, chugging 0.001); liquid and hybrid; flags as they should be |
| S2 expansion and separation flags (LIQ-07) | PASS: 6 altitudes: expansion, Summerfield and Schmucker flags as worked out here |
| M1 dry mass and the vehicle's budget (LIQ-16, DES-14) | PASS: LM ascent 142 kg (published 91); RL10A-3-3A 162 kg (published 141); J-2 1955 kg (published 1579); in the vehicle's budget as 'rough estimate' |
| A1 API and command line | PASS: 19 features answered |
| V1 golden cases | PASS: V-LIQ-01 to V-LIQ-07 pass |
| Z1 projects as before T26, bit for bit | FAIL: solid: BATES x3 result: differs; solid: Finocyl result: differs; solid: Moon result: differs; solid: Star result: differs (+3 more) |
| P1 time of a full solve | PASS: 2.15 s for a full solve (<= 15 s) |
| K1 nothing reaches out | PASS: 18 engine files import no network module |
| Q2 frozen rows, ADR-029, sources | FAIL: crashed: FileNotFoundError: [Errno 2] No such file or directory: 'D:\\a\\rocketstudio-win-run\\rocketstudio-win-run\\PLAN.md' |
| H  results current | PASS: metrics 377e8881c1c9 vs code 377e8881c1c9 |
