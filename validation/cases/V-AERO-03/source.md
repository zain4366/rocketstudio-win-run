# V-AERO-03

Citation: W. Tillmann, *Additional Measurements of the Drag of Surface Irregularities in Turbulent Boundary Layers*, NACA TM 1299
(1951), NTRS 19930093931 (a translation; it also reproduces K. Wieghardt's and Engelhardt's earlier measurements).
Cross-check: R. G. Robinson and J. B. Delano, *An Investigation of the Drag of Windshields in the 8-Foot High-Speed Wind Tunnel*
(1939), NTRS 20090015020, windshield 4-0-3.

Table or figure: TM 1299 Fig. 4 (printed c_w and C_w of a T-section mount, its inverse and a hose coupling in two boundary layers),
Figs. 5 and 6 (hoods, drag against length/height), Fig. 13 (inclined plate and solid wedge), and the text (square plate C_w 1.14).

How the numbers were read: the values marked "printed" are typed from the page images. The others are read from the figures.

Digitisation method: the scanned pages were rendered at 1500 pixels width or more and the points read by eye against the plotted
grid (T22, 2026-12-23); no curve was fitted.

Read error: about +/- 0.002 in C_w on the hoods (5 %), +/- 0.015 on the plates and wedges (4 %). In Fig. 13 the lower curves are the flow
that runs up the ramp and leaves over the step (report p. 11: a joint that parts against the stream produces the larger drag).

What this case can and cannot show: the engine's coefficients for these items come from the same report, because RASAero II's
manual (pp. 20-29) names its add-on types without printing any formula or coefficient, and Hoerner's book was not available. The
10 % check therefore tests our whole chain (item areas, shape interpolation, mean dynamic pressure in the layer, the free-stream
coefficient) against printed results, not an independent prediction. The windshield is independent of TM 1299 and is reported
beside our value without a threshold: its drag depends on the tunnel angle, and which angle matches a rocket body is a judgement.

Validity: measured at about Mach 0.05 to 0.15 on a flat wall; above that the engine scales with its own compressibility laws and
says ESTIMATE.

Validation of our implementation against this case (verify_T22 A13).
