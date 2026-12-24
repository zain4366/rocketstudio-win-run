# rocketstudio.recovery

Built in T14 (STR-04, STR-05, STR-06, STR-08, STR-09, STR-11, STR-12, STR-13, SET-09). SI internally; every function
implementing a feature has the ID in its docstring (PLAN 9).

| File | What |
|---|---|
| `limits.py` | SET-09 limits: the PLAN 8.8 defaults table (the only place the values are written), resolve, merge (stored only when set) |
| `safety.py` | STR-08 safety-check engine: pass / warn / n/a / off per check, labelled "guidance — follow your club's safety code" |
| `descent.py` | Parachute and streamer drag areas, terminal velocity, parachute sizing for a target descent rate |
| `opening.py` | Knacke opening force (Cx, X1), Pflanz X1, fill time, shock-cord energy sizing |
| `charge.py` | Ejection charge by the ideal-gas law (black powder, CO2), labelled "estimate — ground-test it" |
| `shearpins.py` | Shear pins sized both ways (hold under drag and coast loads, separate at the ejection pressure) |
| `events.py` | Deployment events and the descent from apogee: deployment speeds, descent rates, drift layer by layer, landing |
| `module.py` | The pipeline provider (module id `recovery`): ascent (own 3-DOF), devices, joints, parts, everything above |
| `cases.py` | The worked examples of validation/cases/V-REC-01..03 |

Validation: V-REC-01 (parachute sizing), V-REC-02 (Knacke Table 5-7), V-REC-03 (ideal-gas charge). Decisions: ADR-014.
