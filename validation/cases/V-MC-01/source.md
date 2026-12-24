# V-MC-01

Citation: T. Ishigami and T. Homma, "An importance quantification technique in uncertainty analysis for computer models",
Proceedings of the First International Symposium on Uncertainty Modeling and Analysis (ISUMA '90), University of Maryland,
3-5 December 1990, IEEE Computer Society Press, pp. 398-403 (the function). Analytic variance decomposition: I. M. Sobol' and
Y. L. Levitan, "On the use of variance reducing multipliers in Monte Carlo computations of a global sensitivity index",
Computer Physics Communications 117 (1999) 52-61; A. Saltelli, M. Ratto, T. Andres, F. Campolongo, J. Cariboni, D. Gatelli,
M. Saisana and S. Tarantola, Global Sensitivity Analysis: The Primer, Wiley, 2008. The parameter values a = 7, b = 0.1 are those
of Crestaux et al. (2007) and Marrel et al. (2009), Reliability Engineering and System Safety 94(3) 742-751. Formulas as listed
in the Virtual Library of Simulation Experiments (S. Surjanovic and D. Bingham, Simon Fraser University,
www.sfu.ca/~ssurjano/ishigami.html) and in the OpenTURNS documentation's Ishigami use case
(openturns.github.io/openturns/1.19/usecases/use_case_ishigami.html); both retrieved 2026-12-04.

Table or figure: no table or figure; the closed-form variance decomposition: E(Y) = a/2, V = 1/2 + a^2/8 + b^2 pi^8/18 +
b pi^4/5, V1 = (1/2)(1 + b pi^4/5)^2, V2 = a^2/8, V13 = 8 b^2 pi^8/225, every other partial variance 0.

How the numbers were read: the formulas were typed from the two web pages above (they agree with each other and with Sobol' and
Levitan's decomposition); the index values in case.yaml are our own double-precision evaluation of those formulas (S1 0.3139,
S2 0.4424, S3 0, ST1 0.5576, ST2 0.4424, ST3 0.2437), which match the four-digit values published by Marrel et al. and quoted
widely. Nothing is digitised; no file of any source is stored in the repository.

Estimators checked against this case (rocketstudio.mc.sobol): Saltelli et al. 2010 first-order estimator
S_i = mean(f(B) (f(A_B^i) - f(A))) / V and Jansen 1999 total estimator ST_i = mean((f(A) - f(A_B^i))^2) / (2V), with
A. Saltelli, P. Annoni, I. Azzini, F. Campolongo, M. Ratto and S. Tarantola, "Variance based sensitivity analysis of model
output. Design and estimator for the total sensitivity index", Computer Physics Communications 181 (2010) 259-270 (Table 2,
estimators (b) and (f)); M. J. W. Jansen, "Analysis of variance designs for model output", Computer Physics Communications 117
(1999) 35-43.

Tolerance (written in "T21: checks" before any estimator ran): every first-order and every total index within 0.02 (absolute)
of the analytic value, with N = 65,536 base samples (N (k + 2) = 327,680 function evaluations), for each of five seeds.
