"""Monte Carlo (T16; MC-01, MC-02, MC-03, MC-05, MC-08; PLAN 8.9): dispersion of the project's flight.

params    the stochastic-input table (parameters, distributions, defaults)
sampling  seeds (per-run seed = hash(master, index)) and draws
perturb   one run's draws applied to the environment, the flight inputs and the adapter's Variant
runner    one run (T15's flight and summary), many runs serially or in the app's warm worker pool, watchdog, cancel
stats     statistics table, landing ellipses, launch-field check, convergence, histograms
module    the pipeline module "mc" (inputs, solve, read-time checks)
crosscheck  verify_T16 R1: the same dispersion through RocketPy's own MonteCarlo (dev and measurement only)
"""
