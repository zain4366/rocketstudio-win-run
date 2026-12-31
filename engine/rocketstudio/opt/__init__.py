"""Optimiser and exact gradients (T30; OPT-01, OPT-02, OPT-03, OPT-05; ADR-033).

ad          forward-mode derivatives of the production solvers (dual numbers, the differentiated twin of their modules)
variables   every numeric input of a project that a flight depends on, by a stable id
chain       from a project's inputs to its flight numbers, with floats or with derivatives
gradients   the local sensitivity table: how much every input moves six flight numbers
optimise    the search (derivative-free or with gradients) and the rocket as its subject
engine_opt  best mixture ratio, expansion ratio and chamber pressure of the project's engine
module      the pipeline module "opt": inputs, stored results, what is out of date
"""
