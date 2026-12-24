"""A motor that is colder than on the test stand: less thrust for longer is not modelled, only less thrust.

Scales every point of the thrust curve by `factor`. The burn time and the propellant mass stay as they are, so the total impulse falls by the
same factor.
"""

PARAMS = {"factor": 0.95}


def thrust(t, force, api):
    return force * api.params["factor"]
