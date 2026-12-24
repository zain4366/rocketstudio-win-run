# V-FLT-26 Punch-82 (short burn, transonic)

Comparison-set rocket (T3 item 5), designed in `tools/flight_ref/make_set_cases.py`.

- Motor: `AeroTech_L2775ST-PS.eng` (RocketPy repository copy of the manufacturer .eng file); propellant 1.418 kg and total 3.479 kg from its header; burn time = last curve point.
- Airframe (our design, representative): radius 0.041 m, length 2.3 m, 7.0 kg without motor, CG at 52 % of length, slender-rod inertia; 4 fins root 0.16 m, tip 0.07 m, span 0.06 m.
- Drag: synthetic representative Cd(Mach) curve (power off), power on = 0.9 x power off.
- Calm standard atmosphere, vertical launch.
