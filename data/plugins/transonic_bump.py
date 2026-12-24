"""More drag around Mach 1.

Adds a smooth bump to the drag coefficient, highest at Mach `centre`: a way to see what an underestimated transonic drag would do.
"""

import math

PARAMS = {"extra": 0.10, "centre": 1.05, "width": 0.15}


def drag(mach, cd, motor_on, api):
    p = api.params
    return cd * (1.0 + p["extra"] * math.exp(-((mach - p["centre"]) / p["width"]) ** 2))
