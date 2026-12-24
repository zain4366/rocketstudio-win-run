# V-HYB-06

Citation: G. Zilliac and M. A. Karabeyoglu, "Hybrid Rocket Fuel Regression Rate Data and Modeling", 42nd AIAA/ASME/SAE/ASEE Joint Propulsion Conference, Sacramento CA, AIAA 2006-4504 (2006), doi:10.2514/6.2006-4504, Table 2; free copy on the authors' course page (Stanford AA284A resources, "Zilliac and Karabeyoglu AIAA 2006-4504"). And
S. Ito, L. Kamps and H. Nagata, "Fuel Regression Characteristics in Hybrid Rockets Using N2O/High-Density Polyethylene", J. Propulsion and Power 37(2), 342-348 (2021), doi:10.2514/1.B37875 (accepted manuscript: Hokkaido University HUSCAP, hdl 2115/81670), Table 4, model 1 (time-integral method).

Table or figure: Zilliac and Karabeyoglu 2006, Table 2 "Data from regression rate tests: results summary of the average regression
rate with oxygen for various fuels" (columns: fuel, a, n, number of tests, chamber pressure range MPa, average O/F range, data
reduction technique, oxidizer mass flux range g/cm2-s, reference). Row 5 (HTPB + 20 % GAT) gives no flux range and is not in the
library (a law without a tested range cannot warn when it is left). Ito, Kamps and Nagata 2021, Table 4 (model 1, time-integral
method, preferred by the authors), Section III (flux and pressure ranges, number of tests), Section II.C (motor).

How the numbers were read: typed from the papers' text and tables as printed (a, n, ranges, conditions); nothing derived except the
SI forms: a_si = 1e-3 a 10^(-n) for Gox in g/cm2-s (r in m/s, Gox in kg/m2-s), a_si = 1e-3 a for Gox in kg/m2-s, and the flux
range times 10 for g/cm2-s. Units: Zilliac and Karabeyoglu state "the units of the mass flux Gox are g/cm2-sec and the regression
rate is in mm/sec"; Ito et al. use mm/s and kg/(m2 s) (their introduction and Table 4).

Doubtful: none blocking. Zilliac and Karabeyoglu's row 14 prints its pressure range as "0.7-?" (kept as printed). Ito et al. give
R2 = 0.43 and 0.42 for their time-averaged fit in two places; that fit is not used.

Tolerance: the library's records equal this transcription (a_si and ranges to 1e-12 relative); every record has oxidizer, fuel,
a, n, units, tested range, conditions and source (verify_T19 L1).
