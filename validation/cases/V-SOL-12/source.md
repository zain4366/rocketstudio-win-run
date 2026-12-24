# V-SOL-12

Citation: A. Reilley et al., openMotor, an open-source internal ballistics simulator (GPL-3.0), github.com/reilleya/openMotor:
motorlib/motor.py, Motor.runSimulation (throat change per time step), Motor.calcKN / calcForce (throat area from the eroded
diameter), and motorlib/nozzle.py getThroatArea(dThroat); feature added in commit 1ecd75d ("Added nozzle erosion and slagging",
2019-10-01) and tested in 0205467; the release notes of v0.6.2 add a tool to back-calculate the erosion and slag coefficients
from test data (contributed by C. Anderson, openMotor pull request 263). Retrieved 2026-12-04 (motor.py read as text through the
web; the back-calculation tool's source could not be fetched here). The cross-check runs the T8 pinned checkout (dcc7fd62045d),
dev-only, never bundled (PLAN 4.1).
Corroborating description of the same model: "Analysis and Evaluation of the Solid Propulsion Models implemented in openMotor
v0.6.0, and introduction of a Reverse Grain Design method for Solid Rocket Motors based on Optimal Thrust Control" (ResearchGate
publication 408746026), Eqs. 3.23-3.25: erosion rate e = c_e Pc, slag rate s = c_s / Pc, D_t(t) = D_t,i + 2 dt (e - s); only the
publicly shown excerpt was read (authors not shown in it). BurnSim 4.0.0.27's change history describes the same fit ("fit the
erosion or slag coefficient from a throat diameter measured after firing and the test data pressure trace").

Table or figure: no table or figure; the model's equations, read from the source code text and the paper excerpt above:
erosionRate = pressure x erosionCoeff; change = dTime x (2 x erosionRate - 2 x slagRate); dThroat(next) = dThroat + change;
throat area = pi/4 (throat + dThroat)^2; Kn and thrust use that area.

How the numbers were read: only equations, typed from the code text (no code copied into this repository, GPL respected: the
model is reimplemented from its equations). Units: erosionCoeff in m/(s Pa), the radial recession per second per pascal; the
diameter therefore grows at twice the rate. The closed-form inversion c_e = (D_post - D_pre) / (2 integral Pc dt) is our own
algebra on that equation. Nothing is digitised; no file of the source is stored.

Validation of our implementation against this case (verify_T21): zero erosion gives the solver's previous results bit for bit;
a constant rate gives the analytic area at every step (<= 1e-9 relative); openMotor itself (dev-only) with an erosion
coefficient set agrees with our solver within PLAN 8.4's cross-check tolerances (Pc,max 3 %, total impulse 2 %, burn time 3 %);
the TST-08 fit recovers the coefficient of synthetic static fires made by our solver within its stated 95 % interval.

A real firing with the pre- and post-fire throat diameters and the pressure trace of the same firing, in a form we can transcribe
(a table, or a figure we can digitise with its read error), was not available here: see case.yaml "sources_looked_at_not_used"
and the PLAN 15 backlog row. No check depends on it.
