# V-LIQ-01

Citation: NASA Manned Spacecraft Center, *Apollo Operations Handbook / LM-9 systems, Main Propulsion*, drawings and notes MP-1 to MP-22
(https://www.nasa.gov/wp-content/uploads/static/history/alsj/LM09_Main_Propulsion_ppMP1-22.pdf); *Apollo 16 Mission Report, Supplement 3: Ascent Propulsion
System Final Flight Evaluation*, MSC-07230 suppl. 3 (NASA NTRS 19740024141); C. E. Humphries and R. E. Taylor, *Apollo Experience Report: Ascent Propulsion
System*, NASA TN D-7082, 1973 (NTRS 19730010173).

What is given to the engine: thrust 3,500 lb in vacuum, chamber pressure 120 psia, mixture ratio 1.6, area ratio 45.6, propellants N2O4 and Aerozine-50 at
70 F, tank pressure 184 psia, 3,217 lb and 2,011 lb of propellant, 0.5 ft3 of ullage in each tank, two helium bottles of 3.35 ft3 at 3,050 psia and 70 F
(handbook, MP-2 to MP-10); densities 90.21 and 56.39 lb/ft3 (MSC-07230). Nothing of the engine's efficiency is given: the default c* and nozzle
efficiencies are used as for any new design.

What is compared: specific impulse 311.8 s and throat area 16.44 in2 (MSC-07230); flows 6.9 and 4.3 lb/s, exit diameter 31 in, tank volume 36 ft3 each,
6.5 lb of helium in each bottle (handbook).

Doubtful points
- The handbook's flows are printed with two figures (0.7 % and 1.2 % of rounding); the tolerance of 3 % covers it.
- The handbook gives 120 psia, flights measured 122 to 124 psia: the throat's 5 % carries that difference.
- The pressure at which the helium bottle stops feeding the regulator is not printed; 300 psia (1.6 times the tank pressure) is assumed. The check only asks
  that the 13 lb loaded lie between the isothermal and the adiabatic estimate, which are 40 % apart.

Tolerance: specific impulse, flows, tank volume and bottle mass 3 %; throat area and exit diameter 5 %. Proposed in the commit "T26: checks", before any engine
code: 3 % is the spread of delivered specific impulse among engines of one kind around a preliminary estimate (default efficiencies), so a wrong exhaust
state, a wrong unit or a wrong pair of propellants fails.
