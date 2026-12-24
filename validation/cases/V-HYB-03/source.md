# V-HYB-03

Citation: E. W. Lemmon, M. O. McLinden and D. G. Friend, "Thermophysical Properties of Fluid Systems", in NIST Chemistry WebBook,
NIST Standard Reference Database Number 69, eds. P. J. Linstrom and W. G. Mallard, National Institute of Standards and Technology,
Gaithersburg MD (webbook.nist.gov, retrieved 2026-11-27), fluid nitrous oxide (CAS 10024-97-2). The WebBook computes N2O from
E. W. Lemmon and R. Span, "Short Fundamental Equations of State for 20 Industrial Fluids", J. Chem. Eng. Data 51(3), 785-850
(2006), doi:10.1021/je050186n: the same equation CoolProp 8.0.0 uses for NitrousOxide (its fluid file names Lemmon-JCED-2006), so
this case checks our use of CoolProp (fluid, units, phases, reference state), not the equation.

Table or figure: the WebBook's "Saturation properties - temperature increments" table, 245 K to 305 K in 10 K steps, 6 significant
digits, units K, MPa, kg/m3, kJ/kg, J/(g K), default reference state (h = s = 0 for saturated liquid at the normal boiling point).

How the numbers were read: the WebBook returns the table as text; the values in case.yaml are typed from that text, 6 digits as
printed, nothing derived. Check of the transcription: an independent evaluation of the Lemmon and Span equation (its published
coefficients, as in CoolProp's fluid file) reproduces every transcribed value within 9e-6 relative. Only enthalpy and entropy
differences between the phases are compared, so the reference state does not matter.

Tolerance: <= 0.1 % for p_sat, rho_l, rho_v, h_lv, s_lv; the engine's saturation table vs CoolProp direct <= 1e-4 (PLAN 8.5,
frozen at T19; ADR-019).
