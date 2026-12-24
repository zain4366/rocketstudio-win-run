# V-FLT-22 Dart-98 (short burn, supersonic)

Comparison-set rocket (T3 item 5), designed in `tools/flight_ref/make_set_cases.py`.

- Motor: `Cesaroni_8634M6400-P.eng` (RocketPy repository copy of the manufacturer .eng file); propellant 4.308 kg and total 7.9190000000000005 kg from its header; burn time = last curve point.
- Airframe (our design, representative): radius 0.0525 m, length 2.4 m, 8.0 kg without motor, CG at 52 % of length, slender-rod inertia; 4 fins root 0.2 m, tip 0.08 m, span 0.12 m.
- Drag: synthetic representative Cd(Mach) curve (power off), power on = 0.9 x power off.
- Layered westerly wind 4 to 18 m/s; launched East, downwind.
