# The flight computer bench (FLT-25)

The bench plays the simulated flight to a flight computer on your desk. The app flies the solved flight again with sensors on board, sends
each reading over a serial or USB port at the moment at which the sensor would have read it, and listens to what the computer answers. Each
event that comes back lands on the timeline beside the planned one.

You do not need a flight computer to try it: in the loop-back, one made of software sits at the other end of the line.

## Safety

**Take every igniter, e-match and charge off the flight computer before a test.** It switches its outputs as it does in flight. Put a lamp,
an LED with a resistor or the computer's own buzzer in their place. The app asks for your word before each test with a real port and does not
start without it.

The bench tests when the computer decides, not whether an output can fire an e-match. What the computer decides does not change the
simulated flight either: a drogue fired late does not make this rocket fall longer.

## A first test, without hardware

1. Solve a flight on the Flight page. The bench needs a 6-DOF flight, because the sensors turn with the rocket.
2. Open Flight Computer Bench. The connection is "Loop-back" and the computer "Practice computer".
3. Press "Start test". The flight plays in real time, from some seconds on the pad to some seconds after the last parachute.
4. The table says for each event when it was planned, when it came and how far apart the two are.

The practice computer sees the stream and nothing else. It finds launch in the acceleration, apogee and the parachute heights in the air
pressure. The perfect computer answers each rule at the planned moment. The wire sends everything straight back.

## A test with a real computer

1. The computer's firmware has to read its sensors from the port instead of from the chips. No commercial altimeter that was looked at
   (Altus Metrum, Featherweight, CATS) does that as sold. A board with the PX4 autopilot does, over MAVLink. A board with firmware of your own
   does once you add a receiver such as the one on the Format tab.
2. Take igniters, e-matches and charges off. Plug the board in and choose "Serial or USB port" and its port. Set the baud rate that the
   firmware uses. A board with a USB port of its own (Teensy, Arduino Leonardo, ESP32-S3) ignores the baud rate: tick "The board has a USB port of its own".
3. Many boards start again when a port is opened. The bench waits before it sends (2 s at first), and can also wait for a text such as `READY`.
4. Set a rule for each event: what the computer writes or switches when it acts, and how early or late it may be.
5. Give your word that nothing can fire, and press "Start test".

A line that comes back unchanged means that the bench hears itself: TX and RX are joined, or the board sends an echo.

## The stream of text lines

One line for each moment at which at least one sensor reads. With the sensors of a new project, at 100, 100, 50 and 5 readings a second, that is 100 lines a
second. A line is due at its moment, counted from the first line by the computer's steady clock. A line that leaves late does not move the
lines after it.

A line is ASCII and holds, in this order:

1. the word at its start, `$SIM` at first, and a separator. No word, no separator
2. the columns, with the separator between them: comma, semicolon, tab or space
3. `*` and the check value, when one is chosen
4. the line end: LF (`\n`) or CR LF (`\r\n`)

With the settings of a new project, four lines look like this:

```
$SIM,0,-1.23,0.57,98.77,-0.0123,0.0234,-1.2346,88765.4,32.940000,-106.910000,2635.5,15*53
$SIM,10,-1.23,0.57,98.77,-0.0123,0.0234,-1.2346,88765.4,32.940000,-106.910000,2635.5,3*55
$SIM,20,-1.23,0.57,98.77,-0.0123,0.0234,-1.2346,88765.4,32.940000,-106.910000,2635.5,7*52
$SIM,30,-1.23,0.57,98.77,-0.0123,0.0234,-1.2346,88765.4,32.940000,-106.910000,2635.5,3*57
```

**Numbers** are plain decimals with a point and the digits of their column. No thousands separators, no exponent, no `-0.00`.

**Header.** On request a first line names the columns: `#` and the names, without a check value.

### Columns

Any of these, in any order, each with one of its units and 0 to 9 digits. A column may appear twice with different units.

| Column | Name | Units |
|---|---|---|
| Time since the first line | `clock` | s, ms, us |
| Flight time, negative before ignition | `time` | s, ms |
| Number of the line, from 0 | `line` | |
| Acceleration, axes x, y, z | `accel_x` `accel_y` `accel_z` | m/s2, g, mg |
| Turning rate, axes x, y, z | `gyro_x` `gyro_y` `gyro_z` | rad/s, deg/s |
| Air pressure | `pressure` | Pa, hPa, kPa |
| Pressure altitude in the standard atmosphere | `pressure_altitude` | m, ft |
| Latitude, north positive | `latitude` | deg, 1e-7 deg |
| Longitude, east positive | `longitude` | deg, 1e-7 deg |
| GNSS height above sea level | `gnss_altitude` | m, ft, mm |
| Which sensors are new in this line | `fresh` | |

- **Acceleration** is what an accelerometer reads: about +9.8 m/s2 along the axis that points up when the rocket stands on the pad, near 0 in
  free flight.
- **Axes** are the board's. "The axis that points to the nose" (+z at first) says how the board sits in the rocket. The other two follow by
  a turn, never by a mirror image.
- **`fresh`** is a sum: 1 for the accelerometer, 2 for the gyroscope, 4 for the barometer, 8 for the GNSS. 15 means that all four are new.

### A sensor without a new reading

"Repeats its last reading" fills the cell with what the sensor read last. "Leaves its cells empty" writes nothing between the separators and needs
another separator than the space. Before a sensor's first reading its cells are empty, or `nan` where spaces separate the columns.

### Check value

It covers every byte before the `*`. A `$` at the very start is left out, as in NMEA 0183. Capital hexadecimal digits.

| Choice | Digits | How |
|---|---|---|
| XOR | 2 | all bytes XORed, as in NMEA 0183 |
| CRC-16/CCITT-FALSE | 4 | polynomial 0x1021, start 0xFFFF, nothing reflected, no final XOR. The text `123456789` gives `29B1` |

### How much a line carries

A serial line of 115,200 baud carries 11,520 bytes a second (ten bits for each byte with one stop bit and no parity). The Format tab says how
much of it the stream needs. A stream that needs more than the line carries does not start: take columns or digits away, lower the sensors'
rates or raise the baud rate.

## The stream as MAVLink 2

For boards with the PX4 autopilot, set up for hardware-in-the-loop, and for firmware that reads MAVLink. The messages are those of MAVLink's
common dialect (mavlink.io):

| Message | When | What it holds |
|---|---|---|
| HEARTBEAT (0) | the first moment, then once a second | type 6 (a ground station), autopilot 8 (none), state 4 (active) |
| HIL_SENSOR (107) | each moment with a new acceleration, turning rate or pressure | acceleration in m/s2 and turning rate in rad/s with x to the nose, pressure in hPa, pressure altitude in m, the standard atmosphere's temperature at that pressure in degC |
| HIL_GPS (113) | each new GNSS reading | latitude and longitude in 1e-7 deg, height in mm, speeds north, east and down in cm/s, course, fix type 3 with 10 satellites |

`time_usec` counts from the first line. `fields_updated` says what is new. No magnetometer and no airspeed sensor is simulated: their bits stay
off, so set the board up to do without a compass. The system and component numbers are settings (255 and 190 at first).

Back come HIL_ACTUATOR_CONTROLS (93) and STATUSTEXT (253). The bench reads both.

## What the computer answers

Each rule belongs to one planned event and waits for one of these:

- **A text** in a line that the computer writes, or in a STATUSTEXT. Capital and small letters count as the same. `{t_ms}` or `{t_s}` in the text
  stands for a number: the time the board gives, on the clock of the stream (`clock`). That time then counts instead of the moment of arrival.
  Example: `EVENT DROGUE {t_ms}` finds `EVENT DROGUE 17110`.
- **An input pin** of the serial adapter, CTS, DSR, DCD or RI, that goes on or off. A pyro output reaches it through an optocoupler or a voltage divider:
  the pins of most USB adapters take 3.3 V or 5 V, and a pyro output gives the battery's voltage.
- **An actuator** in HIL_ACTUATOR_CONTROLS, channels 1 to 16, that rises above a limit.

A rule can also say that something must **not** come, such as `ERROR`.

The first match counts, later ones are counted as repeats. An event lands on the flight's own time axis: the moment of arrival, less the
moment at which the first line was due, plus the flight time of the first line.

| Word in the table | Meaning |
|---|---|
| on time | it came between "early by at most" and "late by at most" |
| too early, too late | it came outside that window |
| did not come | the stream ended or was cancelled after the window, and nothing came |
| not reached | the test ended before the window was over |
| unwanted | it came although it must not |
| none, as wanted | it must not come, and it did not |
| not in flight | the solved flight has no such event |

**Timing.** The result says how late the lines left: half of them, 99 of 100, 999 of 1,000 and the worst. When one line in a thousand left later than one sample
period, the page says that the timing was not kept, so that the computer is not blamed for what this program did. A serial port adds its own delay:
the bytes of a line at the baud rate, and up to 16 ms in the buffers of some USB adapters.

## A receiver in C++

The Format tab writes a receiver for the format as you have set it: standard C++ for any board, and a sketch for Arduino boards. "Copy" and "Save" are beside
it. Give the readings to your flight code in the place of the sensors' own, and write a line where the code fires an output.

On an 8-bit board a `double` holds about 7 digits. That is too few for a latitude or a longitude in degrees: use the unit `1e-7 deg` and read those two
cells as whole numbers (`strtol`).

## What leaves the computer

Nothing but the bytes on the serial line. The bench opens no network connection. The project keeps the format, the rules and the tests that you
keep. Which port it was stays on this computer.
