# V-OPT-01

Citation: W. Hock and K. Schittkowski, *Test Examples for Nonlinear Programming Codes*, Lecture Notes in Economics and Mathematical Systems 187, Springer, 1981, doi 10.1007/978-3-642-48320-2: problem 35 (Beale), problem 43
(Rosen and Suzuki) and problem 71. The book itself was not opened: problem 43 with its optimum -44 at (0, 1, 2, -1) was read in the SAS/IML user's guide, "Nonlinear Optimization Examples", problem 71 with its optimum at
(1, 4.74299963, 3.82114998, 1.37940829) in the documentation of Ipopt. The optimum 1/9 of problem 35 and the value 17.0140173 of problem 71 follow from the formulas below and are worked out again in the case.

- 35: least 9 - 8 a - 6 b - 4 c + 2 a^2 + 2 b^2 + c^2 + 2 a b + 2 a c with a + b + 2 c <= 3 and nothing below 0. Optimum 1/9.
- 43: least a^2 + b^2 + 2 c^2 + d^2 - 5 a - 5 b - 21 c + 7 d with a^2 + b^2 + c^2 + d^2 + a - b + c - d <= 8, a^2 + 2 b^2 + c^2 + 2 d^2 - a - d <= 10 and 2 a^2 + b^2 + c^2 + 2 a - b - d <= 5. Optimum -44.
- 71: least a d (a + b + c) + c with a b c d >= 25, a^2 + b^2 + c^2 + d^2 = 40 and everything from 1 to 5. Optimum 17.0140173.

What is compared: the same code that optimises a rocket (`rocketstudio.opt.optimise`), with these formulas in the place of the flight. The bounds of problems 35 (above) and 43 are ours, because the optimiser needs a range for
every variable; the optima lie inside.

Tolerance: 1e-5 of the optimum with the gradient method, 1e-3 with the derivative-free one, whose last step is 1e-3 of a variable's range (PLAN 8.20).
