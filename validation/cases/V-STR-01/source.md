# V-STR-01

Citation: D. J. Martin, *Summary of Flutter Experiences as a Guide to the Preliminary Design of Lifting Surfaces on Missiles*,
NACA TN 4197 (1958), NTRS 19930085030, equations 16 and 18 (the criterion); J. K. Bennett, "Fin Flutter Analysis Revisited
(Again)", Apogee Components, *Peak of Flight* newsletter 615 (19 December 2023), pp. 2-8 (the worked example).

Table or figure: no figure; the newsletter's worked example for a trapezoidal fin (thickness 0.125 in, semi-span 3 in, tip chord
2.5 in, root chord 7.5 in, sweep length 4.285 in, shear modulus 600,000 psi, 18,500 ft above sea level) and its results at three
thicknesses. TN 4197's own constant 39.3 psi is equation 18.

How the numbers were read: typed from the PDF's text layer and compared with the page images (T22, 2026-12-23). Units as printed;
the run converts them to SI.

The criterion: (V_f/a)^2 = G / { [24 eps kappa p0 / pi] A^3 / [(t/c)^3 (A + 2)] (lambda + 1)/2 (p/p0) }, A = s^2/S for one exposed
fin, lambda the taper ratio, c the root chord, eps = C_x/c - 1/4 with C_x the centroid's distance behind the root leading edge.
TN 4197 itself fixes eps at 1/4 (eq. 18); the newsletter uses the fin's own value (eq. 16), which lowers the speed for swept fins.

Not used: *Peak of Flight* 291, whose formula carries an error of a factor sqrt(2) that 615 corrects.

Known limits: a screening criterion fitted to missile fins of solid, isotropic material; TN 4197's data and 615's comparison reach
about Mach 1.5. 615 calls a margin below 25 % poor and below 20 % potentially unsafe; those are the defaults here.

Validation of our implementation against this case (verify_T22 F1). The closed form had been evaluated once in a scratch script
when the references were read (within 0.07 %), before the tolerance was written; no engine code existed then.
