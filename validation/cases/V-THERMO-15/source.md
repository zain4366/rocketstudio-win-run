# V-THERMO-15 source: KNSB

- Reference: `tools/thermo_ref/cantera_ref.py` run in the dev-only venv (Cantera, BSD-3-Clause),
  output `results/T1/cantera_ref.json`. Independent code: chamber HP equilibrium, isentropic
  expansion (shifting = SP equilibrium; frozen = composition fixed at the chamber), throat by
  maximum mass flux, exit by area ratio, c* = pc/G_t, c_vac = u_e + p_e/G_e.
- Shared with CEA on purpose: NASA Glenn species data (Cantera's nasa_gas.yaml and
  nasa_condensed.yaml) and the reactant enthalpies listed in case.yaml with their sources.
- Grid: O/F [1.5, 1.8571428571428572, 2.3333333333333335], pc [1.0, 3.0, 6.0] MPa, area ratio 8.0; shifting and frozen-at-chamber.
- Condensed candidates (Cantera side): ['K2CO3(s)', 'K2CO3(L)', 'KOH(a)', 'KOH(b)', 'KOH(L)', 'C(gr)']; multiphase: always.
- Tolerances: PLAN 8.3, relative: Tc 0.5 %, M 0.5 %, gamma 1 %, c* 0.5 %, Isp 1 % (Isp_vac).
