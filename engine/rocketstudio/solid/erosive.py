"""SOL-06: erosive-burning screening with the universal correlation of Mukunda and Paul.

    eta = r / r0 = 1 + 0.023 (g^0.8 - g_th^0.8) H(g - g_th)
    g = g0 (Re0 / 1000)^(-0.125),   g0 = G / (rho_p r0),   Re0 = rho_p r0 d_h / mu,   g_th = 35

H. S. Mukunda and P. J. Paul, "Universal behaviour in erosive burning of solid propellants",
Combustion and Flame 109 (1997) 224-236, eq. (10)-(11) with K1 = 0.023 and g_th = 35; the same
form is restated as eq. (1) of Mukunda, Paul, Javed and Chakraborty, Acta Astronautica 93 (2014),
who give its accuracy as +/- 10 % of the data it was fitted to. G is the mass flux through the
port, r0 the burn rate without cross-flow, d_h the hydraulic diameter of the port (4 x port area
/ burning perimeter) and mu the gas viscosity.

Screening only (label ESTIMATE): the ratio is evaluated at the aft end of every segment at every
instant of the nominal burn and reported; it is not fed back into the chamber pressure. It runs
only when a gas viscosity is available (entered, or from NASA CEA transport properties);
otherwise the result says that it was skipped and why (SOL-06).
"""

from __future__ import annotations

from typing import Any

import numpy as np

K1 = 0.023
G_THRESHOLD = 35.0
RE_EXPONENT = -0.125
METHOD = ("Mukunda and Paul, Combustion and Flame 109 (1997) 224-236: eta = 1 + 0.023 (g^0.8 - 35^0.8) H(g - 35), "
          "g = (G / (rho_p r0)) (Re0 / 1000)^-0.125, Re0 = rho_p r0 d_h / mu")


def ratio(G, rho_p: float, r0, d_h, mu: float):
    """(eta, g) of the correlation; arrays broadcast. Zero burn rate or no port gives eta = 1."""
    G, r0, d_h = np.asarray(G, dtype=float), np.asarray(r0, dtype=float), np.asarray(d_h, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        g0 = G / (rho_p * r0)
        re0 = rho_p * r0 * d_h / mu
        g = g0 * (re0 / 1000.0) ** RE_EXPONENT
    g = np.where(np.isfinite(g) & (r0 > 0) & (d_h > 0), g, 0.0)
    eta = 1.0 + K1 * (np.maximum(g, G_THRESHOLD) ** 0.8 - G_THRESHOLD ** 0.8)
    return eta, g


def screen(geo: Any, channels: dict, rho_p: float, mu: float | None, t_from: float = 0.0) -> dict[str, Any]:
    """Erosive screening of a simulated burn (nominal temperature), from time t_from on (the end
    of the ignition fill: the port flow is not quasi-steady while the chamber fills)."""
    if mu is None:
        return {"status": "skipped", "max_ratio": None, "method": METHOD, "label": "ESTIMATE",
                "reason": "no gas viscosity is available: this thermochemistry source gives no transport properties and "
                          "none was entered (propellant.viscosity_Pa_s)"}
    w = channels["web_m"]
    r0 = channels["burn_rate_m_s"]
    seg_ab = np.array([np.interp(w, geo.w, a) for a in geo.seg_burning_area])
    seg_ap = np.array([np.interp(w, geo.w, a) for a in geo.seg_port_area])
    seg_per = np.array([np.interp(w, geo.w, a) for a in geo.seg_perimeter])
    mdot = np.cumsum(seg_ab, axis=0) * rho_p * r0
    with np.errstate(divide="ignore", invalid="ignore"):
        G = np.where(seg_ap > 0, mdot / seg_ap, 0.0)
        d_h = np.where(seg_per > 0, 4.0 * seg_ap / seg_per, 0.0)
    G = np.nan_to_num(G)
    d_h = np.nan_to_num(d_h)
    eta, g = ratio(G, rho_p, r0[None, :], d_h, mu)
    late = channels["t_s"] >= t_from
    eta = np.where(late[None, :], eta, 1.0)
    g = np.where(late[None, :], g, 0.0)
    k = int(np.argmax(eta))
    s, i = divmod(k, eta.shape[1])
    return {"status": "screened", "method": METHOD, "label": "ESTIMATE", "viscosity_Pa_s": float(mu),
            "max_ratio": float(eta[s, i]), "g_max": float(g.max()), "g_threshold": G_THRESHOLD,
            "at": {"segment": int(s) + 1, "t_s": float(channels["t_s"][i]), "mass_flux_kg_m2s": float(G[s, i]),
                   "hydraulic_diameter_m": float(d_h[s, i])},
            "erosive": bool(g.max() > G_THRESHOLD),
            "note": "screening value at the aft end of each segment; chamber pressure is not corrected for it"}
