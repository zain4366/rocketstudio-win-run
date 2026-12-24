"""NOZ-03: flow-separation screening. The one implementation in the app: the solid motor's
ballistics (T8) and the Nozzle page (T9) both call these functions.

Summerfield: separation is expected when the exit pressure falls below about 0.4 of the ambient
pressure (M. Summerfield, C. R. Foster, W. C. Swan, Flow Separation in Overexpanded Supersonic
Exhaust Nozzles, Jet Propulsion 24(9), 1954, pp. 319-321).
Schmucker: p_sep / p_a = (1.88 M - 1)^-0.64 with M the wall Mach number just upstream of
separation, here the exit Mach number (R. H. Schmucker, Flow Processes in Overexpanded Chemical
Rocket Nozzles, Part 1: Flow Separation, NASA TM-77396, 1984; translation of TUM-LRT-TB-7, 1973).
Both are screening rules for a full-flowing nozzle, not predictions of the separated thrust.
"""

from __future__ import annotations

import numpy as np

SUMMERFIELD_RATIO = 0.4
SUMMERFIELD_SOURCE = ("M. Summerfield, C. R. Foster, W. C. Swan, Flow Separation in Overexpanded Supersonic Exhaust Nozzles, "
                      "Jet Propulsion 24(9), 1954: separation when p_e < about 0.4 p_a")
SCHMUCKER_SOURCE = ("R. H. Schmucker, Flow Processes in Overexpanded Chemical Rocket Nozzles, Part 1, NASA TM-77396 (1984): "
                    "p_sep / p_a = (1.88 M - 1)^-0.64")
LABEL = "Screening"


def summerfield_separates(pe, pa, ratio: float = SUMMERFIELD_RATIO):
    """True where the exit pressure pe is below ratio x ambient pressure pa (float or array)."""
    out = pe < ratio * pa
    return bool(out) if np.ndim(out) == 0 else out


def schmucker_ratio(mach: float) -> float:
    """p_sep / p_a at the wall Mach number `mach` (supersonic)."""
    m = float(mach)
    if not m > 1.0:
        raise ValueError("the Schmucker criterion needs a supersonic Mach number")
    return (1.88 * m - 1.0) ** -0.64


def schmucker_separates(pe, pa, mach: float):
    out = pe < schmucker_ratio(mach) * pa
    return bool(out) if np.ndim(out) == 0 else out


def screen(pe: float, pa: float, mach: float, ratio: float = SUMMERFIELD_RATIO) -> list[dict]:
    """Both criteria for one exit pressure and ambient pressure, labelled as screening estimates."""
    rel = None if not pa > 0 else pe / pa
    return [
        {"criterion": "summerfield", "title": "Summerfield", "label": LABEL, "badge": "ESTIMATE", "p_sep_over_pa": float(ratio),
         "pe_over_pa": rel, "separates": bool(pa > 0 and summerfield_separates(pe, pa, ratio)), "source": SUMMERFIELD_SOURCE},
        {"criterion": "schmucker", "title": "Schmucker", "label": LABEL, "badge": "ESTIMATE", "p_sep_over_pa": schmucker_ratio(mach),
         "pe_over_pa": rel, "separates": bool(pa > 0 and schmucker_separates(pe, pa, mach)), "source": SCHMUCKER_SOURCE},
    ]
