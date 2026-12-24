"""rocketstudio.units: SI unit system, conversions with sources, unit-expression parser,
significant-figure formatting and the motor class letter.

Implements SET-01 (quantities and units per system), SH-13 (unit-aware inputs) and UX-NF1
(formatting functions). Own module, no pint (T5 prompt): every factor is an exact rational with
a source (table.py), and parsing is exact until one final rounding (parse.py).
"""

from .format import (  # noqa: F401
    DEFAULT_SIG,
    KIND_QUANTITY,
    SIG_FIGS,
    format_duration,
    format_number,
    format_quantity,
    motor_class,
    motor_designation,
    motor_label,
)
from .parse import (  # noqa: F401
    UnitError,
    display_text,
    display_unit,
    from_si,
    parse,
    parse_exact,
    parse_unit,
    to_si,
)
from .table import QUANTITIES, SET_01, SYSTEMS, UNITS, Quantity, Unit  # noqa: F401
