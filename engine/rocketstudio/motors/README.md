# rocketstudio.motors

Motor library (MOT-01..04, T10): local database of this project's solved motor, three generic solved
motors (data/motors/generic), imported .eng/.rse files and ThrustCurve.org downloads (cached with a
per-file licence manifest, ADR-010; never bundled); filters; compare tray of up to 6; motor
configurations per stage with clusters and ejection delays (project module `motor_library`).

- **Feature IDs:** MOT-01 to MOT-04, SET-06 (download through rocketstudio.net), QA-02 (motor files)
- **Built in:** T10
- **Conventions:** SI internally; the class letter is rocketstudio.units.motor_class (T5).
