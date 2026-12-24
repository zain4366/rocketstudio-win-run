"""UX-NF1 formatting functions and the motor class letter (PLAN 8.2).

Display rounding never feeds back into the model (amendment A13): these functions only turn an
SI float into text. Rounding is done on the exact binary value of the float (decimal.Decimal),
half to even, so the text is the correctly rounded value of what the engine holds.
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

from .parse import UnitError, display_text, display_unit, from_si
from .table import QUANTITIES

# PLAN 8.2 significant figures by quantity kind. Kinds not listed use DEFAULT_SIG.
SIG_FIGS: dict[str, int] = {
    "thrust": 4, "isp": 4, "cstar": 4, "pressure": 4, "temperature": 4, "mass": 4, "length": 4,
    "apogee": 4, "stability": 3, "mach": 3, "of": 3, "kn": 4, "time": 3,
}
DEFAULT_SIG = 4

# Display kind -> physical quantity (units.QUANTITIES). A plain quantity name also works as a kind.
KIND_QUANTITY: dict[str, str] = {
    "thrust": "thrust", "isp": "specific_impulse", "cstar": "speed", "pressure": "pressure",
    "temperature": "temperature", "mass": "mass", "length": "length", "apogee": "altitude",
    "stability": "stability", "mach": "ratio", "of": "ratio", "kn": "ratio", "time": "time",
}

SCI_LOW = 1e-3      # PLAN 8.2: scientific notation when |x| < 1e-3 or > 1e6 (switchable)
SCI_HIGH = 1e6


def _round_sig(x: float, sig: int) -> Decimal:
    d = Decimal(x)
    e = d.adjusted()
    r = d.quantize(Decimal(1).scaleb(e - sig + 1), rounding=ROUND_HALF_EVEN)
    if r != 0 and r.adjusted() > e:                       # 9.9996 -> 10.00: one more digit left
        r = d.quantize(Decimal(1).scaleb(e - sig + 2), rounding=ROUND_HALF_EVEN)
    return r


def format_number(x: float, sig: int = DEFAULT_SIG, sci: bool = True, sep: bool = True, decimals: int | None = None) -> str:
    """UX-NF1: `sig` significant figures, thousands separator, scientific notation outside
    [1e-3, 1e6] when `sci` (e.g. 1.230e-4, 2.500e7). `decimals` (SET-01, T25): that many decimals instead, unless they would
    leave fewer than two figures of a number that has them (0.0042 with one decimal stays 0.0042)."""
    if sig < 1:
        raise UnitError("BAD_SIG", "significant figures must be >= 1")
    if math.isnan(x):
        return "n/a"
    if math.isinf(x):
        return "inf" if x > 0 else "-inf"
    if x == 0:
        return "0"
    if decimals is not None and not (sci and not SCI_LOW <= abs(x) <= SCI_HIGH):
        r = Decimal(x).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_EVEN)
        if r == Decimal(x) or (r != 0 and r.adjusted() + decimals >= 1):
            return f"{r:{',' if sep else ''}.{decimals}f}"
        sig = 2
    r = _round_sig(x, sig)
    e = r.adjusted()
    if sci and (abs(r) < Decimal(str(SCI_LOW)) or abs(r) > Decimal(str(SCI_HIGH))):
        mant = r.scaleb(-e)
        return f"{mant:.{sig - 1}f}e{e}"
    decimals = max(0, sig - 1 - e)
    return f"{r:{',' if sep else ''}.{decimals}f}"


def _kind(kind: str) -> tuple[str, int]:
    if kind in KIND_QUANTITY:
        return KIND_QUANTITY[kind], SIG_FIGS.get(kind, DEFAULT_SIG)
    if kind in QUANTITIES:
        return kind, SIG_FIGS.get(kind, DEFAULT_SIG)
    raise UnitError("UNKNOWN_KIND", f"unknown display kind {kind!r}")


def format_quantity(value_si: float, kind: str, system: str = "SI", unit: str | None = None,
                    sig: int | None = None, sci: bool = True,
                    overrides: dict[str, str] | None = None, decimals: int | None = None) -> str:
    """UX-NF1: SI value -> "245.3 s", "1,840 m", "7.000 MPa" (units always shown, except for
    dimensionless ratios such as Mach and O/F)."""
    quantity, n = _kind(kind)
    sym = unit or display_unit(quantity, system, overrides)
    v = from_si(value_si, sym, quantity)
    num = format_number(v, sig or n, sci=sci, decimals=decimals)
    text = display_text(sym)
    if not text:
        return num
    if text == "°":
        return num + text
    return f"{num} {text}"


def format_duration(t_s: float, style: str = "burn") -> str:
    """UX-NF1: seconds for burns; mm:ss for flights longer than 60 s."""
    if style not in ("burn", "flight"):
        raise UnitError("BAD_STYLE", "style must be 'burn' or 'flight'")
    if style == "flight" and math.isfinite(t_s) and t_s > 60:
        total = int(Decimal(t_s).to_integral_value(rounding=ROUND_HALF_EVEN))
        m, s = divmod(total, 60)
        return f"{m:02d}:{s:02d}"
    return f"{format_number(t_s, SIG_FIGS['time'])} s"


# PLAN 8.2 motor class: upper limits of total impulse in N s, inclusive. A..O as in PLAN 8.2;
# the fractional classes below A and the letters above O follow the same doubling rule
# (NAR/Tripoli convention; 1/8A <= 0.3125, 1/4A <= 0.625, 1/2A <= 1.25).
_FRACTIONAL = (("1/8A", 0.3125), ("1/4A", 0.625), ("1/2A", 1.25))
A_LIMIT = 2.5


def motor_class(total_impulse_Ns: float) -> str:
    """Motor class letter from total impulse (N s), PLAN 8.2 table."""
    I = float(total_impulse_Ns)
    if not math.isfinite(I) or I <= 0:
        raise UnitError("BAD_IMPULSE", f"total impulse must be a positive number, got {total_impulse_Ns!r}",
                        field="total_impulse")
    for name, hi in _FRACTIONAL:
        if I <= hi:
            return name
    hi = A_LIMIT
    for k in range(26):
        if I <= hi:
            return chr(ord("A") + k)
        hi *= 2.0
    raise UnitError("BAD_IMPULSE", f"total impulse {I:g} N s is beyond class Z")


def motor_designation(total_impulse_Ns: float, average_thrust_N: float) -> str:
    """PLAN 8.2 / UX-NF1: letter + average thrust in N, rounded half up as printed ("J 412")."""
    if not math.isfinite(average_thrust_N) or average_thrust_N <= 0:
        raise UnitError("BAD_THRUST", "average thrust must be a positive number", field="average_thrust")
    avg = int(Decimal(average_thrust_N).to_integral_value(rounding=ROUND_HALF_UP))
    return f"{motor_class(total_impulse_Ns)} {avg}"


def motor_label(total_impulse_Ns: float, average_thrust_N: float, system: str = "SI") -> str:
    """Designation with the total impulse beside it: "J 412 (1,032 N·s)"."""
    return (f"{motor_designation(total_impulse_Ns, average_thrust_N)} "
            f"({format_quantity(total_impulse_Ns, 'impulse', system)})")
