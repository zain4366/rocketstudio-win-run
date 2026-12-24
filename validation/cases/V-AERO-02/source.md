# V-AERO-02

Citation: C. E. Rogers, *RASAero II Comparisons with ARCAS: Center of Pressure (CP) and Drag Coefficient (CD) Wind Tunnel Data*,
Rogers Aeroscience, www.rasaero.com (slides); wind-tunnel data and model drawing from NASA TN D-4013 and NASA TN D-4014 as
reproduced in those slides.

Table or figure: slides 5 and 6 (geometry), 9 (Mach-altitude pairs that match the tunnel's Reynolds number of 3.0 million per foot),
11 (RASAero II CD power off, and CP by the Rogers Modified Barrowman method, Mach 0.6 to 1.2), 14 (CP, Mach 1.5 to 4.5) and 17
(wind-tunnel CD at zero angle of attack).

How the numbers were read: dimensions and the Mach-altitude table typed from the slides; RASAero's CP at Mach 0, 32.05 in, is printed
on slide 6.

Digitisation method: slides 11, 14 and 17 rendered at 3000 pixels width, axis positions found from the grid lines by a linear
least-squares fit, curve centres located by pixel intensity (T22, 2026-12-23).

Read error: the axis fits leave at most 0.001 in CD and 0.09 % of the body length in CP; the line thickness adds about as much again.

Choices this case needs: the boattail's aft diameter is 1.308 in (the drawing's "0.654 R (Ref)"). The drawing also prints 1.250 (the
bore in the end view) and 1.470 (the lip in detail A); RASAero's own drawing on slide 6 measures 1.30 in, which matches the first. The
fin's thickness is the mean of 0.096 (tip) and 0.150 (root). The nose is taken sharp (its tip radius is 0.062 in). The four fin anchors
and the lip are not modelled, in RASAero II's case or here. The fins stand partly on the boattail; ours use the body radius there.

Both programs are estimates. Our values above Mach 0.8 carry ESTIMATE. The wind-tunnel points are shown with them.

Validation of our implementation against this case (verify_T22 R1): shown on the validation page as reported, without a verdict.
