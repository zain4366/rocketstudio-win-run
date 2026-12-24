"""A sea breeze under the wind of the launch site.

Adds a wind that is strongest at the ground and gone at `depth_m`; `towards_east` and `towards_north` are its velocity at the ground in m/s.
"""

PARAMS = {"towards_east": 4.0, "towards_north": 0.0, "depth_m": 600.0}


def wind(height, east, north, api):
    p = api.params
    share = max(0.0, 1.0 - height / p["depth_m"])
    return east + share * p["towards_east"], north + share * p["towards_north"]
