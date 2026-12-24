"""rocketstudio.flight: flight simulation (FLT-01 to FLT-22).

T3 baseline:
* `fast3dof`: own vectorised 3-DOF ascent model for live apogee (QA-04) and batches (T16).
* `atmosphere`: U.S. Standard Atmosphere 1976, layered wind, sampled profiles (FLT-02).
* `cases`: validation/flight case files in our conventions (PLAN 9, ADR-006).
* `rocketpy_adapter`: RocketPy 6-DOF (pinned, ADR-006) driven from our case files, with a
  network guard (ADR-003). Imports RocketPy lazily, so the package works without it.
* `examples` (T2): the packaging example flown by the sidecar's flight button (ADR-007).
"""

from . import atmosphere, fast3dof  # noqa: F401
