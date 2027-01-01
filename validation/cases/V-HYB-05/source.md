# V-HYB-05

Citation: M. M. Fernandez, "Propellant tank pressurization modeling for a hybrid rocket", MS thesis, Department of Mechanical
Engineering, Kate Gleason College of Engineering, Rochester Institute of Technology, Rochester NY, August 2009 (RIT Scholar Works,
repository.rit.edu/theses/7111; free and open access). The data are pure-N2O hot-fire tank-draining tests published by
G. Zilliac and M. A. Karabeyoglu, "Modeling of Propellant Tank Pressurization", 41st AIAA/ASME/SAE/ASEE Joint Propulsion
Conference, AIAA 2005-3549 (2005), doi:10.2514/6.2005-3549, which the thesis compares with (the AIAA paper itself is not free).

Table or figure: Fernandez 2009 Section 4-1 (tank volume 0.0354 m3, 6061-T6 aluminium tank of 6.4882 kg, total injector area
1.219352e-4 m2, pure N2O) and Table 4.1, test 1 (Ti = 286.5 K, 19.32933 kg loaded, CD = 0.425, chamber pressure Pe(t) as a
sixth-order polynomial in Pa); Fig. 4.2.1a (experimental tank pressure against time, 0-6 s, 0-5.0e6 Pa).

How the numbers were read: the inputs are typed from Table 4.1 as printed (checked against the thesis text, PDF page 40). The
tank pressure history was digitised on 2026-11-27 from the PDF the owner attached (169 pages; not in the repository).
Digitisation method: Fig. 4.2.1a is a vector drawing (Excel chart). tools/t19/vector_segments.py reads every stroked segment of
PDF page 41 with its colour and transformation; tools/t19/digitise_fernandez_fig421a.py calibrates y on the 11 grey gridlines
(0 to 5.0e6 Pa, least-squares fit, max residual 0.25 pt = 6.5 kPa) and x on the plot-area ends (0 to 6 s, 39.32 pt/s), and takes
the green 'AIAA 2005-3549 TANK' polyline (899 vertices). Each case point (every 0.25 s) is the median of the vertices within
+/- 0.125 s: the centre line through the record's noise (the 10-90 % band is recorded beside each value in the tool's output).
Read error: 6.5 kPa calibration (vector data: no pixel quantisation) = 0.15-0.36 % of the readings (below 2 %).
Burn time: the liquid run-out knee (Fernandez: 'at approximately five seconds ... the experimental pressure variation transitions
to a steeper slope'): two least-squares lines on 0.05 s medians between 3.5 and 5.95 s meet at 4.841 s; over 9 fit windows the
knee lies at 4.816-4.889 s (read error 0.8 %).
Cloud indication (does not count; CoolProp stub with the same equation of state, 5 ms step): run-out 4.58 s (-5.4 %, inside 10 %);
tank pressure +9.7 to +17.1 % at 0.75-1.75 s (the 'initial dip' that Fernandez says neither of her models captures) and
+10 to +35 % after 5.25 s (vapour phase); worst 35 %. See FR-T19-02 in ADR-019.

Doubtful points: Ti was assumed equal to ambient in the source, not measured in the tank; the case uses it as published and records
the digitised initial tank pressure beside the model's. The injector model is the one Fernandez's CD belongs to: her Eq. (A.3),
mass flow CD A sqrt(2 rho_l (P - Pe)), single-phase incompressible (SPI), read before any run.
Tank wall: the case includes the tank's 6.4882 kg as a lumped heat capacity at the fluid temperature (specific heat of 6061-T6,
896 J/(kg K), ASM data sheet); decided before any run.

Tolerance: tank pressure <= 10 % at every digitised point while the reading is >= 25 % of the initial pressure, >= 15 points;
burn time (liquid run-out) <= 10 % (PLAN 8.5, frozen at T19; ADR-019).

Since T32a (2027-01-01) the case runs the tank model with liquid and vapour apart (ADR-037 decisions 18 to 20), which needs the tank's inner diameter: 19.05 cm, from J. E. Zimmerman, B. S. Waxman,
B. J. Cantwell and G. Zilliac, "Review and Evaluation of Models for Self-Pressurizing Propellant Tank Dynamics", AIAA 2013-4045, table 2, which lists this same tank. Inputs, readings and
tolerance are as they were. That paper also fits its evaporation factor to this very test (1.3e3); our model does not use that value but the mean of the five it gives for other tests (572).
Measured: FR-T19-02 is closed by it (results/T32a). The equilibrium model is still measured beside it (up to 35 % high).
