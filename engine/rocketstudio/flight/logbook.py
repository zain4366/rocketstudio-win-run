"""FLT-23 (T23a; ADR-027 decision 5): the flight logbook of a rocket, kept in its project (settings.logbook; stored only when used).

  {"flights": [flight, ...], "calibrations": [calibration, ...]}

A flight of record: {id, date, site, motor, weather, notes, outcome, apogee_m (typed in, when there is no log), photos: [{id, name, type, base64}],
log_id, prediction, added_utc}. Its prediction is a copy taken when it was entered: the key numbers, a thinned trace, the motor configuration, the
launch environment and the hash of the design. Changing the rocket afterwards does not change what was predicted for a flight that has been flown.
Its log is one of the project's imported logs (settings.simulations.logs), linked by id; a log that has been removed since is named as missing.

A calibration: {id, flight, name, date, found_utc, factor, engine, measured_m, predicted_m, motor_spread_m}: what flight.calibrate found for a
flight. It changes nothing by itself: applied, it becomes the flight input `drag_calibration`.
"""

from __future__ import annotations

import base64
import binascii
import copy
import datetime as dt
import math
import re
from typing import Any

from .. import plugins
from . import compare as C

FLIGHTS_MAX, PHOTOS_MAX = 200, 6
PHOTO_BYTES, PHOTOS_BYTES = 400_000, 12_000_000
CALIBRATIONS_MAX = 100
OUTCOMES = ("", "good", "late", "early", "no_parachute", "motor", "lost", "other")
OUTCOME_TITLES = {"": "Not noted", "good": "As planned", "late": "Parachute late", "early": "Parachute early", "no_parachute": "No parachute", "motor": "Motor failed",
                  "lost": "Lost", "other": "Something else"}
TEXTS = {"date": 10, "site": 80, "motor": 80, "weather": 200, "notes": 4000}
KEYS = ("apogee_agl_m", "apogee_t_s", "max_speed_m_s", "max_mach", "max_acceleration_m_s2", "rail_exit_speed_m_s", "min_stability_margin_cal", "landing_distance_m",
        "impact_speed_m_s", "flight_time_s", "liftoff_mass_kg", "burnout_t_s")
_MAGIC = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))


class LogbookError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def empty() -> dict:
    return {"flights": [], "calibrations": []}


def of(settings: Any) -> dict:
    """The project's logbook (a copy)."""
    b = copy.deepcopy(getattr(settings, "logbook", None) or {})
    return {"flights": b.get("flights") or [], "calibrations": b.get("calibrations") or []}


def stored(book: dict) -> dict | None:
    """What is written: only the parts that hold something, None for an empty book."""
    return {k: v for k, v in book.items() if v} or None


# ----------------------------------------------------------------------------- a flight's own words

def fields(given: dict) -> dict:
    """The typed fields of a flight, checked; only those given."""
    out: dict[str, Any] = {}
    for k, n in TEXTS.items():
        if k in given:
            v = given[k]
            if v is None:
                v = ""
            if not isinstance(v, str) or len(v) > n:
                raise LogbookError("BAD_TEXT", f"{k} takes up to {n} characters", field=k)
            out[k] = v.strip()
    if out.get("date"):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", out["date"]):
            raise LogbookError("BAD_DATE", "the date is written 2026-12-24", field="date")
        try:
            dt.date.fromisoformat(out["date"])
        except ValueError:
            raise LogbookError("BAD_DATE", f"there is no {out['date']}", field="date") from None
    if "outcome" in given:
        if given["outcome"] not in OUTCOMES:
            raise LogbookError("BAD_OUTCOME", "how the flight went is one of the listed answers", field="outcome")
        out["outcome"] = given["outcome"]
    if "apogee_m" in given:
        v = given["apogee_m"]
        if v is not None and not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 < v <= 2e5):
            raise LogbookError("BAD_APOGEE", "the measured apogee is a height above the ground", field="apogee_m")
        out["apogee_m"] = None if v is None else float(v)
    if "log_id" in given:
        v = given["log_id"]
        if v is not None and not (isinstance(v, str) and 0 < len(v) <= 64):
            raise LogbookError("BAD_LOG", "choose one of the imported logs", field="log_id")
        out["log_id"] = v
    return out


# ----------------------------------------------------------------------------- the copy of the prediction

def prediction(values: dict, env: dict, design_hash: str | None, solved_utc: str | None = None) -> dict:
    """What a solved flight predicted, small enough to keep: key numbers, a trace of at most simtable.POINTS samples, and what it was flown with."""
    from .simtable import _thin
    sm = values.get("summary") or {}
    conf = values.get("configuration") or {}
    return {"summary": {k: sm.get(k) for k in KEYS}, "trace": _thin(values), "engine": values.get("engine"),
            "configuration": {"id": conf.get("id"), "name": conf.get("name")}, "designations": list(conf.get("designations") or []),
            "marks": plugins.marks_of(values),                  # T25 (FLT-16): numbers a plugin changed say so
            "drag_calibration": copy.deepcopy((values.get("flown_inputs") or {}).get("drag_calibration")),
            "environment": {k: copy.deepcopy(env[k]) for k in ("site", "rail", "atmosphere", "wind") if k in env}, "design_hash": design_hash, "solved_utc": solved_utc}


def weather_text(env: dict) -> str:
    """The launch environment in a few words, as the suggested weather note."""
    lv = (env.get("wind") or {}).get("levels") or []
    w = f"Wind {lv[0]['speed_m_s']:.1f} m/s from {lv[0]['from_deg']:.0f} deg at the ground" if lv else "Calm"
    src = (env.get("atmosphere") or {}).get("source")
    return (w + (f"; {src}" if src else ""))[:TEXTS["weather"]]


# ----------------------------------------------------------------------------- photos

def photo(name: Any, data_base64: Any) -> dict:
    """{name, type, base64} of a JPEG or PNG; the page has made it smaller before it gets here."""
    if not isinstance(data_base64, str) or len(data_base64) > PHOTO_BYTES * 2:
        raise LogbookError("PHOTO_TOO_LARGE", f"a photo is kept with at most {PHOTO_BYTES // 1000} kB", field="photo", status=413)
    try:
        raw = base64.b64decode(data_base64, validate=True)
    except (binascii.Error, ValueError):
        raise LogbookError("BAD_PHOTO", "the photo's data does not decode", field="photo") from None
    kind = next((t for m, t in _MAGIC if raw.startswith(m)), None)
    if kind is None:
        raise LogbookError("BAD_PHOTO", "a photo is a JPEG or PNG picture", fix="choose a .jpg or .png file", field="photo")
    if len(raw) > PHOTO_BYTES:
        raise LogbookError("PHOTO_TOO_LARGE", f"a photo is kept with at most {PHOTO_BYTES // 1000} kB", field="photo", status=413)
    clean = re.sub(r"[^\w .()-]+", "_", str(name or "photo")).strip()[:60] or "photo"
    return {"name": clean, "type": kind, "base64": base64.b64encode(raw).decode("ascii")}


def photo_bytes(book: dict) -> int:
    return sum(len(p["base64"]) * 3 // 4 for f in book["flights"] for p in f.get("photos") or [])


# ----------------------------------------------------------------------------- the book

def find(book: dict, ident: Any, what: str = "flights") -> dict:
    x = next((f for f in book[what] if f["id"] == ident), None)
    if x is None:
        raise LogbookError("UNKNOWN_FLIGHT" if what == "flights" else "UNKNOWN_CORRECTION", f"that {'flight' if what == 'flights' else 'correction'} is not in the logbook", field="id", status=404)
    return x


def add(book: dict, ident: str, given: dict, pred: dict | None, now_utc: str) -> dict:
    """The book with a new flight (newest first by date, then by when it was entered)."""
    if len(book["flights"]) >= FLIGHTS_MAX:
        raise LogbookError("FULL", f"the logbook holds up to {FLIGHTS_MAX} flights", fix="remove one first", status=409)
    f = {"id": ident, "date": now_utc[:10], "site": "", "motor": "", "weather": "", "notes": "", "outcome": "", "apogee_m": None, "log_id": None, "photos": [],
         "prediction": pred, "added_utc": now_utc, **fields(given)}
    return {**book, "flights": _sorted([*book["flights"], f])}


def edit(book: dict, ident: str, given: dict) -> dict:
    find(book, ident)
    new = fields(given)
    return {**book, "flights": _sorted([{**f, **new} if f["id"] == ident else f for f in book["flights"]])}


def remove(book: dict, ident: str) -> dict:
    """Without the flight and what was found from it."""
    find(book, ident)
    return {**book, "flights": [f for f in book["flights"] if f["id"] != ident], "calibrations": [c for c in book["calibrations"] if c["flight"] != ident]}


def add_photo(book: dict, ident: str, photo_id: str, p: dict) -> dict:
    f = find(book, ident)
    if len(f.get("photos") or []) >= PHOTOS_MAX:
        raise LogbookError("TOO_MANY_PHOTOS", f"a flight keeps up to {PHOTOS_MAX} photos", fix="remove one first", field="photo", status=409)
    new = {**book, "flights": [{**x, "photos": [*(x.get("photos") or []), {"id": photo_id, **p}]} if x["id"] == ident else x for x in book["flights"]]}
    if photo_bytes(new) > PHOTOS_BYTES:
        raise LogbookError("PHOTOS_FULL", f"the photos of a project take up to {PHOTOS_BYTES // 1_000_000} MB together", "they are stored in the project file",
                           "remove some first", "photo", 409)
    return new


def remove_photo(book: dict, ident: str, photo_id: str) -> dict:
    f = find(book, ident)
    if not any(p["id"] == photo_id for p in f.get("photos") or []):
        raise LogbookError("UNKNOWN_PHOTO", "that photo is not there any more", field="photo", status=404)
    return {**book, "flights": [{**x, "photos": [p for p in x["photos"] if p["id"] != photo_id]} if x["id"] == ident else x for x in book["flights"]]}


def _sorted(flights: list[dict]) -> list[dict]:
    return sorted(flights, key=lambda f: (f.get("date") or "", f.get("added_utc") or ""), reverse=True)


# ----------------------------------------------------------------------------- predicted and measured

def _log(f: dict, logs: list[dict]) -> dict | None:
    return next((x for x in logs if x["id"] == f.get("log_id")), None) if f.get("log_id") else None


def _comparable(f: dict, logs: list[dict]) -> bool:
    try:
        return len(curves(f, logs)) == 2
    except C.CompareError:                                                       # a log without a height, a speed or an acceleration
        return False


def curves(f: dict, logs: list[dict]) -> list[dict]:
    """[the kept prediction, the log] as rocketstudio.flight.compare takes them; what is missing is left out."""
    out = []
    p = f.get("prediction")
    if p and (p.get("trace") or {}).get("t"):
        out.append(C.curve_of_run("prediction", "Predicted", p["trace"]))
    x = _log(f, logs)
    if x and x.get("traces"):
        out.append(C.curve_of_log(f"log:{x['id']}", x["name"], x["traces"], float(x.get("offset_s") or 0.0)))
    return out


def measured(f: dict, logs: list[dict]) -> dict:
    """{apogee_m, source: "log" | "typed" | None, log_name, log_missing}. The log's height wins over a typed one."""
    x = _log(f, logs)
    out = {"apogee_m": None, "source": None, "log_name": x["name"] if x else None, "log_missing": bool(f.get("log_id")) and x is None}
    if x and x.get("traces"):
        try:
            a = C._key(C.curve_of_log("log", x["name"], x["traces"]))["apogee_agl_m"]
        except C.CompareError:
            a = None
        if a is not None:
            return {**out, "apogee_m": a, "source": "log"}
    if f.get("apogee_m") is not None:
        return {**out, "apogee_m": float(f["apogee_m"]), "source": "typed"}
    return out


def view(book: dict, logs: list[dict], applied: dict | None = None, design_hash: str | None = None) -> dict:
    """What the pages show: no photo data and no traces."""
    rows = []
    for f in book["flights"]:
        m, p = measured(f, logs), f.get("prediction")
        pa = ((p or {}).get("summary") or {}).get("apogee_agl_m")
        rows.append({**{k: f.get(k) for k in ("id", "date", "site", "motor", "weather", "notes", "outcome", "log_id", "added_utc")}, "typed_apogee_m": f.get("apogee_m"),
                     "photos": [{"id": q["id"], "name": q["name"], "type": q["type"], "bytes": len(q["base64"]) * 3 // 4} for q in f.get("photos") or []],
                     "prediction": {k: p.get(k) for k in ("summary", "engine", "configuration", "designations", "drag_calibration", "marks", "solved_utc")} if p else None,
                     "measured": m, "difference_m": m["apogee_m"] - pa if m["apogee_m"] is not None and pa is not None else None,
                     "difference_rel": m["apogee_m"] / pa - 1.0 if m["apogee_m"] is not None and pa else None,
                     "rocket_changed": bool(p and design_hash and p.get("design_hash") and p["design_hash"] != design_hash),
                     "comparable": _comparable(f, logs), "corrections": sum(1 for c in book["calibrations"] if c["flight"] == f["id"])})
    act = (applied or {}).get("flight"), (applied or {}).get("factor")
    return {"flights": rows, "calibrations": [{**c, "applied": applied is not None and (c["id"], c["factor"]) == act} for c in book["calibrations"]],
            "photo_bytes": photo_bytes(book), "outcomes": OUTCOME_TITLES, "limits": {"photos": PHOTOS_MAX, "photo_bytes": PHOTO_BYTES, "photos_bytes": PHOTOS_BYTES}}


def overlay(f: dict, logs: list[dict]) -> dict:
    """FLT-13's own comparison of the two curves (compare.overlay), against the prediction."""
    cs = curves(f, logs)
    if len(cs) < 2:
        gone = measured(f, logs)["log_missing"]
        raise LogbookError("NOTHING_TO_COMPARE", "this flight has no prediction" if not f.get("prediction") else "the log of this flight is no longer in the project" if gone
                           else "no log is linked to this flight", "", "link an imported log to it", "log_id", 409)
    return C.overlay(cs, "prediction")


# ----------------------------------------------------------------------------- drag corrections

def add_calibration(book: dict, ident: str, flight_id: str, found: dict, now_utc: str) -> dict:
    """The book with a dated correction. A flight has one per engine: finding it again replaces the older one."""
    f = find(book, flight_id)
    row = {"id": ident, "flight": flight_id, "name": " ".join(x for x in (f.get("motor"), f"at {f['site']}" if f.get("site") else "") if x)[:80], "date": f.get("date") or "", "found_utc": now_utc,
           **{k: found[k] for k in ("factor", "engine", "measured_m", "predicted_m", "reached_m", "motor_spread_m", "within_motor_spread")}}
    rest = [c for c in book["calibrations"] if not (c["flight"] == flight_id and c["engine"] == found["engine"])]
    return {**book, "calibrations": [row, *rest][:CALIBRATIONS_MAX]}


def applied_input(c: dict) -> dict:
    """The flight input `drag_calibration` that a correction becomes."""
    return {"factor": c["factor"], "flight": c["id"], "name": c["name"], "date": c["date"]}
