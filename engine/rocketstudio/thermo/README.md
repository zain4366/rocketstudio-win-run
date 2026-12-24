# rocketstudio.thermo

Chemical equilibrium and rocket performance via NASA CEA (`cea==3.3.4`, Apache-2.0, ADR-002), in SI.

- **Feature IDs:** PRP-01 (equilibrium properties), PRP-02 (nozzle flow: shifting, frozen at chamber, frozen at throat), PRP-05 (custom ingredients)
- **Built in:** T1. Validation cases `validation/cases/V-THERMO-*`, results `results/T1/`.

## API

```python
from rocketstudio import thermo

r = thermo.rocket({"fuel": [["RP-1", 1.0, 298.15]], "oxidizer": [["O2(L)", 1.0, 90.17]]},
                  of=2.6, pc=7.0e6, eps=20.0, model="shifting", ambient_p=101325.0)
r.Tc, r.M, r.gamma, r.Cp, r.mu, r.k, r.Pr          # chamber, SI (K, kg/mol, -, J/(kg K), Pa s, W/(m K), -)
r.c_star, r.Cf_vac, r.Cf_amb, r.Isp_vac, r.Isp_amb  # m/s, -, -, s, s
r.pe, r.Me, r.Te, r.eps                              # Pa, -, K, -
r.chamber / r.throat / r.exit                       # StationState with mole_fractions
r.source                                             # "NASA CEA 3.3.4"

e = thermo.equilibrium("HP", [["RP-1", 0.278, 298.15], ["O2(L)", 0.722, 90.17]], p=7.0e6)
```

- Components: a CEA database name (`"O2(L)"`, `"KNO3(a)"`), an id from `data/propellants/ingredients.json` (`"HTPB"`, `"sorbitol"`), or an inline dict with `formula`, `dHf_kJ_per_mol` (or `dHf_kJ_per_kg`), `T_K` and `source`.
- Exactly one of `eps` (Ae/At ≥ 1) or `pe` (Pa). Infinite-area combustor only.
- `ambient_p` sets `Isp_amb` and `Cf_amb` for this nozzle: c_amb = c_vac − p_a·ε·c*/p_c.
- Headline γ, Cp, k, Pr use frozen values for `frozen_chamber`, equilibrium values otherwise; both sets are on `r.chamber`.
- Conductivity is derived as k = μ·cp/Pr from CEA's own Prandtl number, so it does not depend on the conductivity unit printed in CEA's docstrings.
- Errors raise `ThermoError` with `code, message, why, fix, field` (PLAN 9 error shape).
- Inputs outside PLAN 8.3 ranges give warnings, as does an exit pressure below 40 % of ambient (Summerfield, screening only).

## Units handed to and from CEA

bar, K, kJ/kg, kJ/(kg K), kg/kmol, millipoise, m/s; reactant enthalpy as (J/kg)/R with R = 8314.51 J/(kmol K). All conversions are in `units.py` and unit-tested.
