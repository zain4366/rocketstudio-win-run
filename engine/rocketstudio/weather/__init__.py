"""FLT-02: weather and terrain from the Download buttons (T23, ADR-023 decisions 1 to 4; hosts in ADR-003 amendment 3).

grib2.py     GRIB2 records (HRRR, GFS)                  sources.py   what each button asks for and what it makes of the answer
cdf.py       classic netCDF headers (ERA5)              profile.py   a downloaded profile -> the project's atmosphere rows and wind levels
geotiff.py   one tile of a cloud-optimised GeoTIFF      cache.py     what was downloaded, kept in the user's data folder
grids.py     nearest grid point, Lambert and lat/lon

Nothing here opens a connection: sources.py is handed a rocketstudio.net Client by the button's route. A flight never reads the cache,
only the project's own inputs.
"""

from __future__ import annotations


class WeatherError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}
