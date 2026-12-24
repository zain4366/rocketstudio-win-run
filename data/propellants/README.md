# data/propellants

Performance-only propellant data with a source on every record. No formulation, mixing, casting or manufacturing fields (PRP-07): `rocketstudio.propellants.library.prp07_violations` refuses them, and verify_T7 L2 plants 18 probe records that the guard must reject.

| File | Holds | Since |
|---|---|---|
| `ingredients.json` | reactants for NASA CEA (formula, enthalpy of formation, density), each with a source. Inside the T1 and T5 result hashes: do not edit without re-measuring T1 | T1 |
| `ingredients_ext.json` | reactants added in T7 (dextrose, erythritol, isopropanol), passed to NASA CEA inline; same fields and rules | T7 |
| `library.json` | what the Propellants page offers (PRP-04): 13 liquids, 5 hybrid pairs, 4 solids, with default mixture ratio and pressure (starting values for the page, not data) and, for KNSB and KNDX, the published values verify_T7 S1 compares with | T7 |
| `tables/*.json` | embedded tables for the fallback chain (PRP-06): Tc, molar mass, gamma, c*, vacuum thrust coefficient on an O/F x pc grid, computed by NASA CEA. Results from a table carry the ESTIMATE badge and name the table | T7 |
| `burn_rates.json` | burn-rate laws r = a p^n by pressure range for the solid motor (SOL-04, SOL-11): a, n, range limits, temperature sensitivity (or null with a note), a source on every record, and `verified` per range (checked against the source text or not). KNER and APCP generic are listed as unavailable with the reason | T8 |
| `loss_methods.json` | the five delivered-performance losses (PRP-08): method, citation, constants, and whether each constant was checked against its source | T7 |

Tables are generated, not edited: `python tools/t7/make_tables.py --from-t1` (from T1's measured grid, no CEA needed) or `--cea` (every record NASA CEA can solve; run by `tools/run_T7.ps1`).

User propellants live outside the repository in `<user data>/propellants_custom.json` (same schema, same PRP-07 guard), and can be exported and imported as one file from the Library tab.

A record that cannot be computed says so itself (`"cea": false, "status": "unavailable", "reason": ...`); GOX/PMMA is the one such record (PMMA has no agreed enthalpy of formation in `ingredients.json`).
