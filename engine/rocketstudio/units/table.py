"""SET-01: quantities, units and exact conversion factors, each with its source.

Every factor is an exact rational number (fractions.Fraction) built from the defining values in
the sources below, so a conversion is exact until the single, correctly rounded, final step to a
float (parse.py, convert in __init__). The only irrational factor is pi (degree, revolution);
it is taken as the double nearest pi (math.pi), converted exactly from there.

Sources
  SI    BIPM, The International System of Units (SI Brochure), 9th edition, 2019: base and
        coherent derived units (Tables 2-5), prefixes (Table 7), non-SI units accepted for use
        with the SI (Table 8: minute, hour, degree, litre).
  NIST  NIST Special Publication 811 (2008 edition), Guide for the Use of the International
        System of Units, Appendix B.8 (factors in alphabetical order) and B.9 (by quantity).
        The inch, foot, yard, mile and pound are exact by the 1959 international yard and pound
        agreement (SP 811 B.6 footnotes); g_n = 9.80665 m/s^2 exactly (3rd CGPM 1901).
  CGPM  standard atmosphere 101 325 Pa (10th CGPM 1954); litre = 1 dm^3 (12th CGPM 1964).

Dimension vectors are (length, mass, time, temperature, angle, amount). Angle is kept as its
own dimension so that a degree is never silently accepted where a dimensionless ratio is meant.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction as F

Dim = tuple[int, int, int, int, int, int]

NONE: Dim = (0, 0, 0, 0, 0, 0)
L: Dim = (1, 0, 0, 0, 0, 0)
M: Dim = (0, 1, 0, 0, 0, 0)
T: Dim = (0, 0, 1, 0, 0, 0)
TH: Dim = (0, 0, 0, 1, 0, 0)
ANG: Dim = (0, 0, 0, 0, 1, 0)
N_: Dim = (0, 0, 0, 0, 0, 1)


def dmul(*dims: Dim, power: int = 1) -> Dim:
    out = [0] * 6
    for d in dims:
        for i, x in enumerate(d):
            out[i] += x
    return tuple(power * x for x in out)  # type: ignore[return-value]


def dpow(d: Dim, n: int) -> Dim:
    return tuple(n * x for x in d)  # type: ignore[return-value]


FORCE = dmul(M, L, dpow(T, -2))
PRESSURE = dmul(FORCE, dpow(L, -2))
ENERGY = dmul(FORCE, L)

# Defining exact values (sources in the module docstring)
INCH = F("0.0254")
FOOT = 12 * INCH
YARD = 3 * FOOT
MILE = 5280 * FOOT
POUND = F("0.45359237")
G0 = F("9.80665")
LBF = POUND * G0
PSI = LBF / INCH ** 2
ATM = F(101325)
MMHG = F("133.322387415")       # conventional millimetre of mercury: 13.5951 g/cm^3 x g_n x 1 mm
PI = F(math.pi)

S_SI = "SI Brochure 9th ed. (BIPM 2019)"
S_NIST = "NIST SP 811 (2008) App. B.8"


@dataclass(frozen=True)
class Unit:
    """One unit: SI value = (x + offset) * factor, in the dimension `dim`."""

    symbol: str                 # canonical key, ASCII where possible ("degC", "m3")
    display: str                # how it is printed ("°C", "m³")
    factor: F
    dim: Dim
    source: str
    offset: F = F(0)
    aliases: tuple[str, ...] = ()

    @property
    def affine(self) -> bool:
        return self.offset != 0


UNITS: dict[str, Unit] = {}


def _u(symbol, factor, dim, source, display=None, offset=F(0), aliases=()):
    u = Unit(symbol, symbol if display is None else display, F(factor), dim, source, F(offset), tuple(aliases))
    if symbol in UNITS:
        raise ValueError(f"duplicate unit {symbol}")
    UNITS[symbol] = u
    return u


# --- length
_u("m", 1, L, f"{S_SI}, Table 2 (base unit metre)")
_u("mm", F(1, 1000), L, f"{S_SI}, Table 7 (milli)")
_u("cm", F(1, 100), L, f"{S_SI}, Table 7 (centi)")
_u("km", 1000, L, f"{S_SI}, Table 7 (kilo)")
_u("um", F(1, 10 ** 6), L, f"{S_SI}, Table 7 (micro)", display="µm", aliases=("µm", "μm"))
_u("in", INCH, L, f"{S_NIST}: inch = 2.54 cm exactly (1959 agreement)", aliases=("inch",))
_u("ft", FOOT, L, f"{S_NIST}: foot = 0.3048 m exactly")
_u("yd", YARD, L, f"{S_NIST}: yard = 0.9144 m exactly")
_u("mi", MILE, L, f"{S_NIST}: mile (statute) = 1609.344 m exactly")
_u("mil", INCH / 1000, L, f"{S_NIST}: mil (thou) = 0.001 in = 25.4 um exactly", aliases=("thou",))
# --- mass
_u("kg", 1, M, f"{S_SI}, Table 2 (base unit kilogram)")
_u("g", F(1, 1000), M, f"{S_SI}, Table 7 (gram = 1e-3 kg)")
_u("mg", F(1, 10 ** 6), M, f"{S_SI}, Table 7 (milligram)")
_u("lb", POUND, M, f"{S_NIST}: pound (avoirdupois) = 0.45359237 kg exactly", aliases=("lbm",))
_u("oz", POUND / 16, M, f"{S_NIST}: ounce (avoirdupois) = 1/16 lb = 28.349523125 g exactly")
_u("grain", POUND / 7000, M, f"{S_NIST}: grain = 1/7000 lb = 64.79891 mg exactly", aliases=("gr",))
_u("slug", LBF / (FOOT), M, f"{S_NIST}: slug = 1 lbf s^2/ft = 14.59390 kg")
# --- time
_u("s", 1, T, f"{S_SI}, Table 2 (base unit second)", aliases=("sec",))
_u("ms", F(1, 1000), T, f"{S_SI}, Table 7 (milli)")
_u("min", 60, T, f"{S_SI}, Table 8 (minute = 60 s)")
_u("h", 3600, T, f"{S_SI}, Table 8 (hour = 3600 s)", aliases=("hr",))
# --- temperature (absolute; offsets apply only to the quantity 'temperature')
_u("K", 1, TH, f"{S_SI}, Table 2 (base unit kelvin)")
_u("degC", 1, TH, f"{S_SI}, 2.3.1: t/degC = T/K - 273.15", display="°C", offset=F("273.15"),
   aliases=("°C", "℃"))
_u("degF", F(5, 9), TH, f"{S_NIST} and B.9: T/K = (t/degF + 459.67)/1.8", display="°F",
   offset=F("459.67"), aliases=("°F", "℉"))
_u("degR", F(5, 9), TH, f"{S_NIST}: T/K = (T/degR)/1.8", display="°R", aliases=("°R",))
# --- angle
_u("rad", 1, ANG, f"{S_SI}, Table 4 (radian)")
_u("deg", PI / 180, ANG, f"{S_SI}, Table 8: 1 deg = pi/180 rad (pi as the double math.pi)",
   display="°", aliases=("°", "degree", "degrees"))
_u("rev", 2 * PI, ANG, "1 revolution = 2 pi rad (pi as the double math.pi)")
# --- amount
_u("mol", 1, N_, f"{S_SI}, Table 2 (base unit mole)")
_u("kmol", 1000, N_, f"{S_SI}, Table 7 (kilo)")
# --- force
_u("N", 1, FORCE, f"{S_SI}, Table 4 (newton = kg m s^-2)")
_u("kN", 1000, FORCE, f"{S_SI}, Table 7 (kilo)")
_u("mN", F(1, 1000), FORCE, f"{S_SI}, Table 7 (milli)")
_u("lbf", LBF, FORCE, f"{S_NIST}: pound-force = 0.45359237 kg x 9.80665 m/s^2 = 4.4482216152605 N exactly")
_u("kgf", G0, FORCE, f"{S_NIST}: kilogram-force = 9.80665 N exactly")
_u("ozf", LBF / 16, FORCE, f"{S_NIST}: ounce-force = lbf/16 = 0.278013850953781 N")
# --- pressure / stress
_u("Pa", 1, PRESSURE, f"{S_SI}, Table 4 (pascal = N/m^2)")
_u("kPa", 1000, PRESSURE, f"{S_SI}, Table 7 (kilo)")
_u("MPa", 10 ** 6, PRESSURE, f"{S_SI}, Table 7 (mega)")
_u("GPa", 10 ** 9, PRESSURE, f"{S_SI}, Table 7 (giga)")
_u("hPa", 100, PRESSURE, f"{S_SI}, Table 7 (hecto)")
_u("bar", 10 ** 5, PRESSURE, f"{S_NIST}: bar = 1e5 Pa exactly")
_u("mbar", 100, PRESSURE, f"{S_NIST}: millibar = 100 Pa exactly")
_u("atm", ATM, PRESSURE, f"{S_NIST}: standard atmosphere = 101325 Pa exactly (10th CGPM 1954)")
_u("psi", PSI, PRESSURE, f"{S_NIST}: psi = lbf/in^2 = 6894.757 Pa (exact from lbf and inch)")
_u("psia", PSI, PRESSURE, f"{S_NIST}: psi absolute (psig, gauge, is refused: enter absolute pressure)")
_u("ksi", 1000 * PSI, PRESSURE, f"{S_NIST}: kip per square inch = 1000 psi")
_u("torr", ATM / 760, PRESSURE, f"{S_NIST}: torr = 101325/760 Pa exactly")
_u("mmHg", MMHG, PRESSURE, f"{S_NIST}: millimetre of mercury, conventional = 133.322387415 Pa")
_u("inHg", 254 * MMHG / 10, PRESSURE, f"{S_NIST}: inch of mercury, conventional = 25.4 mmHg = 3386.389 Pa")
# --- energy, power, frequency
_u("J", 1, ENERGY, f"{S_SI}, Table 4 (joule = N m)")
_u("kJ", 1000, ENERGY, f"{S_SI}, Table 7 (kilo)")
_u("MJ", 10 ** 6, ENERGY, f"{S_SI}, Table 7 (mega)")
_u("W", 1, dmul(ENERGY, dpow(T, -1)), f"{S_SI}, Table 4 (watt = J/s)")
_u("kW", 1000, dmul(ENERGY, dpow(T, -1)), f"{S_SI}, Table 7 (kilo)")
_u("MW", 10 ** 6, dmul(ENERGY, dpow(T, -1)), f"{S_SI}, Table 7 (mega)")
_u("Wh", 3600, ENERGY, f"{S_SI}, Table 8 (hour): watt hour = 3600 J exactly")
_u("Btu", F("1055.05585262"), ENERGY, f"{S_NIST}: British thermal unit (International Table) = 1055.05585262 J")
_u("Hz", 1, dpow(T, -1), f"{S_SI}, Table 4 (hertz = s^-1)")
_u("kHz", 1000, dpow(T, -1), f"{S_SI}, Table 7 (kilo)")
# --- volume, speed, acceleration (named non-coherent units)
_u("L", F(1, 1000), dpow(L, 3), f"{S_SI}, Table 8: litre = 1 dm^3 = 1e-3 m^3 (12th CGPM 1964)",
   aliases=("l", "litre", "liter"))
_u("mL", F(1, 10 ** 6), dpow(L, 3), f"{S_SI}, Table 7 (milli) of the litre", aliases=("ml", "cc"))
_u("mph", MILE / 3600, dmul(L, dpow(T, -1)), f"{S_NIST}: mile per hour = 0.44704 m/s exactly")
_u("kn", F(1852, 3600), dmul(L, dpow(T, -1)), f"{S_NIST}: knot = 1852 m/h exactly", aliases=("knot",))
_u("gn", G0, dmul(L, dpow(T, -2)), "standard acceleration of gravity g_n = 9.80665 m/s^2 exactly "
   "(3rd CGPM 1901; PLAN 8.1)", display="gₙ")
_u("rpm", 2 * PI / 60, dmul(ANG, dpow(T, -1)), "revolution per minute = 2 pi/60 rad/s (pi as math.pi)")
_u("cal", 1, NONE, "calibre: stability margin in body diameters (dimensionless, PLAN 8.2)")
_u("pct", F(1, 100), NONE, "percent = 0.01", display="%", aliases=("%",))
_u("1", 1, NONE, "dimensionless", display="")


def _compound(symbol: str, display: str, parts: list[tuple[str, int]], source: str):
    """A named display unit made of atoms, e.g. 'N*s' = N^1 s^1 (exact product)."""
    fac, dim = F(1), NONE
    for sym, p in parts:
        u = UNITS[sym]
        fac *= u.factor ** p
        dim = dmul(dim, dpow(u.dim, p))
    _u(symbol, fac, dim, source, display=display)


_compound("N*s", "N·s", [("N", 1), ("s", 1)], f"{S_SI}: newton second (coherent)")
_compound("kN*s", "kN·s", [("kN", 1), ("s", 1)], f"{S_SI}: kilonewton second")
_compound("lbf*s", "lbf·s", [("lbf", 1), ("s", 1)], f"{S_NIST}: pound-force second = 4.4482216152605 N s")
_compound("m/s", "m/s", [("m", 1), ("s", -1)], f"{S_SI}, Table 5 (metre per second)")
_compound("km/h", "km/h", [("km", 1), ("h", -1)], f"{S_SI}, Tables 7-8 (kilometre per hour)")
_compound("ft/s", "ft/s", [("ft", 1), ("s", -1)], f"{S_NIST}: foot per second = 0.3048 m/s exactly")
_compound("m/s2", "m/s²", [("m", 1), ("s", -2)], f"{S_SI}, Table 5 (metre per second squared)")
_compound("ft/s2", "ft/s²", [("ft", 1), ("s", -2)], f"{S_NIST}: foot per second squared = 0.3048 m/s^2")
_compound("kg/m3", "kg/m³", [("kg", 1), ("m", -3)], f"{S_SI}, Table 5 (kilogram per cubic metre)")
_compound("g/cm3", "g/cm³", [("g", 1), ("cm", -3)], f"{S_SI}: gram per cubic centimetre = 1000 kg/m^3")
_compound("lb/in3", "lb/in³", [("lb", 1), ("in", -3)], f"{S_NIST}: pound per cubic inch = 27679.90 kg/m^3")
_compound("lb/ft3", "lb/ft³", [("lb", 1), ("ft", -3)], f"{S_NIST}: pound per cubic foot = 16.01846 kg/m^3")
_compound("kg/m2", "kg/m²", [("kg", 1), ("m", -2)], f"{S_SI}: kilogram per square metre")
_compound("g/m2", "g/m²", [("g", 1), ("m", -2)], f"{S_SI}: gram per square metre")
_compound("oz/yd2", "oz/yd²", [("oz", 1), ("yd", -2)], f"{S_NIST}: ounce (avoirdupois) per square yard = 0.03390575 kg/m^2")
_compound("kg/m", "kg/m", [("kg", 1), ("m", -1)], f"{S_SI}: kilogram per metre")
_compound("g/m", "g/m", [("g", 1), ("m", -1)], f"{S_SI}: gram per metre")
_compound("oz/ft", "oz/ft", [("oz", 1), ("ft", -1)], f"{S_NIST}: ounce (avoirdupois) per foot = 0.0930102 kg/m")
_compound("m2", "m²", [("m", 2)], f"{S_SI}, Table 5 (square metre)")
_compound("cm2", "cm²", [("cm", 2)], f"{S_SI}: square centimetre")
_compound("mm2", "mm²", [("mm", 2)], f"{S_SI}: square millimetre")
_compound("in2", "in²", [("in", 2)], f"{S_NIST}: square inch = 6.4516e-4 m^2 exactly")
_compound("ft2", "ft²", [("ft", 2)], f"{S_NIST}: square foot = 0.09290304 m^2 exactly")
_compound("m3", "m³", [("m", 3)], f"{S_SI}, Table 5 (cubic metre)")
_compound("cm3", "cm³", [("cm", 3)], f"{S_SI}: cubic centimetre = 1 mL")
_compound("in3", "in³", [("in", 3)], f"{S_NIST}: cubic inch = 1.6387064e-5 m^3 exactly")
_compound("ft3", "ft³", [("ft", 3)], f"{S_NIST}: cubic foot = 0.028316846592 m^3 exactly")
_compound("kg/s", "kg/s", [("kg", 1), ("s", -1)], f"{S_SI}: kilogram per second")
_compound("g/s", "g/s", [("g", 1), ("s", -1)], f"{S_SI}: gram per second")
_compound("lb/s", "lb/s", [("lb", 1), ("s", -1)], f"{S_NIST}: pound per second = 0.45359237 kg/s exactly")
_compound("N*m", "N·m", [("N", 1), ("m", 1)], f"{S_SI}, Table 4: newton metre (moment of force)")
_compound("ft*lbf", "ft·lbf", [("ft", 1), ("lbf", 1)], f"{S_NIST}: foot pound-force = 1.355818 J")
_compound("kg/mol", "kg/mol", [("kg", 1), ("mol", -1)], f"{S_SI}: kilogram per mole")
_compound("g/mol", "g/mol", [("g", 1), ("mol", -1)], f"{S_SI}: gram per mole = kg/kmol")
_compound("rad/s", "rad/s", [("rad", 1), ("s", -1)], f"{S_SI}: radian per second")
_compound("deg/s", "°/s", [("deg", 1), ("s", -1)], f"{S_SI}, Table 8: degree per second")
_compound("W/m2", "W/m²", [("W", 1), ("m", -2)], f"{S_SI}, Table 5 (watt per square metre)")
_compound("MW/m2", "MW/m²", [("MW", 1), ("m", -2)], f"{S_SI}: megawatt per square metre")
_compound("Btu/in2/s", "Btu/(in²·s)", [("Btu", 1), ("in", -2), ("s", -1)], f"{S_NIST}: Btu(IT) per square inch second = 1.635340e6 W/m^2")
_compound("J/kg", "J/kg", [("J", 1), ("kg", -1)], f"{S_SI}, Table 5 (joule per kilogram)")
_compound("kJ/kg", "kJ/kg", [("kJ", 1), ("kg", -1)], f"{S_SI}: kilojoule per kilogram")
_compound("Wh/kg", "Wh/kg", [("W", 1), ("h", 1), ("kg", -1)], f"{S_SI}, Table 8 (hour): watt hour per kilogram = 3600 J/kg exactly")
_compound("W/kg", "W/kg", [("W", 1), ("kg", -1)], f"{S_SI}: watt per kilogram")
_compound("kW/kg", "kW/kg", [("kW", 1), ("kg", -1)], f"{S_SI}: kilowatt per kilogram")
_compound("rev/s", "rev/s", [("rev", 1), ("s", -1)], "revolution per second = 2 pi rad/s")


@dataclass(frozen=True)
class Quantity:
    """A physical quantity: dimension, coherent SI unit, display units per system (SET-01)."""

    name: str
    dim: Dim
    base: str                   # coherent SI unit (what the engine stores)
    si_unit: str                # default display unit in the SI system
    imperial_unit: str          # default display unit in the Imperial system
    units: tuple[str, ...]      # units offered in Settings for this quantity
    affine: bool = False        # offsets apply (absolute temperature only)
    description: str = ""
    extra: dict = field(default_factory=dict)


QUANTITIES: dict[str, Quantity] = {}


def _q(name, dim, base, si, imp, units, affine=False, description=""):
    for u in units:
        if UNITS[u].dim != dim:
            raise ValueError(f"unit {u} does not fit quantity {name}")
    QUANTITIES[name] = Quantity(name, dim, base, si, imp, tuple(units), affine, description)


SPEED = dmul(L, dpow(T, -1))
# The nine SET-01 quantities first, then the others the engine uses.
_q("length", L, "m", "mm", "in", ("m", "mm", "cm", "km", "um", "in", "ft", "yd", "mi", "mil"),
   description="component and motor dimensions")
_q("mass", M, "kg", "kg", "lb", ("kg", "g", "mg", "lb", "oz", "grain", "slug"))
_q("pressure", PRESSURE, "Pa", "MPa", "psi",
   ("Pa", "kPa", "MPa", "GPa", "hPa", "bar", "mbar", "atm", "psi", "psia", "ksi", "torr", "mmHg", "inHg"))
_q("force", FORCE, "N", "N", "lbf", ("N", "kN", "mN", "lbf", "kgf", "ozf"))
_q("thrust", FORCE, "N", "N", "lbf", ("N", "kN", "mN", "lbf", "kgf", "ozf"))
_q("impulse", dmul(FORCE, T), "N*s", "N*s", "lbf*s", ("N*s", "kN*s", "lbf*s"))
_q("temperature", TH, "K", "K", "degF", ("K", "degC", "degF", "degR"), affine=True,
   description="absolute temperature")
_q("speed", SPEED, "m/s", "m/s", "ft/s", ("m/s", "km/h", "ft/s", "mph", "kn"))
_q("angle", ANG, "rad", "deg", "deg", ("rad", "deg"))
_q("density", dmul(M, dpow(L, -3)), "kg/m3", "kg/m3", "lb/in3", ("kg/m3", "g/cm3", "lb/in3", "lb/ft3"))
_q("surface_density", dmul(M, dpow(L, -2)), "kg/m2", "g/m2", "oz/yd2", ("kg/m2", "g/m2", "oz/yd2"), description="weight of a fabric per area (OPT-05)")
_q("line_density", dmul(M, dpow(L, -1)), "kg/m", "g/m", "oz/ft", ("kg/m", "g/m", "oz/ft"), description="weight of a cord or line per length (OPT-05)")
_q("altitude", L, "m", "m", "ft", ("m", "km", "ft", "mi"), description="altitudes and ground distances")
_q("time", T, "s", "s", "s", ("s", "ms", "min", "h"))
_q("temperature_delta", TH, "K", "K", "degF", ("K", "degC", "degF", "degR"),
   description="temperature differences (no offsets)")
_q("area", dpow(L, 2), "m2", "m2", "in2", ("m2", "cm2", "mm2", "in2", "ft2"))
_q("volume", dpow(L, 3), "m3", "L", "in3", ("m3", "L", "mL", "cm3", "in3", "ft3"))
_q("mass_flow", dmul(M, dpow(T, -1)), "kg/s", "kg/s", "lb/s", ("kg/s", "g/s", "lb/s"))
_q("acceleration", dmul(L, dpow(T, -2)), "m/s2", "m/s2", "ft/s2", ("m/s2", "ft/s2", "gn"))
_q("energy", ENERGY, "J", "J", "ft*lbf", ("J", "kJ", "MJ", "ft*lbf"))
_q("moment", ENERGY, "N*m", "N*m", "ft*lbf", ("N*m", "ft*lbf"), description="bending moment (STR-01)")
_q("power", dmul(ENERGY, dpow(T, -1)), "W", "W", "W", ("W", "kW", "MW"))
_q("heat_flux", dmul(ENERGY, dmul(dpow(T, -1), dpow(L, -2))), "W/m2", "MW/m2", "Btu/in2/s", ("W/m2", "MW/m2", "Btu/in2/s"), description="heat into a chamber's wall (LIQ-08)")
_q("specific_energy", dmul(ENERGY, dpow(M, -1)), "J/kg", "Wh/kg", "Wh/kg", ("J/kg", "kJ/kg", "Wh/kg"), description="energy of a battery per mass (LIQ-17)")
_q("specific_power", dmul(ENERGY, dmul(dpow(T, -1), dpow(M, -1))), "W/kg", "W/kg", "W/kg", ("W/kg", "kW/kg"), description="power of a battery or motor per mass (LIQ-17)")
_q("specific_impulse", T, "s", "s", "s", ("s",), description="Isp in seconds (c / g0)")
_q("molar_mass", dmul(M, dpow(N_, -1)), "kg/mol", "g/mol", "g/mol", ("kg/mol", "g/mol"))
_q("angular_rate", dmul(ANG, dpow(T, -1)), "rad/s", "deg/s", "deg/s", ("rad/s", "deg/s", "rpm", "rev/s"))
_q("frequency", dpow(T, -1), "Hz", "Hz", "Hz", ("Hz", "kHz"))
_q("ratio", NONE, "1", "1", "1", ("1", "pct"), description="dimensionless")
_q("stability", NONE, "cal", "cal", "cal", ("cal",), description="static margin in calibres")

SET_01 = ("length", "mass", "pressure", "thrust", "impulse", "temperature", "speed", "angle", "density")
SYSTEMS = ("SI", "Imperial")


def lookup_table() -> dict[str, list[str]]:
    """Every accepted spelling -> canonical unit symbols (case-sensitive keys)."""
    out: dict[str, list[str]] = {}
    for sym, u in UNITS.items():
        if any(c in sym for c in "*/") or (sym[-1:].isdigit() and sym != "1"):
            continue                     # named compound display units: the parser builds them from atoms
        for s in (sym, *u.aliases):
            out.setdefault(s, [])
            if sym not in out[s]:
                out[s].append(sym)
    return out
