# V-THERMO-30 source

- Custom KNO3 in data/propellants/ingredients.json uses the formula and dHf(298.15) =
  -494000 J/mol of NASA thermo.inp species KNO3(a) (Gurvich 1982).
- The same KNSB point is solved twice, once with the custom reactant and once with CEA's
  database KNO3(a). Agreement shows the custom-reactant path (RQ3) carries formula and
  enthalpy into CEA correctly.
