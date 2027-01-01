# T3 summary

<!-- tables:start (written by tools/run_T3.py report) -->
### Analytic cases (threshold 0.1 %)

| Case | Engine | Quantity | Value | Closed form | Error |
|---|---|---|---|---|---|
| V-FLT-10 | rocketpy | burnout_altitude_m | 798.0574 | 798.0510 | +0.00081 % |
| V-FLT-10 | fast3dof | burnout_altitude_m | 798.0510 | 798.0510 | -0.00000 % |
| V-FLT-10 | rocketpy | burnout_speed_m_s | 421.0646 | 421.0647 | -0.00003 % |
| V-FLT-10 | fast3dof | burnout_speed_m_s | 421.0647 | 421.0647 | +0.00000 % |
| V-FLT-11 | rocketpy | apogee_altitude_m | 9837.6795 | 9837.6055 | +0.00075 % |
| V-FLT-11 | fast3dof | apogee_altitude_m | 9837.6055 | 9837.6055 | +0.00000 % |
| V-FLT-11 | rocketpy | apogee_time_s | 46.9364 | 46.9367 | -0.00048 % |
| V-FLT-11 | fast3dof | apogee_time_s | 46.9367 | 46.9367 | -0.00000 % |

### Wrapper fidelity (threshold 0.5 %)

| Flight | Quantity | Ours | Notebook re-run (1.13.0) | vs re-run | Published | vs published |
|---|---|---|---|---|---|---|
| Bella Lui (EPFL Rocket Team, 2020) | apogee_agl_m | 460.351 | 460.378 | -0.0060 % | 460.54 | -0.0411 % |
| Bella Lui (EPFL Rocket Team, 2020) | max_speed_m_s | 86.185 | 86.191 | -0.0069 % | 86.219 | -0.0397 % |
| Bella Lui (EPFL Rocket Team, 2020) | apogee_time_s | 10.605 | 10.605 | -0.0031 % | 10.608 | -0.0314 % |
| NDRT 2020 (Notre Dame Rocketry Team) | apogee_agl_m | 1297.480 | 1297.480 | +0.0000 % | 1293.43 | +0.3131 % |
| NDRT 2020 (Notre Dame Rocketry Team) | max_speed_m_s | 173.100 | 173.100 | +0.0000 % | 173.142 | -0.0245 % |
| NDRT 2020 (Notre Dame Rocketry Team) | apogee_time_s | 16.678 | 16.678 | +0.0000 % | 16.65 | +0.1670 % |
| Valetudo (Projeto Jupiter, LASC 2019) | apogee_agl_m | 812.419 | 812.608 | -0.0232 % | 815.26 | -0.3485 % |
| Valetudo (Projeto Jupiter, LASC 2019) | max_speed_m_s | 123.909 | 123.936 | -0.0215 % | 124.036 | -0.1020 % |
| Valetudo (Projeto Jupiter, LASC 2019) | apogee_time_s | 13.958 | 13.959 | -0.0095 % | 13.978 | -0.1423 % |

### Measured flights (Bella Lui target 2 %)

| Flight | Ours apogee AGL (m) | Measured (m) | Error | Measured value source |
|---|---|---|---|---|
| Bella Lui (EPFL Rocket Team, 2020) | 460.35 | 458.97 | +0.30 % | max of the filtered altimeter altitude (bella_lui_flight_data_filtered.csv, first 573 rows), as in the notebook |
| NDRT 2020 (Notre Dame Rocketry Team) | 1297.48 | 1320.29 | -1.73 % | max of altimeter altitude (ndrt_2020_flight_data.csv, ft / 3.281) and of its Savitzky-Golay (51, 3) derivative, as in the notebook; the notebook's notes also give 4,320 ft (1316.74 m) as the reported altitude |
| Valetudo (Projeto Jupiter, LASC 2019) | 812.42 | 860.00 | -5.53 % | flight recordings were lost; the team recovered the apogee (860 m AGL) only, as stated in the notebook |

### Own 3-DOF vs RocketPy, 10-rocket set (threshold 5 %, 100 ms; T12: pitch term, worst <= 3.07 %)

| Case | Rocket | Max Mach | Burn (s) | Margin RocketPy (cal) | Margin ours (cal) | Atmosphere | RocketPy apogee (m) | 3-DOF pitch term (m) | Error | Error, gravity turn (T3) | Error if thrust follows airflow | 3-DOF time, gravity turn (ms) | 3-DOF time, pitch term (ms) | RocketPy time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| V-FLT-01 | Bella Lui (EPFL Rocket Team, 2020) | 0.25 | 2.43 | 2.78 | 2.78 | reanalysis | 460.4 | 460.4 | +0.02 % | +0.09 % | -0.42 % | 8.3 | 29.1 | 0.24 |
| V-FLT-02 | NDRT 2020 (Notre Dame Rocketry Team) | 0.52 | 3.43 | 4.02 | 4.02 | reanalysis | 1297.5 | 1297.2 | -0.02 % | +1.63 % | -26.63 % | 12.6 | 40.4 | 0.30 |
| V-FLT-03 | Valetudo (Projeto Jupiter, LASC 2019) | 0.37 | 5.27 | 2.95 | 2.95 | standard | 812.4 | 814.3 | +0.24 % | +0.05 % | +0.05 % | 16.0 | 51.5 | 0.21 |
| V-FLT-21 | Calisto (RocketPy example rocket) | 0.86 | 3.90 | 2.19 | 2.19 | layered | 3313.8 | 3316.7 | +0.09 % | -0.36 % | -0.46 % | 17.9 | 55.0 | 0.79 |
| V-FLT-22 | Dart-98 (short burn, supersonic) | 1.71 | 1.38 | 3.14 | 3.14 | layered | 5294.0 | 5276.1 | -0.34 % | -0.48 % | -0.38 % | 15.2 | 47.9 | 0.57 |
| V-FLT-23 | Lazy-75 (long burn, low thrust) | 1.11 | 12.50 | 2.22 | 2.22 | standard | 6115.0 | 6127.4 | +0.20 % | +0.17 % | +0.17 % | 36.6 | 119.0 | 0.51 |
| V-FLT-24 | Sustainer-75 (long burn, supersonic) | 1.49 | 11.50 | 2.56 | 2.56 | layered | 7474.3 | 7440.0 | -0.46 % | +0.43 % | -1.81 % | 35.3 | 114.3 | 0.68 |
| V-FLT-25 | Sport-102 (subsonic, 2.5 s burn) | 0.58 | 2.50 | 2.70 | 2.70 | layered | 1631.9 | 1629.3 | -0.16 % | +2.54 % | -15.05 % | 12.6 | 37.6 | 0.26 |
| V-FLT-26 | Punch-82 (short burn, transonic) | 0.90 | 1.19 | 2.39 | 2.39 | standard | 3098.8 | 3083.7 | -0.49 % | -0.49 % | -0.49 % | 13.9 | 39.5 | 0.31 |
| V-FLT-27 | Dart-75 MD (high altitude, Mach > 2) | 2.86 | 4.37 | 2.81 | 2.81 | layered | 11408.5 | 11347.4 | -0.54 % | -0.52 % | -1.25 % | 25.6 | 84.2 | 0.67 |

### RocketPy timing (V-FLT-21, full flight to landing, two parachutes, LSODA rtol 1e-6)

One flight: 0.804 s (first call 2.193 s).

| Workers | 100 flights (s) | of which pool start-up (s) | Speed-up | Identical to serial | 1,000 flights, extrapolated (s) |
|---|---|---|---|---|---|
| serial | 80.58 | 0 | 1.00 | - | 806 |
| 2 | 44.56 | 1.60 | 1.81 | True | 429 |
| 4 | 36.50 | 2.35 | 2.21 | True | 341 |
| 6 | 38.11 | 3.68 | 2.11 | True | 344 |
| 8 | 39.34 | 4.86 | 2.05 | True | 344 |

Machine load during timing (CPU %, free memory, busiest processes):

- before single flights (17:23:52): CPU 0 %, free 13480 of 16379 MB; windowsterminal 1.6 %, windowsazureguestagent 0.4 %, fontdrvhost 0 %, defendersessionhelper 0 %, dwm 0 %, winlogon 0 %
- before pool 2 (17:25:20): CPU 4 %, free 13456 of 16379 MB; windowsterminal 1.6 %, explorer 1.2 %, system 0.4 %, svchost 0.4 %, ctfmon 0.4 %, svchost 0 %
- before pool 4 (17:26:08): CPU 3 %, free 13502 of 16379 MB; windowsterminal 1.9 %, fontdrvhost 0 %, csrss 0 %, winlogon 0 %, svchost 0 %, svchost 0 %
- before pool 6 (17:26:47): CPU 4 %, free 13544 of 16379 MB; windowsterminal 1.9 %, dwm 0 %, winlogon 0 %, fontdrvhost 0 %, svchost 0 %, conhost 0 %
- before pool 8 (17:27:28): CPU 1 %, free 13551 of 16379 MB; windowsterminal 2.3 %, dwm 0 %, winlogon 0 %, fontdrvhost 0 %, svchost 0 %, conhost 0 %
- after timing (17:28:11): CPU 8 %, free 13573 of 16379 MB; windowsterminal 1.2 %, dwm 0 %, winlogon 0 %, fontdrvhost 0 %, svchost 0 %, conhost 0 %

### Offline

Socket guard: 0 outbound attempts over 522 RocketPy flights.
<!-- tables:end -->
