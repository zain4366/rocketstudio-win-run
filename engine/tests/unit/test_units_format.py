"""UX-NF1 formatting functions and the PLAN 8.2 motor class table.

PLAN 8.2: significant figures by quantity (thrust 4, Isp 4, c* 4, pressure 4, Tc 4, mass 4,
length 4, apogee 4, stability 3, Mach 3, O/F 3, Kn 4, time 3); scientific notation when
|x| < 1e-3 or > 1e6; motor class = letter + average thrust ("J 412"), total impulse beside it;
class upper limits inclusive: A 2.5, B 5 ... O 40960 N s, each class starts just above the
previous limit.
"""

import math

import pytest

from rocketstudio import units

PLAN_SIG = {"thrust": 4, "isp": 4, "cstar": 4, "pressure": 4, "temperature": 4, "mass": 4,
            "length": 4, "apogee": 4, "stability": 3, "mach": 3, "of": 3, "kn": 4, "time": 3}

LIMITS = {"A": 2.5, "B": 5, "C": 10, "D": 20, "E": 40, "F": 80, "G": 160, "H": 320, "I": 640,
          "J": 1280, "K": 2560, "L": 5120, "M": 10240, "N": 20480, "O": 40960}


def test_UX_NF1_sig_figs_table_matches_plan_8_2():
    for kind, n in PLAN_SIG.items():
        assert units.SIG_FIGS[kind] == n, kind


@pytest.mark.parametrize("value,kind,system,text", [
    (245.26, "isp", "SI", "245.3 s"),
    (1.6249, "stability", "SI", "1.62 cal"),
    (1840.4, "apogee", "SI", "1,840 m"),
    (1840.4, "apogee", "Imperial", "6,038 ft"),
    (7.0e6, "pressure", "SI", "7.000 MPa"),
    (2068427.1879505082, "pressure", "Imperial", "300.0 psi"),
    (3241.5, "temperature", "SI", "3,242 K"),
    (0.85, "mach", "SI", "0.850"),
    (2.6, "of", "SI", "2.60"),
    (412.4, "thrust", "SI", "412.4 N"),
    (2.346, "time", "SI", "2.35 s"),
    (1779.87, "cstar", "SI", "1,780 m/s"),
    (0.4536, "mass", "SI", "0.4536 kg"),
    (0.1016, "length", "Imperial", "4.000 in"),
    (312.4, "kn", "SI", "312.4"),
])
def test_UX_NF1_format_quantity(value, kind, system, text):
    assert units.format_quantity(value, kind, system) == text


@pytest.mark.parametrize("x,sig,text", [
    (0.000123, 4, "1.230e-4"),
    (0.001, 4, "0.001000"),
    (2.5e7, 4, "2.500e7"),
    (1.0e6, 4, "1,000,000"),
    (12345.6, 4, "12,350"),
    (0.0, 4, "0"),
    (-1.5, 4, "-1.500"),
    (9.9996, 4, "10.00"),
    (-0.00042, 3, "-4.20e-4"),
])
def test_UX_NF1_format_number(x, sig, text):
    assert units.format_number(x, sig) == text


def test_UX_NF1_scientific_switch_off():
    assert units.format_number(2.5e7, 4, sci=False) == "25,000,000"


def test_UX_NF1_non_finite():
    assert units.format_number(math.nan, 4) == "n/a"
    assert units.format_number(math.inf, 4) == "inf"


@pytest.mark.parametrize("t,style,text", [
    (125.4, "flight", "02:05"),
    (45.2, "flight", "45.2 s"),
    (3.456, "burn", "3.46 s"),
    (3600.0, "flight", "60:00"),
])
def test_UX_NF1_durations(t, style, text):
    assert units.format_duration(t, style) == text


def test_PLAN_8_2_motor_class_boundaries():
    letters = list(LIMITS)
    for i, (letter, hi) in enumerate(LIMITS.items()):
        assert units.motor_class(hi) == letter
        assert units.motor_class(math.nextafter(hi, math.inf)) == (letters[i + 1] if i + 1 < len(letters) else "P")
        lo = 1.25 if letter == "A" else LIMITS[letters[i - 1]]
        assert units.motor_class(math.nextafter(lo, math.inf)) == letter


def test_PLAN_8_2_fractional_classes_below_A():
    assert units.motor_class(0.3125) == "1/8A"
    assert units.motor_class(0.3126) == "1/4A"
    assert units.motor_class(0.625) == "1/4A"
    assert units.motor_class(1.25) == "1/2A"
    assert units.motor_class(1.26) == "A"


def test_PLAN_8_2_above_O_doubles():
    assert units.motor_class(81920) == "P"
    assert units.motor_class(81921) == "Q"


def test_PLAN_8_2_motor_class_rejects_non_positive():
    for bad in (0.0, -5.0, math.nan, math.inf):
        with pytest.raises(units.UnitError):
            units.motor_class(bad)


def test_PLAN_8_2_designation():
    assert units.motor_designation(1032.0, 412.4) == "J 412"
    assert units.motor_designation(1032.0, 412.5) == "J 413"      # half up, as printed on motors
    assert units.motor_label(1032.0, 412.4) == "J 412 (1,032 N·s)"
    assert units.motor_label(1032.0, 412.4, "Imperial") == "J 412 (232.0 lbf·s)"
