# V-NOZ-02

G. P. Sutton and O. Biblarz, Rocket Propulsion Elements, 7th ed., Wiley 2001, Table 3-4 'Data on Several Bell-Shaped Nozzles' (lengths in throat radii; half angles at the inflection point and at the exit in degrees).

How the table was read (T9, 2026-11-12): not from the book. Two independent web copies of the 7th edition text print the
same numbers: a full-text copy of the book, and Table 5.1 of an open-access paper that reproduces Table 3-4 with the credit
to Sutton and Biblarz (International Journal of Science and Research, vol. 7 issue 7, 2018, paper ART20183795). Footnote of the
table: "The length is given in dimensionless form as a multiple of the throat radius, which is one."

One printed value is not counted: the 60 % bell length at area ratio 25 is printed 9.96 in both copies. The table defines the
length as a percentage of the 15 degree cone of the same area ratio, which the table gives as 14.93, so 60 % is 8.96; the other
five bell lengths all equal their percentage of the cone length to the printed figure. This was decided before any contour code
was written (tools/verify_T9.py, N1) and is reported with every run.

The angles are called "approximate" by the source (read from its Figure 3-14). The check measures the angles on the generated
contour (finite differences at the inflection point and at the exit), so it tests the construction; the angle data the app
interpolates is this same table (data/nozzle/rao_angles.json).

Open: the owner should compare the 18 numbers with a printed copy (any edition from the 7th on) once.
