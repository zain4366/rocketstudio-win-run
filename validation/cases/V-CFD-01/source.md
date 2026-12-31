# V-CFD-01

Citation: G. A. Sod, "A survey of several finite difference methods for systems of nonlinear hyperbolic conservation laws", *Journal of Computational Physics* 27 (1978), 1-31.

What is compared: density at t = 0.2 on 400 cells with the time step the solver chooses itself. The exact solution of the Riemann problem is worked out in the check
(one equation for the pressure between the waves, solved by Newton's method); it has no table to be read. The positions of the shock and of the contact surface are where the density crosses the
mean of its two sides.

Tolerance: 2 cells for the shock, 3 for the contact surface, 5e-3 for the mean error of the density (PLAN 8.10, as T4).
