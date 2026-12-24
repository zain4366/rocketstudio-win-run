# V-FLT-24 Sustainer-75 (long burn, supersonic)

Comparison-set rocket (T3 item 5), designed in `tools/flight_ref/make_set_cases.py`.

- Motor: `AeroTech_M650W.eng` (RocketPy repository copy of the manufacturer .eng file); propellant 3.351 kg and total 5.125 kg from its header; burn time = last curve point.
- Airframe (our design, representative): radius 0.041 m, length 2.2 m, 4.0 kg without motor, CG at 52 % of length, slender-rod inertia; 3 fins root 0.16 m, tip 0.06 m, span 0.09 m.
- Drag: synthetic representative Cd(Mach) curve (power off), power on = 0.9 x power off.
- Light northerly wind increasing with height; launched into it.
