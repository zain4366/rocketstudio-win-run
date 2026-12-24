"""rocketstudio.motors: the motor library (MOT-01..04, T10).

library.py      the local database (project motor, generic motors, imported and downloaded files),
                filters, compare tray, import and re-index jobs
thrustcurve.py  the "Download ThrustCurve database" job (ADR-010) and its cache with per-file licence
generic.py      three generic motors solved by our solid engine from inputs kept in the repository
module.py       motor configurations (stages, clusters, ejection delays): project module motor_library
curve.py        numbers of a thrust curve (impulse, class via rocketstudio.units, sparkline, overlay)
"""
