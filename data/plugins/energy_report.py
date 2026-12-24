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
