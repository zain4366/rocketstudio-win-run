"""FLT-20 (T23): the launch-site library: places this user flies from, kept on this computer (user data folder, launch_sites.json), not in
the project. A site is {id, name, latitude_deg, longitude_deg, elevation_m, ceiling_agl_m, field_boundary_m, rail: {...}, note}; picking one
writes its position, height, ceiling (FLT-18) and field boundary (MC-05) into the project's launch environment as one undo step. The magnetic
declination there comes from the bundled World Magnetic Model (rocketstudio.flight.wmm.declination), so a compass can be used at the pad.
The app brings no sites of its own: a field's ceiling and edges are the owner's to state, and they change.
"""

from __future__ import annotations

import json
import math
import os
import uuid
from pathlib import Path
from typing import Any

FILE = "launch_sites.json"
SITES_MAX = 500


class SiteError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def _num(d: dict, k: str, lo: float, hi: float, need: bool = False) -> float | None:
    v = d.get(k)
    if v is None and not need:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise SiteError("BAD_SITE", f"{k} must be a number from {lo:g} to {hi:g}", field=k)
    return float(v)


def check(raw: Any) -> dict:
    """The site as it is stored, or SiteError with the field that is wrong."""
    from .environment import EnvironmentInputs
    if not isinstance(raw, dict):
        raise SiteError("BAD_SITE", "a site is an object", field="site")
    name = " ".join(str(raw.get("name") or "").split())
    if not 0 < len(name) <= 80:
        raise SiteError("NO_NAME", "the site needs a name (up to 80 characters)", field="name")
    ident = raw.get("id")
    out: dict[str, Any] = {"id": ident if isinstance(ident, str) and 0 < len(ident) <= 64 else str(uuid.uuid4()), "name": name,
                           "latitude_deg": _num(raw, "latitude_deg", -90, 90, True), "longitude_deg": _num(raw, "longitude_deg", -180, 180, True),
                           "elevation_m": _num(raw, "elevation_m", -500, 9000, True)}
    for k, lo, hi in (("ceiling_agl_m", 1, 200000),):
        v = _num(raw, k, lo, hi)
        if v is not None:
            out[k] = v
    if raw.get("note"):
        out["note"] = str(raw["note"])[:500]
    for k in ("field_boundary_m",):
        if raw.get(k):
            try:                                                      # the same rules as the environment's own field
                m = EnvironmentInputs.model_validate({"site": {k: raw[k]}})
            except ValueError as exc:
                raise SiteError("BAD_FIELD", "the field boundary is not a list of [east, north] corners in metres", str(exc).splitlines()[-1][:200], field=k) from None
            out[k] = m.model_dump(mode="json")["site"][k]
    return out


class Library:
    def __init__(self, folder: str | Path | None):
        self.path = Path(folder) / FILE if folder else None

    def all(self) -> list[dict]:
        if self.path is None or not self.path.is_file():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return [check(s) for s in raw["sites"]]
        except (OSError, ValueError, KeyError, TypeError, SiteError) as exc:
            raise SiteError("BAD_LIBRARY", "the launch-site library cannot be read", f"{type(exc).__name__}: {self.path}", "rename or repair the file; the project is not affected",
                            "sites") from None

    def _write(self, sites: list[dict]) -> None:
        if self.path is None:
            raise SiteError("NO_FOLDER", "there is no user data folder to keep the library in", field="sites")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "sites": sites}, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def save(self, raw: Any) -> dict:
        s, sites = check(raw), self.all()
        if any(x["name"].casefold() == s["name"].casefold() and x["id"] != s["id"] for x in sites):
            raise SiteError("NAME_TAKEN", f"there is already a site called {s['name']}", "", "choose another name, or change that site", "name")
        new = [s if x["id"] == s["id"] else x for x in sites]
        if not any(x["id"] == s["id"] for x in sites):
            new.append(s)
        if len(new) > SITES_MAX:
            raise SiteError("TOO_MANY", f"the library holds up to {SITES_MAX} sites", field="sites")
        self._write(sorted(new, key=lambda x: x["name"].casefold()))
        return s

    def remove(self, ident: str) -> None:
        sites = self.all()
        if not any(s["id"] == ident for s in sites):
            raise SiteError("UNKNOWN_SITE", "that site is not in the library", field="id")
        self._write([s for s in sites if s["id"] != ident])

    def get(self, ident: str) -> dict:
        s = next((s for s in self.all() if s["id"] == ident), None)
        if s is None:
            raise SiteError("UNKNOWN_SITE", "that site is not in the library", field="id")
        return s


def onto(environment: dict | None, site: dict) -> dict:
    """The environment inputs with this site in: position, height, ceiling and field boundary (a value the site does not have is cleared, or
    the last site's ceiling would stay)."""
    env = json.loads(json.dumps(environment or {}))
    s = dict(env.get("site") or {})
    for k in ("latitude_deg", "longitude_deg", "elevation_m", "ceiling_agl_m", "field_boundary_m"):
        if site.get(k) is not None:
            s[k] = site[k]
        else:
            s.pop(k, None)
    s["name"] = site["name"]
    env["site"] = s
    return env
