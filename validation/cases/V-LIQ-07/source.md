# V-LIQ-07

Citation: D. T. Harrje and F. H. Reardon (editors), *Liquid Propellant Rocket Combustion Instability*, NASA SP-194, 1972 (NTRS 19720026079), chapter 3 (acoustic modes of a closed cylinder);
M. Summerfield, *A Theory of Unstable Combustion in Liquid Propellant Rocket Systems*, Journal of the American Rocket Society 21(5), 1951, pp. 108-114; L. M. Wenzel and J. R. Szuch,
*Analysis of Chugging in Liquid-Bipropellant Rocket Engines Using Propellants with Different Vaporization Rates*, NASA TN D-3080, 1965 (NTRS 19650026240).

The transverse numbers are the first zeros of the derivative of the Bessel functions J1 (1.84118) and J0 (3.83171).

The chugging loop has one dead time d (injection to burning) and one gas residence time t = L* c* / (R Tc); K is the loop's gain, the chamber pressure over twice the injector drop for one stream.
At the limit of stability s = i w: the size of the loop gives w t = sqrt(K^2 - 1) and its angle w d = pi - atan(w t); with K below 1 it is stable for every dead time.

Tolerance: 1e-9 on the modes (the same closed form), 0.1 % on the limit (ours is found numerically).
