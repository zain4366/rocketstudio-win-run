# V-FLT-27 Dart-75 MD (high altitude, Mach > 2)

Comparison-set rocket (T3 item 5), designed in `tools/flight_ref/make_set_cases.py`.

- Motor: `Cesaroni_9977M2245-P.eng` (RocketPy repository copy of the manufacturer .eng file); propellant 5.309 kg and total 8.182 kg from its header; burn time = last curve point.
- Airframe (our design, representative): radius 0.0405 m, length 2.4 m, 3.0 kg without motor, CG at 52 % of length, slender-rod inertia; 3 fins root 0.18 m, tip 0.06 m, span 0.1 m.
- Drag: synthetic representative Cd(Mach) curve (power off), power on = 0.9 x power off.
- Strong wind shear (5 to 30 m/s by 10 km).
