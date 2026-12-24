# V-NOZ-03

U.S. Standard Atmosphere, 1976 (NOAA, NASA, USAF), Table I, pressure at geometric altitude: 0 km 101325 Pa, 5 km 54048 Pa,
11 km 22700 Pa, 20 km 5529.3 Pa.

These are not the layer-base values of the standard: 22632 Pa and 5474.9 Pa are defined at 11 and 20 km geopotential altitude,
which are 11.019 and 20.063 km geometric. The Nozzle page takes altitude above sea level as geometric altitude, as the flight
module does (rocketstudio.flight.atmosphere, checked in T3), so the geometric-altitude column is the reference here. The four
values were written from the table as remembered and agree with the standard's defining equations to the printed figure; the
owner should compare them with Table I once.

Thrust against altitude is the definition F = F_vac - p_a A_e; the case checks that the curve the Nozzle page plots is that, with
these pressures, and that Isp = F / (mdot g0). The cone factor (1 + cos 15 deg) / 2 = 0.9829 is the value printed in Sutton and
Biblarz, Rocket Propulsion Elements, 7th ed., Table 3-4.
