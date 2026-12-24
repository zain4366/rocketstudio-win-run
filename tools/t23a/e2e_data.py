"""What the T23a page run is given (run_T23a.py e2edata): in the app's data folder ($ROCKETSTUDIO_USER_DATA, a new one for the run) the made-up motor
library and three made-up weather downloads, and in build/T23a_e2e an altimeter log and a photo to import. Nothing is fetched."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = "l1-generic-h"
FACTOR = 1.12                      # the drag of the flown rocket against the predicted one
FIELD = [[-900.0, -900.0], [900.0, -900.0], [900.0, 900.0], [-900.0, 900.0]]
CEILING_M = 1200.0


def picture(path: Path) -> list[int]:
    """A drawn field with a rocket on its pad, as large as a phone's photo."""
    from PIL import Image, ImageDraw
    w, h = 3200, 2400
    im = Image.new("RGB", (w, h), (150, 190, 226))
    d = ImageDraw.Draw(im)
    for i in range(0, 1500, 10):
        d.rectangle((0, i, w, i + 10), fill=(104 + i // 22, 158 + i // 30, 214 + i // 60))
    d.rectangle((0, 1500, w, h), fill=(122, 148, 84))
    d.polygon([(0, 1500), (900, 1330), (1900, 1470), (3200, 1290), (3200, 1500)], fill=(92, 120, 78))
    d.rectangle((1660, 420, 1676, 2060), fill=(70, 74, 82))                      # the rail
    d.polygon([(1560, 640), (1600, 480), (1640, 640)], fill=(196, 62, 44))       # the rocket
    d.rectangle((1560, 640, 1640, 1900), fill=(238, 238, 232))
    d.rectangle((1560, 1050, 1640, 1110), fill=(196, 62, 44))
    d.polygon([(1560, 1640), (1450, 1960), (1560, 1900)], fill=(196, 62, 44))
    d.polygon([(1640, 1640), (1750, 1960), (1640, 1900)], fill=(196, 62, 44))
    d.polygon([(1500, 2060), (1840, 2060), (1960, 2180), (1380, 2180)], fill=(96, 98, 104))
    im.save(path, quality=90)
    return [w, h]


def fill(user: Path) -> dict:
    """The made-up library and weather in an app's data folder."""
    import motors
    import weather
    from rocketstudio.weather.cache import Cache
    now, c, hours = weather.utc_now(), Cache(user), lambda h: dt.timedelta(hours=h)
    n = motors.install(user)
    air = {"calm": weather.profile(2.5, 1.0, 250.0), "windy": weather.profile(11.0, 2.0, 250.0, valid=now + hours(1)),
           "old": weather.profile(2.5, 1.0, 240.0, valid=now - hours(20), downloaded=now - hours(26))}
    return {"motors": n, "weather": {k: c.store(p)["id"] for k, p in air.items()}}


def write(folder: Path) -> dict:
    import altimeter
    from rocketstudio.flight import case as C, logs
    from rocketstudio.io import project_file
    user = os.environ.get("ROCKETSTUDIO_USER_DATA")
    if not user:
        raise SystemExit("set ROCKETSTUDIO_USER_DATA to a new folder: the page run's motors and weather go there, never into your own")
    folder.mkdir(parents=True, exist_ok=True)
    f = altimeter.flight(C.of_project(project_file.load(ROOT / "examples" / f"{EXAMPLE}.rocketstudio")), FACTOR)
    text = altimeter.eggtimer(f)
    (folder / "flight.csv").write_text(text, encoding="utf-8")
    rel = folder.relative_to(ROOT).as_posix()
    return {"example": EXAMPLE, **fill(Path(user)), "log": f"{rel}/flight.csv", "drag_factor": FACTOR, "measured_m": logs.read(text).summary()["max_height_m"],
            "photo": f"{rel}/pad.jpg", "photo_px": picture(folder / "pad.jpg"), "field_m": FIELD, "ceiling_m": CEILING_M, "stability_max_cal": 3.5}
