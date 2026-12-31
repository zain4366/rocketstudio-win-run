# V-LIQ-03

Citation: M. Binder, T. Tomsik and J. P. Veres, *RL10A-3-3A Rocket Engine Modeling Project*, NASA TM-107318, 1997 (NTRS 19970010379), Appendix D (cooling
jacket) and Table 6.1.1; ground test of engine P2087, run 2.01, 4 October 1991: M. Binder, *An
RL10A-3-3A Rocket Engine Model Using the Rocket Engine Transient Simulator (ROCETS) Software*, NASA CR-190786, 1993 (NTRS 19950017370), test point 1 (also Figures D-6 to
D-8 of TM-107318).

What is given: chamber pressure 472.35 psia, mixture ratio in the chamber 5.70, thrust 16,603 lb, hydrogen flow 580.6 gpm of 4.337 lb/ft3 hydrogen, entering the
jacket at 58 R and 1,026 psia; 347 stainless tubes of 0.013 in wall. 180 short tubes carry the hydrogen from below the throat to the exit, 180 long tubes
bring it back through the throat to the injector; the hot wall is the tubes' crowns.

Added after the checks, while building (ADR-029, "Settled while building"): four more printed facts of the same report, no change of any reference value or limit.
- Gas area ratios at 16 stations from Table E1. The figure's inner line gives a throat of 2.66 in radius; the real one is 2.47 in, because a silver insert
  stands in the tubes there.
- Coolant volume of the jacket, 966.1 in3 (Table 2.4.1; "971.8 from prints" in the volume table). Tube heights read from Figure D-1 give 1,670 in3, so the figure's
  gap is not the passage alone. All heights are scaled by one factor (0.62) that gives the printed volume.
- The gas sees 112 degrees of a tube's crown (section D.6.2). The crowns must close the wall between neighbours, so the arc is 1.18 times the tube's width. Check: P&W's
  own flux curve of Figure D-4, integrated over the wall with this factor, gives 8,280 Btu/s; the test needs 8,285. The "effective surface area 7200 in2" of Table 2.4.1 is not used:
  the drawn fluxes over that area would give half as much heat again as the test measured.
- Roughness of the tubes, 4.6e-5 in (Appendix G).

How the numbers were read: the inner and outer radius of the tubes along the axis were read by us from the scan of Figure D-1 of TM-107318 (about 0.05 in of reading
error on radii, 0.2 in on the axis), the throat radius 2.47 in and chamber radius 5.13 in from its text. The flow passage of a tube is a rectangle between two
half circles as wide as its share of the circumference.

What is compared: the temperature rise of the hydrogen against the engine test, 439.32 - 58 R; the hottest wall and the greatest flux against the mean of the
three predictions drawn in Figures D-4 and D-5 (P&W about 2,000 R and 19.0, RTE 2,050 R and 20.8, the report's own 1,870 R and 19.8 Btu/in2 s).
Wall temperature and local flux were never measured on this engine.

Doubtful points
- The report multiplies its hot-gas coefficient by 1.08 to meet the test. We do not: our equation is judged as published.
- The jacket's pressure drop (226 psi in the test) is printed with the result and not judged: it depends on the third power of a tube height read from a small
  figure.

Tolerance: coolant rise and hottest wall 15 %, greatest flux 20 %, proposed in the commit "T26: checks". The report calls 10 to 20 % the state of the art for
such predictions, engines of the same type differ by about 10 % in heat pick-up, and its three predictions are 9 % apart.
