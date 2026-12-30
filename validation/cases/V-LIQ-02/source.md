# V-LIQ-02

Citation: D. K. Huzel and D. H. Huang, *Design of Liquid Propellant Rocket Engines*, NASA SP-125, 1967, chapter I, sample calculations (1-2) and (1-3)
(read in the copy at https://rrs.org/wp-content/uploads/2014/01/Huzel-Huang-sp125.pdf; NTRS 19710019929).

What is given: chamber (nozzle stagnation) pressure 1,000 psia, temperature 6,540 R, molar mass 22.67, gamma 1.20, area ratio 12, flow 360.7 lb/s, ambient
14.7 psia; correction factors 0.97 on c* and 0.983 on the sea-level thrust coefficient.

What is compared: c* 5,830 ideal and 5,650 ft/s actual; thrust coefficients 1.5918 and 1.7682 ideal, 1.566 and 1.7424 actual; specific impulse 288.4 and
319.6 s ideal, 275 and 306 s actual; sea-level thrust 99,200 lb; throat 63.4 in2; exit 760.8 in2; exit pressure 9.85 psia, temperature 3,025 R, Mach number
3.43; throat 564 psia and 5,945 R.

Doubtful points
- The actual vacuum thrust is printed as 108,500 lb; the printed flow times the printed 306 s is 110,370 lb. The number contradicts its own page and is left
  out. The actual vacuum thrust coefficient in the book is the actual sea-level one plus the pressure term, so the same loss is taken off both.
- Constant gamma is the book's assumption, not ours: the check runs our constant-gamma relations (rocketstudio.propellants.ideal) through the same sizing
  code the pages use, not CEA.

Tolerance: 1 % on every number. The book's values are read from its own tables with three figures; its steps differ from the closed forms by up to 0.7 %
(exit Mach number).
