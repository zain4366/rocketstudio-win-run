"""SOL-16 (T32a): how much igniter charge fills a motor with gas up to a chosen pressure. Performance only (PRP-07): no mixture, no construction.

    charge            m = (p - p_ambient) V / lambda

V is the motor's free volume at ignition (the ports and gaps of its own burnback, and the head space the user entered) and lambda = R T / M the "effective force" of the charge: the gas work one
kilogram of it does in a closed volume, condensed products left out of the gas. This is the equation of NASA SP-8051 (1971), section 2.1.4, for a charge that has burned completely; the volume of
solid residue is left out. Two charges have a published number, any other takes the one of its datasheet.

Beside it stands the empirical rule of Sutton and Biblarz (Rocket Propulsion Elements, the section on igniter analysis and design), m = 0.12 V^0.7 with grams and cubic inches. The two seldom
agree: for seven real motors Salama, Belal and Abdalla (2020, table 3) print the charge used and both calculations. What they used was 0.7 to 5 times the gas law's answer and 3 to 54 times the rule's.
So every answer carries LABEL.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from ..recovery.charge import R_BP, T_BP

LABEL = "estimate: confirm with a test firing"
IN3 = 0.0254 ** 3
RULE_COEFFICIENT, RULE_EXPONENT = 0.12, 0.7                         # grams, cubic inches
# Salama, Belal and Abdalla, IOP Conf. Ser.: Mater. Sci. Eng. 973, 012004 (2020), table 3: charge used, by the rule, by the gas law (g)
MOTORS = ((5.0, 0.71, 3.25), (5066.4, 287.08, 6476.84), (5.9, 1.74, 1.17), (3024.0, 64.07, 2027.70), (5040.0, 93.25, 3466.43), (63.0, 5.69, 63.74), (100.0, 26.80, 136.75))
MATERIALS: dict[str, dict[str, Any]] = {
    "black_powder": {"label": "Black powder", "force_J_kg": R_BP * T_BP, "ref": "nakka_appendix_e",
                     "source": "22.16 ft lbf/(lbm °R) and 3307 °R, the values of the common calculators (R. Nakka, Appendix E)",
                     "note": "Published values lie between 220 and 300 kJ/kg; the lower one is used, so the charge comes out on the large side."},
    "bkno3": {"label": "Boron and potassium nitrate pellets, as sold", "force_J_kg": 334e3, "ref": "bhingarkar2006",
              "source": "334 J/g, V. Bhingarkar and H. Singh, Defence Science Journal 56(3), 2006, table 1", "note": ""},
    "own": {"label": "Another igniter, from its datasheet", "force_J_kg": None, "ref": None, "source": "your own number", "note": ""},
}
FORCE_RANGE = (2e4, 2e6)                                            # J/kg: below the weakest gas maker, above the strongest gun powder (about 1.2 MJ/kg)
SOURCES = ("nasa_sp8051", "sutton9_igniter", "salama2020")


class IgniterError(ValueError):
    def __init__(self, code: str, message: str, field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = code, message, field, fix


def charge_kg(pressure_pa: float, ambient_pa: float, volume_m3: float, force_j_kg: float) -> float:
    """SOL-16: the charge whose gas takes the free volume from ambient to `pressure_pa`."""
    return (pressure_pa - ambient_pa) * volume_m3 / force_j_kg


def pressure_pa(charge: float, ambient_pa: float, volume_m3: float, force_j_kg: float) -> float:
    """SOL-16: the pressure a charge makes when all of it has burned and no heat is lost."""
    return ambient_pa + charge * force_j_kg / volume_m3


def rule_kg(volume_m3: float) -> float:
    """Sutton and Biblarz' empirical charge: 0.12 V^0.7, grams and cubic inches."""
    return RULE_COEFFICIENT * (volume_m3 / IN3) ** RULE_EXPONENT / 1000.0


def motor(values: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict[str, Any]:
    """What the sizing needs of a solved motor: free volume, pressure right after ignition, highest pressure, ambient pressure."""
    geo, nom = values["geometry"], values["nominal"]
    c = nom["curves"]
    k = next((i for i, t in enumerate(c["t_s"]) if t >= nom["t_ignition_s"]), 0)
    return {"free_volume_m3": geo["chamber_volume_m3"] - geo["propellant_volume_m3"], "head_space_m3": float(inputs.get("free_volume_m3") or 0.0),
            "start_pressure_Pa": c["pc_Pa"][k], "peak_pressure_Pa": max(nom["pc_max_Pa"], (values.get("hot") or nom)["pc_max_Pa"]),
            "ambient_Pa": float(inputs.get("ambient_p_Pa") or 101325.0)}


def _number(body: Mapping[str, Any], key: str, lo: float, hi: float, what: str) -> float | None:
    v = body.get(key)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise IgniterError("BAD_VALUE", f"{what} must be a number from {lo:g} to {hi:g}", key)
    return float(v)


def check(body: Any, ambient_pa: float = 0.0) -> dict[str, Any]:
    """The user's choices, checked; numbers that stand for the motor's own are left out."""
    if not isinstance(body, Mapping):
        raise IgniterError("BAD_VALUE", "the choices must be an object", "material")
    name = body.get("material") or "black_powder"
    if name not in MATERIALS:
        raise IgniterError("UNKNOWN_MATERIAL", f"there is no igniter charge called {name!r}", "material", "choose one of the list, or enter a datasheet's number")
    out: dict[str, Any] = {"material": name, "target_Pa": _number(body, "target_Pa", 1e4, 1e8, "the pressure to reach, in Pa,"), "charge_kg": _number(body, "charge_kg", 1e-6, 100.0, "the charge you have, in kg,"),
                           "force_J_kg": _number(body, "force_J_kg", *FORCE_RANGE, "the gas force, in J/kg,") if name == "own" else None}
    if name == "own" and out["force_J_kg"] is None:
        raise IgniterError("FORCE_MISSING", "the gas force of this igniter is not known", "force_J_kg", "enter the force (impetus) of its datasheet")
    if out["target_Pa"] is not None and out["target_Pa"] <= ambient_pa:
        raise IgniterError("BAD_VALUE", "the pressure to reach must be above the pressure of the air around the motor", "target_Pa", "pressures are absolute")
    return {k: v for k, v in out.items() if v is not None}


def size(m: Mapping[str, Any], choice: Mapping[str, Any]) -> dict[str, Any]:
    """SOL-16: the charge for the motor `m` (from `motor`) with the checked `choice`; SI."""
    mat = MATERIALS[choice["material"]]
    force = choice.get("force_J_kg") or mat["force_J_kg"]
    V, pa = m["free_volume_m3"], m["ambient_Pa"]
    if V <= 0:
        raise IgniterError("NO_VOLUME", "this motor has no free volume: nothing for the gas to fill", "free_volume_m3", "enter the head space on the Define tab")
    target = choice.get("target_Pa") or m["start_pressure_Pa"]
    need, rule = charge_kg(target, pa, V, force), rule_kg(V)
    out: dict[str, Any] = {"label": LABEL, "material": dict(mat, id=choice["material"], force_J_kg=force), "free_volume_m3": V, "ambient_Pa": pa, "target_Pa": target, "target_own": "target_Pa" in choice,
                           "start_pressure_Pa": m["start_pressure_Pa"], "peak_pressure_Pa": m["peak_pressure_Pa"], "charge_kg": need, "rule_kg": rule, "warnings": [],
                           "practice": {"motors": len(MOTORS), "low_kg": need * min(u / g for u, _, g in MOTORS), "high_kg": need * max(u / g for u, _, g in MOTORS),
                                        "rule_low": min(u / r for u, r, _ in MOTORS), "rule_high": max(u / r for u, r, _ in MOTORS)}}
    warn = out["warnings"]
    if m["head_space_m3"] <= 0:
        warn.append("The head space is not entered, so only the ports and gaps of the grain count. Enter the free volume in front of the grain and behind it on the Define tab: the charge grows with it.")
    if target > m["peak_pressure_Pa"] * (1 + 1e-9):
        warn.append("The pressure to reach is above the highest pressure of the burn. An igniter that strong can open the case.")
    have = choice.get("charge_kg")
    if have is not None:
        p = pressure_pa(have, pa, V, force)
        out["have"] = {"charge_kg": have, "pressure_Pa": p, "of_start": p / m["start_pressure_Pa"]}
        if p > m["peak_pressure_Pa"]:
            warn.append("The charge you have makes more pressure than the highest of the burn. An igniter that strong can open the case.")
        elif p < 0.5 * target:
            warn.append("The charge you have reaches less than half of the pressure asked for. The motor may light late or not at all.")
    return out
