# V-AERO-05

NACA RM A8E05 (Vincenti, Van Dyke and Matteson, 1948), wing U-2 at Mach 1.53; NACA Report 1135 (1953), oblique shock and expansion; linear supersonic theory

Vincenti, W. G., Van Dyke, M. D. and Matteson, F. H., *Investigation of Wing Characteristics at a Mach Number of 1.53. II - Swept Wings
of Taper Ratio 0.5*, NACA RM A8E05 (1948), wing U-2: Table I (plan form) and Table II (lift-curve slope), with exact shock-expansion
theory (NACA Report 1135, 1953) and linear supersonic theory beside it.

Why this case exists: until 2026-12-23 the fin lift above Mach 1.5 followed Niskanen 2013 eqs. 3.41-3.49 as printed, and came out at about
half of every reference here (FR-T12-01).

**The method's own source.** Niskanen's reference [20] is Barrowman, J. S., *FIN, A Computer Program for Calculating the Aerodynamic
Characteristics of Fins at Supersonic Speeds*, NASA Goddard X-721-66-162 (April 1966), https://ntrs.nasa.gov/citations/19660021056. FIN gives
each strip of a fin six regions: three at the inclinations +leading-edge wedge - alpha, -alpha, -trailing-edge wedge - alpha, and three
at the same with + alpha (eqs. 33a-33f, about pp. 10-11). Its strip lift is the sum of all six with opposite signs (eq. 8, p. 5, and the
program listing): both sides of the fin carry lift. Its K3 has a term -12 M^2 (eq. 2c, p. 4), and the pressure behind the Mach line from
the tip is halved (pp. 5 and 13). Niskanen 2013 p. 30-31 simplifies this to a flat plate, but multiplies one side's pressure
coefficient by the area once (eqs. 3.45-3.49), leaves out the tip correction (he says so) and prints K3 without -12 M^2.

**Wind tunnel.** Wing U-2: span 6.000 in, root chord 2.000 in, taper ratio 0.5, aspect ratio 4, unswept midchord line, 5 % thick isosceles
triangle section, Reynolds number 0.75 million on the mean chord. Lift-curve slope 0.0560 per degree measured, 0.0562 by the report's
own linear theory. NACA TN 2100 (Vincenti 1950, p. 9) confirms the agreement for its unswept wings of aspect ratio 2 to 6.

**Exact flat plate.** Oblique shock below, Prandtl-Meyer expansion above. The third-order coefficient of the isentropic expansion,
differentiated numerically at 40 digits, equals K3 with the term -12 M^2 to 7 digits at Mach 1.5, 2 and 3, and not K3 without it.

**Linear theory.** Rectangular wing 4/beta (1 - 1/(2 A beta)) and triangular wing with a supersonic leading edge 4/beta: closed forms.
Swept fins: the wave equation of linear theory marched numerically by tools/t12/linear_fin_theory.py, which reproduces the closed
forms within 1 % (its own tests) and the report's 0.0562. This is our own calculation, not a published table.

How the numbers were read (2026-12-23): the NASA and NACA reports through a web reader of the PDFs' text layers (OCR), asking for the value,
its table and its page; the scanned pages were not seen. U-2's plan form and both slopes were asked for twice and agree. Niskanen's
equations were read in the published PDF itself. The owner should compare wing U-2's row and FIN's eqs. 2c, 8 and 33 with the scans once.
