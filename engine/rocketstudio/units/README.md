# rocketstudio.units

- **Purpose:** SI unit system, conversions with sources, unit-expression parser, significant-figure formatting, motor class letter.
- **Feature IDs:** SET-01 (quantities and units per system), SH-13 (unit-aware inputs), UX-NF1 (formatting functions; display in T6), PLAN 8.2 (sig figs, motor class)
- **Built in:** T5
- `table.py`: 24 quantities (the nine SET-01 quantities first), every unit an exact rational factor with its source (SI Brochure 9th ed., NIST SP 811 App. B.8). Own module, no pint.
- `parse.py`: `parse("2 in + 5 mm", "length")` -> 0.0558 (exact rational arithmetic, one final rounding); bare numbers take the field's unit; offset units (degC, degF) only alone; error codes in the sidecar shape. `to_si`, `from_si`, `display_unit` (SI / Imperial / per-quantity override).
- `format.py`: `format_quantity(245.26, "isp")` -> "245.3 s"; `format_number`, `format_duration` (mm:ss for flights > 60 s), `motor_class`, `motor_designation` ("J 412"), `motor_label` ("J 412 (1,032 N·s)").
