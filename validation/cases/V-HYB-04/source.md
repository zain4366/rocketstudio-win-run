# V-HYB-04

Citation: B. S. Waxman, J. E. Zimmerman, B. J. Cantwell and G. G. Zilliac, "Mass Flow Rate and Isolation Characteristics of
Injectors for Use with Self-Pressurizing Oxidizers in Hybrid Rockets", 49th AIAA/ASME/SAE/ASEE Joint Propulsion Conference, San
Jose CA, AIAA 2013-3636 (2013), doi:10.2514/6.2013-3636. Free copy: NASA Technical Reports Server, document 20190001326
(ntrs.nasa.gov/citations/20190001326).

Table or figure: Table 1 (injector 3: one straight hole, D = 1.50 mm, L = 18.4 mm, L/D = 12.3, rounded inlet r = 0.51 mm); text
of the mass-flow section (injector 3, N2O: SPI discharge coefficient about 0.77; the Fig. 11 test at P1 = 704 psig (4.96 MPa),
T1 = 280 K, supercharge 169 psi (1.26 MPa)); Fig. 11 (measured N2O mass flow rate against pressure drop for that test).
Properties in the paper: NIST REFPROP 9.1 with Lemmon and Span (2006), the same equation as ours.

How the numbers were read: digitised on 2026-11-27 from the PDF the owner attached (NTRS copy, 32 pages; Fig. 11 is an
embedded raster of 761 x 463 px on page 15, extracted unchanged with pdfimages). The PDF is not in the repository.
Digitisation method: tools/t19/digitise_waxman_fig11.py. Axes from the plot frame (MATLAB box, 2 px lines, centres used): x 0 to
450 psi, y 0 to 0.095 kg/s (19 minor gridlines of 0.005); checked against every detected dotted gridline: 43 vertical lines within
0.98 px and 18 horizontal lines within 0.74 px of their nominal values. Data: pixels of the blue 'Experiment' markers (B > 150,
R and G < 110) in 10 psi bins centred on 170 to 430 psi, rows limited to 0.050-0.080 kg/s so the legend is not read; value = the
median marker row in the bin (the markers form a band about 0.001 kg/s wide).
Read error: 0.5 px quantisation + 0.74 px calibration residual + 2 px (half a marker) = 3.24 px = 0.00075 kg/s, 1.11-1.22 % of the
readings (all below the 2 % limit).
Cloud indication (does not count; CoolProp stub with the same equation of state): the Dyer model as written (Eq. 9, no choking of
the SPI term) keeps rising with dP while the measured flow is critical; worst 25.7 % at 430 psi with P1 = 704 psig (23.5 % with
704 psia). See FR-T19-01 in ADR-019.

Doubtful point: the text gives P1 = 704 psig, the Fig. 11 caption 704 psia (0.10 MPa apart). The text's supercharge (1.26 MPa)
fits psig with the saturation pressure at 280 K; the case uses psig and records the caption's value beside it.

Note: the text's own numbers disagree too: '169 psi (1.26 MPa)' (169 psi is 1.17 MPa). Comparison: every digitised point with P2 < Pv (two-phase flow); the model uses Cd = 0.77 as stated (no fit to these points),
P1, T1 as above, P2 = P1 - dP.

Tolerance: <= 10 % at every two-phase point, >= 8 points (PLAN 8.5, frozen at T19; ADR-019).
