# V-FLT-10 Vacuum vertical constant-thrust burn (analytic)

Closed form (vertical, constant gravity g, constant thrust F over t_b, linear mass loss, no drag):

    m(t) = m0 - mdot t,  mdot = m_p / t_b,  ve = F / mdot
    v(t) = ve ln(m0 / m) - g t
    h(t) = ve t - g t^2 / 2 - ve (m / mdot) ln(m0 / m)
    coast: apogee = h_b + v_b^2 / (2 g) at t_b + v_b / g

F = 2000 N, m0 = 20 kg, m_p = 5 kg, t_b = 4 s, g = 9.80665 m/s^2 (both engines given constant g).
"Drag-free" is Cd = 0 in both engines (RocketPy keeps its standard atmosphere, which then exerts no
force: the rocket has no aerodynamic surfaces). RocketPy also includes Earth rotation (Coriolis);
at the equator on a vertical flight this changes the apogee by far less than the 0.1 % tolerance.
The 1 m vertical rail obeys the same 1-D equation as free vertical flight.

Quantities checked (verify_T3 F3, 0.1 %): burnout altitude, burnout speed.
