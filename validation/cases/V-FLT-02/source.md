# V-FLT-02 NDRT 2020 (Notre Dame Rocketry Team): measured flight

**Source:** RocketPy, `docs/examples/ndrt_2020_flight_sim.ipynb`, tag v1.13.0 (commit 9bd6ad3), MIT licence.
Measured data `ndrt_2020_flight_data.csv`; weather ERA5 extract `ndrt_2020_weather_data_ERA5.nc`;
motor Cesaroni L1395 (`Cesaroni_4895L1395-P.eng`); all from the RocketPy repository.

**Conversion to our axis.** The notebook already uses `nose_to_tail` with the nose tip at 0, so
positions pass through unchanged. Its motor uses `combustion_chamber_to_nozzle` with the grains'
centre at -0.35 m, i.e. 0.35 m forward of the nozzle (our `*_fwd_of_nozzle_m` = 0.35); the motor
origin (nozzle) is at 3.391 m.

**Measured.** Notebook method: max altimeter altitude 1320.29 m AGL (the notebook's notes also quote
4,320 ft = 1316.74 m as reported), max vertical speed 164.21 m/s from the filtered derivative.
Parachute noise removed as in V-FLT-01 (after apogee; no compared number changes).
