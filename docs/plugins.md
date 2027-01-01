# Flight plugins (FLT-16)

A plugin is one Python file that changes a flight or adds numbers to its result: a control law for the air brakes, another drag curve, a
weaker motor, another wind, an extra calculation after the landing.

Plugins are **off** until you switch them on in Settings, Plugins. A plugin is a program: it runs with your rights on your computer. Read a
file before you trust it, and use only files from people you know.

## From a file to a flight

1. Settings, Plugins, "Open the folder" shows the plugins folder. Put the `.py` file itself there: not a link, not a folder. "Copy the
   examples" puts the five files described below there.
2. Look at the file's text on the page and press "Trust exactly this text". Trust belongs to the file's content (its SHA-256): when one byte
   changes, the file no longer runs until you look at it and trust it again.
3. Switch plugins on. This switch, the list of trusted files and Online data are never part of a settings file you import.
4. On the Flight page, open "Python plugins" and tick the file for this project. Its parameters are shown there and belong to the project.

The project stores the name and the SHA-256 of each plugin it flies, not the file. On a computer where that file is missing, changed or not
trusted the project opens, its stored results stay readable, and the flight does not run until you decide.

Every result of such a flight carries "modified by plugin <name> <hash>" on its cards, beside the page's badges, on every page of every
report, and in the tables you export. Its badge is ESTIMATE. The 3-DOF engine does not fly plugins and says so.

## In a Monte Carlo

Every run flies with the plugins of the flight, and the result carries their mark. Each run starts them afresh, so nothing is left over from
the run before. Files that a plugin writes are thrown away, and `results` is not called: a thousand folders help nobody. A plugin that hangs,
fails or reaches for the network fails its own run, with its name in the runs table, and the other runs go on.

The same seed gives the same runs again, also for a plugin that draws random numbers with `random` or `numpy.random`, because both start
from the run's own seed. A generator of your own starts there too when you write `numpy.random.default_rng(numpy.random.randint(2**31))`;
`default_rng()` with nothing in the brackets starts somewhere else each time.

## What a plugin cannot do

The flight runs in a process of its own that ends with the flight. In it, a plugin cannot open a network connection, look a name up, start a
program, load a system library or write outside its own output folder: the attempt fails, is written into the result and the flight stops
(or goes on, when the plugin catches the error; the note stays). A call that takes longer than the limit in Settings (2 s unless you change
it) stops the flight, and the message names the plugin.

This guard stops mistakes and simple misuse. It is not a wall against somebody who writes a plugin to break out of it: that is what reading
the file before you trust it is for.

## Writing one

The file's docstring says what it does. `PARAMS`, a dictionary of plain values, holds what the user may change per project; the values arrive
as `api.params`. Each function named after a hook is called by the flight; the last argument is always `api`:

- `api.params`: the parameters, the file's `PARAMS` with the project's own values over them
- `api.memory`: a dictionary that is empty at the start of every flight (a failure mode is a flight of its own)
- `api.output`: the plugin's own folder, the only place it can write files to
- `api.log(text)`: a line in the plugin's log, shown with the result

All values are in SI units. A hook that returns something that is not a finite number, or breaks its rule, stops the flight with an error that
names the plugin and the hook. Several plugins act in the order they are listed.

The installed app has these for a plugin to import: `numpy`; `scipy` with `constants`, `fft`, `integrate`, `interpolate`, `linalg`, `ndimage`,
`optimize`, `special` and `stats`; and from Python itself `array`, `bisect`, `cmath`, `collections`, `copy`, `csv`, `dataclasses`, `datetime`,
`decimal`, `enum`, `fractions`, `functools`, `heapq`, `io`, `itertools`, `json`, `math`, `operator`, `pathlib`, `random`, `re`, `statistics`,
`string`, `textwrap`, `time` and `typing`.

## Hooks

### air_brakes

`air_brakes(state, api) -> float`

The wanted deployment of the air brakes, from 0 (closed) to 1 (open), asked at the brakes' own rate. It takes the place of the law on the
Flight page; the drag, the area, the fastest change, the highest Mach and 'closed until burnout' set there still hold.

What it gets: state.t (s), altitude (m above ground), altitude_asl, vz, speed (m/s), mach, dynamic_pressure (Pa), deployment (now), and state.apogee(deployment): the predicted height above ground when the brakes stay at that deployment (m).

Example: `hold_apogee.py`

```python
"""Air brakes that stop the climb at a chosen height.

At every step it asks for the predicted apogee with the brakes shut and fully open, and halves the range between them until the predicted
apogee is the target. This is the same method as the built-in "target apogee" law, so both give the same flight.
"""

PARAMS = {"target_m": 1000.0, "halvings": 30}


def air_brakes(state, api):
    target = api.params["target_m"]
    if state.apogee(0.0) <= target:
        return 0.0
    if state.apogee(1.0) >= target:
        return 1.0
    low, high = 0.0, 1.0
    for _ in range(int(api.params["halvings"])):
        middle = 0.5 * (low + high)
        if state.apogee(middle) > target:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)
```

### drag

`drag(mach, cd, motor_on, api) -> float`

The drag coefficient at one Mach number of the flight's drag table. Called once per table point before the flight, for the table with the
motor off and the one with it on.

What it gets: mach, the table's cd, motor_on (True or False). Return the cd to fly, above 0.

Example: `transonic_bump.py`

```python
"""More drag around Mach 1.

Adds a smooth bump to the drag coefficient, highest at Mach `centre`: a way to see what an underestimated transonic drag would do.
"""

import math

PARAMS = {"extra": 0.10, "centre": 1.05, "width": 0.15}


def drag(mach, cd, motor_on, api):
    p = api.params
    return cd * (1.0 + p["extra"] * math.exp(-((mach - p["centre"]) / p["width"]) ** 2))
```

### thrust

`thrust(t, force, api) -> float`

The thrust at one point of a motor's curve. Called once per point before the flight; the propellant mass stays as it is.

What it gets: t (s after ignition), the curve's force (N). Return the force to fly, 0 or more.

Example: `cold_motor.py`

```python
"""A motor that is colder than on the test stand: less thrust for longer is not modelled, only less thrust.

Scales every point of the thrust curve by `factor`. The burn time and the propellant mass stay as they are, so the total impulse falls by the
same factor.
"""

PARAMS = {"factor": 0.95}


def thrust(t, force, api):
    return force * api.params["factor"]
```

### wind

`wind(height, east, north, api) -> (east, north)`

The wind at one height. Called once per height before the flight; between two heights the wind is read linearly.

What it gets: height (m above ground), the air's velocity towards east and north (m/s). Return both.

Example: `sea_breeze.py`

```python
"""A sea breeze under the wind of the launch site.

Adds a wind that is strongest at the ground and gone at `depth_m`; `towards_east` and `towards_north` are its velocity at the ground in m/s.
"""

PARAMS = {"towards_east": 4.0, "towards_north": 0.0, "depth_m": 600.0}


def wind(height, east, north, api):
    p = api.params
    share = max(0.0, 1.0 - height / p["depth_m"])
    return east + share * p["towards_east"], north + share * p["towards_north"]
```

### results

`results(flight, api) -> dict`

Extra numbers after the flight, shown with its summary; the place to write files into api.output.

What it gets: flight.summary (the summary's numbers), flight.events, flight.variables() and flight.series(name) (NumPy arrays; 't' is the time). Return {name: number}, {name: (number, unit)} or {name: text}.

Example: `energy_report.py`

```python
"""The flight's energy: three more numbers beside the summary, and a small CSV file.

Changes nothing in the flight. The file is written into the plugin's own folder, the only place a plugin can write to.
"""

import numpy as np

PARAMS = {"write_file": True}


def results(flight, api):
    t, height, speed, mass = (flight.series(n) for n in ("t", "altitude", "speed", "mass"))
    g = 9.80665
    height = height - height[0]
    potential = mass * g * height
    kinetic = 0.5 * mass * speed ** 2
    top = int(np.nanargmax(height))
    if api.params["write_file"]:
        table = np.column_stack([t, potential, kinetic])
        np.savetxt(api.output / "energy.csv", table, delimiter=",", header="t_s,potential_J,kinetic_J", comments="", fmt="%.6g")
        api.log(f"energy.csv written, {len(t)} rows")
    return {"Potential energy at apogee": (float(potential[top]), "J"),
            "Largest kinetic energy": (float(np.nanmax(kinetic)), "J"),
            "Kinetic energy at landing": (float(kinetic[-1]), "J")}
```
