# V-FLT-25 Sport-102 (subsonic, 2.5 s burn)

Comparison-set rocket (T3 item 5), designed in `tools/flight_ref/make_set_cases.py`.

- Motor: `AeroTech_K1000T.eng` (RocketPy repository copy of the manufacturer .eng file); propellant 1.182 kg and total 2.575 kg from its header; burn time = last curve point.
- Airframe (our design, representative): radius 0.051 m, length 2.1 m, 9.0 kg without motor, CG at 52 % of length, slender-rod inertia; 4 fins root 0.18 m, tip 0.08 m, span 0.08 m.
- Drag: synthetic representative Cd(Mach) curve (power off), power on = 0.9 x power off.
- Steady 6 m/s wind from 300 deg; launched into it, short rail (3 m).
