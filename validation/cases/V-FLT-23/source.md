# V-FLT-23 Lazy-75 (long burn, low thrust)

Comparison-set rocket (T3 item 5), designed in `tools/flight_ref/make_set_cases.py`.

- Motor: `Cesaroni_4937L395-P.eng` (RocketPy repository copy of the manufacturer .eng file); propellant 2.218 kg and total 5.706 kg from its header; burn time = last curve point.
- Airframe (our design, representative): radius 0.041 m, length 2.0 m, 3.0 kg without motor, CG at 52 % of length, slender-rod inertia; 3 fins root 0.15 m, tip 0.06 m, span 0.1 m.
- Drag: synthetic representative Cd(Mach) curve (power off), power on = 0.9 x power off.
- Calm standard atmosphere; low thrust-to-weight (about 4.5).
