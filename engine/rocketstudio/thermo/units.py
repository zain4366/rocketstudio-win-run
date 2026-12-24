"""Unit conversions between NASA CEA's native units and SI (PRP-01, PRP-02).

CEA's Python binding performs no unit conversion; its documented units are
(cea 3.3.4, source/bind/python/CEA.pyx docstrings):

    pressure                 bar
    temperature              K
    enthalpy, energy, Gibbs  kJ/kg
    entropy, cp, cv          kJ/(kg K)
    molecular weight M, MW   kg/kmol (= g/mol)
    viscosity                millipoise
    thermal conductivity     microwatt/(cm K)
    velocities, c*, Isp      m/s
    density                  kg/m^3
    reactant enthalpy input  (J/kg) / R with R = 8314.51 J/(kmol K) for hc and HP state

Every factor here is pure arithmetic and is unit-tested without CEA installed.
"""

from __future__ import annotations

G0 = 9.80665                 # m/s^2, standard gravity (PLAN 8.1, BIPM)
BAR = 1.0e5                  # Pa per bar
KJ = 1.0e3                   # J per kJ
MILLIPOISE = 1.0e-4          # Pa s per millipoise (1 P = 0.1 Pa s)
MICROWATT_PER_CM_K = 1.0e-4  # W/(m K) per uW/(cm K)  (1e-6 W / 1e-2 m)
KG_PER_KMOL = 1.0e-3         # kg/mol per kg/kmol


def pa_to_bar(p_pa: float) -> float:
    return p_pa / BAR


def bar_to_pa(p_bar):
    return p_bar * BAR


def kj_to_j(x):
    return x * KJ


def mp_to_pa_s(mu_mp):
    return mu_mp * MILLIPOISE


def uw_cm_k_to_w_m_k(k):
    return k * MICROWATT_PER_CM_K


def kmol_to_mol_mass(m_kg_per_kmol):
    """kg/kmol -> kg/mol."""
    return m_kg_per_kmol * KG_PER_KMOL


def isp_s_from_m_s(c_m_s):
    """Effective exhaust velocity (m/s) -> specific impulse (s) with g0 = 9.80665."""
    return c_m_s / G0
