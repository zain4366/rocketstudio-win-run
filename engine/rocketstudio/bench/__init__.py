"""T30a (FLT-25, ADR-035): the flight computer test bench. A simulated flight's sensor readings (FLT-21) go to a flight computer over a serial or USB port, each at its moment, and what the
computer answers is compared with the planned events of the flight.

  settings   what the project keeps: the stream's format, the port's settings, one rule per event; what a project starts with
  trace      the readings, one line per moment at which a sensor reads, and the planned events
  text       text lines: columns, units, digits, check values; writing and reading them
  mavlink    MAVLink 2: HEARTBEAT, HIL_SENSOR, HIL_GPS out; HIL_ACTUATOR_CONTROLS and STATUSTEXT back
  ports      a serial port (pySerial's Serial class), or a loop inside this process
  players    who answers in the loop: a practice computer, a perfect one, a plain wire
  runner     the test: pace, what comes back, how late it was
  compare    the rules against the planned events
  example    an example receiver in C++ for the format as it is set

Local hardware only: nothing here opens a network connection."""
