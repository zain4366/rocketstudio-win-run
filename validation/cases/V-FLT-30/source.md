# V-FLT-30 Calisto with air brakes: RocketPy's published example

Citation: RocketPy Team, "Air Brakes Example", RocketPy documentation, version 1.4.3 (2024), MIT licence.
Table or figure: the notebook's printed `Flight.info()` output (apogee, burnout) and its set-up cells.
How the numbers were read: copied as text from the stored outputs of the notebook file; no digitising.

**Printed results and set-up:** RocketPy (MIT), `docs/notebooks/air_brakes_example.ipynb`, tag v1.4.3 (commit df968af), the last
version of the notebook with stored outputs; v1.13.0 has only `docs/user/airbrakes.rst`, with no printed results.
**Data files:** RocketPy v1.13.0 (commit 9bd6ad3). All five were compared with v1.4.3's and are identical (line endings aside).

**Axis (x from the nose tip, positive aft):** the notebook uses `tail_to_nose` with the nose tip at 1.278, so x = 1.278 - x_notebook.
CG 1.278; fins 1.278 + 1.04956; tail 1.278 + 1.194656; nozzle 1.278 + 1.255; rail buttons 1.278 - 0.0818 and 1.278 + 0.618.

**Controller (10 Hz):** nothing before burnout; level 0 below 1500 m above ground; then level + 0.1 vz + 0.01 previous_vz^2, the change
limited to 0.2/10 per call. The notebook reads previous_vz from `state_history[-1][5]`. In v1.13.0 history rows start with the time,
so index 5 is vy and vz is index 6: use 6 to fly the controller the notebook describes.

**Check (PLAN T23):** apogee within 1 % of 3013.504 m above ground. **Not flown yet:** `custom_uv`, `airfoil` and `air_brakes` are new
case fields that `flight/rocketpy_adapter.py` does not read yet.
