# V-HYB-01

Reference: the closed-form port radius of a single circular port burning at r = a Gox^n with Gox = mdot_ox / (pi R^2) and a
constant oxidizer flow: dR/dt = a (mdot_ox/pi)^n R^(-2n), so R(t) = [R0^(2n+1) + (2n+1) a (mdot_ox/pi)^n t]^(1/(2n+1)) (the
standard space-averaged result; e.g. Sutton and Biblarz, Rocket Propulsion Elements, the hybrid chapter's single-port relation).
The fuel flow is rho_f 2 pi R L r and the fuel burned rho_f pi (R^2 - R0^2) L. The laws are three of data/regression_laws.json
(V-HYB-06) with different exponents; the run uses the engine's constant-flow feed through the pipeline code, default 1 ms step.

Tolerance: T19 prompt, <= 0.5 % (PLAN 8.5, frozen at T19).
