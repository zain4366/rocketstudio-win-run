# T3 summary

<!-- tables:start (written by tools/run_T3.py report) -->
### Analytic cases (threshold 0.1 %)

| Case | Engine | Quantity | Value | Closed form | Error |
|---|---|---|---|---|---|
| V-FLT-10 | rocketpy | burnout_altitude_m | 798.0586 | 798.0510 | +0.00095 % |
| V-FLT-10 | fast3dof | burnout_altitude_m | 798.0510 | 798.0510 | -0.00000 % |
| V-FLT-10 | rocketpy | burnout_speed_m_s | 421.0618 | 421.0647 | -0.00069 % |
| V-FLT-10 | fast3dof | burnout_speed_m_s | 421.0647 | 421.0647 | +0.00000 % |
| V-FLT-11 | rocketpy | apogee_altitude_m | 9837.3938 | 9837.6055 | -0.00215 % |
| V-FLT-11 | fast3dof | apogee_altitude_m | 9837.6055 | 9837.6055 | +0.00000 % |
| V-FLT-11 | rocketpy | apogee_time_s | 46.9358 | 46.9367 | -0.00187 % |
| V-FLT-11 | fast3dof | apogee_time_s | 46.9367 | 46.9367 | -0.00000 % |

### Wrapper fidelity (threshold 0.5 %)

| Flight | Quantity | Ours | Notebook re-run (1.13.0) | vs re-run | Published | vs published |
|---|---|---|---|---|---|---|
| Bella Lui (EPFL Rocket Team, 2020) | apogee_agl_m | 460.567 | 460.537 | +0.0066 % | 460.54 | +0.0059 % |
| Bella Lui (EPFL Rocket Team, 2020) | max_speed_m_s | 86.221 | 86.218 | +0.0036 % | 86.219 | +0.0026 % |
| Bella Lui (EPFL Rocket Team, 2020) | apogee_time_s | 10.608 | 10.608 | +0.0035 % | 10.608 | -0.0002 % |
| NDRT 2020 (Notre Dame Rocketry Team) | apogee_agl_m | 1293.338 | 1293.338 | +0.0000 % | 1293.43 | -0.0071 % |
| NDRT 2020 (Notre Dame Rocketry Team) | max_speed_m_s | 173.134 | 173.134 | +0.0000 % | 173.142 | -0.0046 % |
| NDRT 2020 (Notre Dame Rocketry Team) | apogee_time_s | 16.648 | 16.648 | +0.0000 % | 16.65 | -0.0094 % |
| Valetudo (Projeto Jupiter, LASC 2019) | apogee_agl_m | 815.102 | 814.977 | +0.0152 % | 815.26 | -0.0194 % |
| Valetudo (Projeto Jupiter, LASC 2019) | max_speed_m_s | 124.025 | 124.021 | +0.0034 % | 124.036 | -0.0090 % |
| Valetudo (Projeto Jupiter, LASC 2019) | apogee_time_s | 13.978 | 13.977 | +0.0063 % | 13.978 | -0.0018 % |

### Measured flights (Bella Lui target 2 %)

| Flight | Ours apogee AGL (m) | Measured (m) | Error | Measured value source |
|---|---|---|---|---|
| Bella Lui (EPFL Rocket Team, 2020) | 460.57 | 458.97 | +0.35 % | max of the filtered altimeter altitude (bella_lui_flight_data_filtered.csv, first 573 rows), as in the notebook |
| NDRT 2020 (Notre Dame Rocketry Team) | 1293.34 | 1320.29 | -2.04 % | max of altimeter altitude (ndrt_2020_flight_data.csv, ft / 3.281) and of its Savitzky-Golay (51, 3) derivative, as in the notebook; the notebook's notes also give 4,320 ft (1316.74 m) as the reported altitude |
| Valetudo (Projeto Jupiter, LASC 2019) | 815.10 | 860.00 | -5.22 % | flight recordings were lost; the team recovered the apogee (860 m AGL) only, as stated in the notebook |

### Own 3-DOF vs RocketPy, 10-rocket set (threshold 5 %, 100 ms; T12: pitch term, worst <= 3.07 %)

| Case | Rocket | Max Mach | Burn (s) | Margin RocketPy (cal) | Margin ours (cal) | Atmosphere | RocketPy apogee (m) | 3-DOF pitch term (m) | Error | Error, gravity turn (T3) | Error if thrust follows airflow | 3-DOF time, gravity turn (ms) | 3-DOF time, pitch term (ms) | RocketPy time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| V-FLT-01 | Bella Lui (EPFL Rocket Team, 2020) | 0.25 | 2.43 | 2.78 | 2.78 | reanalysis | 460.6 | 460.4 | -0.03 % | +0.05 % | -0.47 % | 6.7 | 19.4 | 0.17 |
| V-FLT-02 | NDRT 2020 (Notre Dame Rocketry Team) | 0.52 | 3.43 | 4.02 | 4.02 | reanalysis | 1293.3 | 1297.6 | +0.33 % | +1.96 % | -26.40 % | 9.9 | 26.4 | 0.22 |
| V-FLT-03 | Valetudo (Projeto Jupiter, LASC 2019) | 0.37 | 5.27 | 2.95 | 2.95 | standard | 815.1 | 814.4 | -0.09 % | -0.28 % | -0.28 % | 13.8 | 33.9 | 0.19 |
| V-FLT-21 | Calisto (RocketPy example rocket) | 0.86 | 3.90 | 2.19 | 2.19 | layered | 3316.9 | 3316.8 | -0.00 % | -0.46 % | -0.55 % | 14.4 | 36.0 | 0.57 |
| V-FLT-22 | Dart-98 (short burn, supersonic) | 1.71 | 1.38 | 3.14 | 3.14 | layered | 5295.9 | 5276.1 | -0.37 % | -0.52 % | -0.41 % | 12.3 | 32.4 | 0.42 |
| V-FLT-23 | Lazy-75 (long burn, low thrust) | 1.11 | 12.50 | 2.22 | 2.22 | standard | 6116.6 | 6127.4 | +0.18 % | +0.14 % | +0.14 % | 32.1 | 86.6 | 0.39 |
| V-FLT-24 | Sustainer-75 (long burn, supersonic) | 1.50 | 11.50 | 2.56 | 2.56 | layered | 7460.8 | 7440.2 | -0.28 % | +0.61 % | -1.63 % | 38.9 | 100.8 | 0.80 |
| V-FLT-25 | Sport-102 (subsonic, 2.5 s burn) | 0.58 | 2.50 | 2.70 | 2.70 | layered | 1623.5 | 1629.5 | +0.37 % | +3.07 % | -14.62 % | 9.9 | 24.8 | 0.25 |
| V-FLT-26 | Punch-82 (short burn, transonic) | 0.90 | 1.19 | 2.39 | 2.39 | standard | 3099.9 | 3083.7 | -0.52 % | -0.52 % | -0.52 % | 11.5 | 26.4 | 0.24 |
| V-FLT-27 | Dart-75 MD (high altitude, Mach > 2) | 2.86 | 4.37 | 2.81 | 2.81 | layered | 11398.7 | 11347.5 | -0.45 % | -0.43 % | -1.16 % | 20.5 | 56.8 | 0.49 |

### RocketPy timing (V-FLT-21, full flight to landing, two parachutes, LSODA rtol 1e-6)

One flight: 0.595 s (first call 1.792 s).

| Workers | 100 flights (s) | of which pool start-up (s) | Speed-up | Identical to serial | 1,000 flights, extrapolated (s) |
|---|---|---|---|---|---|
| serial | 60.91 | 0 | 1.00 | - | 609 |
| 2 | 33.49 | 1.43 | 1.82 | True | 319 |
| 4 | 26.56 | 1.91 | 2.29 | True | 245 |
| 6 | 27.96 | 3.01 | 2.18 | True | 247 |
| 8 | 29.05 | 3.90 | 2.10 | True | 248 |

Machine load during timing (CPU %, free memory, busiest processes):

- before single flights (06:08:58): CPU 18 %, free 13430 of 16379 MB; windowsterminal 1.2 %, dwm 0.8 %, system 0.8 %, svchost 0.4 %, explorer 0.4 %, svchost 0 %
- before pool 2 (06:10:05): CPU 2 %, free 13379 of 16379 MB; windowsterminal 1.6 %, system 0.4 %, taskhostw 0 %, defendersessionhelper 0 %, sihost 0 %, svchost 0 %
- before pool 4 (06:10:41): CPU 4 %, free 13389 of 16379 MB; windowsterminal 1.2 %, system 0.4 %, svchost 0 %, taskhostw 0 %, svchost 0 %, sihost 0 %
- before pool 6 (06:11:11): CPU 4 %, free 13430 of 16379 MB; windowsterminal 0.8 %, dwm 0.4 %, svchost 0 %, defendersessionhelper 0 %, taskhostw 0 %, csrss 0 %
- before pool 8 (06:11:42): CPU 7 %, free 13433 of 16379 MB; windowsterminal 1.6 %, registry 0.4 %, fontdrvhost 0 %, dwm 0 %, defendersessionhelper 0 %, taskhostw 0 %
- after timing (06:12:13): CPU 2 %, free 13510 of 16379 MB; svchost 7.8 %, svchost 7.4 %, svchost 6.6 %, svchost 3.9 %, svchost 3.1 %, svchost 2.3 %

### Offline

Socket guard: 0 outbound attempts over 522 RocketPy flights.
<!-- tables:end -->
