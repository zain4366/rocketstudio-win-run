# V-REC-03

Packard, K., *ao-ejection(1): compute rocket ejection charges*, AltOS tools manual page (Debian
package altos; manpages.debian.org), section EXAMPLE:

    $ ao-ejection 54 300 500
    Diameter 54.0 mm, Length 300.0 mm, Force 500.0 N (112.404 lb)
    Area 2290 mm² (3.550 in²), Volume 687066 mm³ (41.927 in³)
    Pressure 31.66 lb/in² (0.21832 N/mm²)
    FFFF powder: 0.685 g

"This demonstrates that a 54mm airframe with a 300mm chamber requires .685g of FFFF BP to generate
112lb of force on the end of the chamber."

Black-powder gas constants: R = 22.16 ft·lbf/(lbm·°R), T = 3307 °R, as given in Nakka, R., *Appendix H:
Sizing the Ejection Charge*, Richard Nakka's Experimental Rocketry Web Site (updated 6 December 2024),
which notes that these are the values many online calculators use. The man page does not print its
constants; the check is that our ideal-gas charge with these constants reproduces its printed pressure
and mass.

Every charge in the app is labelled "estimate — ground-test it" (STR-05).

How the numbers were read (T14, 2026-11-17): the manual page's text, through a web search result and a
web reader. The owner should compare them with `man ao-ejection` once.
