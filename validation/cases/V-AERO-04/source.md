# V-AERO-04

Citation: M. Tucker and S. H. Maslen, *Turbulent Boundary-Layer Temperature Recovery Factors in Two-Dimensional Supersonic Flow*,
NACA TN 2296 (1951), NTRS copy.

Table or figure: Table I (recovery factor for Prandtl numbers 0.65, 0.70, 0.75, velocity-profile parameter N = 5, 7, 9, 11 and Mach
numbers 0, 3, 6, 10) and equation 19, r = Pr^[(N + 1 + 0.528 M^2)/(3N + 1 + M^2)], which the report gives as its approximation.

How the numbers were read: typed from the PDF's text layer (T22, 2026-12-23); equation 19 evaluated against all 48 values differs
by at most 1.04 %, which also shows that no table value was misread by more than that.

The identities (total temperature, recovery temperature, laminar r = Pr^(1/2)) are the perfect-gas energy equation and the classical
flat-plate results the report starts from.

Validation of our implementation against this case (verify_T22 H1). Screening only: the heating result assumes a wall that has
reached the recovery temperature (no heat capacity, no conduction, no radiation), which is an upper bound for a short flight.
