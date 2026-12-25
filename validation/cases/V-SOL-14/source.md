# V-SOL-14

Citation: our own solution of the textbook steady-state mass balance of a solid motor (G. P. Sutton and O. Biblarz, Rocket Propulsion Elements,
the section on burning rate and chamber pressure: gas generated = gas discharged, r = a p^n, m = p At / c*), written per segment. No published firing
or worked example of a motor with two propellants was found that gives both propellants' data and a trace (searched 2026-12-24, ADR-026).

Table or figure: none; the expected numbers are computed by `tools/t21a/segment_sum.py`, a separate program that uses only Python's standard library
and imports nothing of rocketstudio. Its text states every equation: closed-form BATES areas, the pressure by bisection, the webs by a fourth-order
Runge-Kutta step that ends on every burnout, the mixture of the streams by mass flow (heat capacity, temperature, gas constant), the ideal thrust
coefficient at the mixture's gamma. `python tools/t21a/segment_sum.py` prints the five stacks and how far halving the time step moves them (<= 1e-5).

How the numbers were read: written by the program into case.yaml with 7 to 8 significant digits. The propellants are made-up performance values
(rate at 5 MPa, exponent, chamber temperature, molar mass, gamma, density); none is a real propellant.

What it covers: equal exponents, different exponents, different gases, three propellants with a combustion efficiency below 1, and a law of two
pressure ranges. What it does not: a firing. The model (streams mix without reacting) has no test data behind it, so a motor of several propellants
stays an ESTIMATE.
