"""Sidecar side of T23's additions to the Flight page (UI_SPEC 5.12 UX-F1, F3, F6, F7; FLT-02, FLT-05, FLT-07, FLT-08, FLT-11, FLT-13,
FLT-14, FLT-19..22). Numbers come from rocketstudio.flight and rocketstudio.weather; the page computes nothing.

Nothing here reaches the network: the Download buttons post to /v1/online/download (api/t10.py, the app's only grant).

Job kinds
  flight.simulations  {ids}: fly rows of the simulation table one after the other; each row's result is stored as soon as it is there
  flight.avionics     {config?, title?}: fly the solved flight again with sensors, write the CSV to the export folder

Routes (SI; errors {code, message, why, fix, field})
  GET  /v1/flight/extras               all the page needs beyond /v1/flight/state: event bar, downloads, launch sites, magnetic declination, the table
                                       with each row's status, imported logs, defaults of the new input cards
  POST /v1/flight/track3d              {}: the 3-D trajectory, its events and the dropped parts' tracks, metres from the pad
  POST /v1/flight/kml                  {title?}: {filename, text}
  POST /v1/flight/declination          {latitude_deg, longitude_deg, elevation_m?, date_utc?}
  POST /v1/flight/sites/save|remove|use  {site} | {id} | {id}: the launch-site library; "use" writes the environment, one undo step
  POST /v1/flight/weather/apply        {id}: a downloaded profile (atmosphere and wind) or terrain height into the environment, one undo step
  POST /v1/flight/weather/remove       {id}
  POST /v1/flight/simulations/rows     {rows}: replace the table's rows, one undo step
  POST /v1/flight/simulations/run      {ids?}: 202 {job_id}; without ids every row that is not up to date
  POST /v1/flight/simulations/csv      {}: {filename, text}
  POST /v1/flight/compare              {items: [{kind: flight|row|log, id?, offset_s?}], reference?, variables?}
  POST /v1/flight/compare/align        {reference: item, log: id}: the seconds to add to the log's clock
  POST /v1/flight/logs/upload          {upload_id?, name, base64}: a file, or its next part, kept in memory for 10 minutes
  POST /v1/flight/logs/preview         {upload_id, name, mapping?}: what is in it: the maker or the columns with a proposed mapping
  POST /v1/flight/logs/import          {upload_id, names: [1 or 2], mappings?, title?, offset_s?}: into the project, one undo step
  POST /v1/flight/logs/offset          {id, offset_s}: seconds added to the log's clock, one undo step
  POST /v1/flight/logs/remove          {id}
  POST /v1/flight/airbrakes/check      {expression}: the live check of a control law's formula
"""

from __future__ import annotations

import base64
import binascii
import copy
import math
import re
import threading
import time
import uuid
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .t14 import _clean, _parse, _session_err
from .ui_routes import RouteError

LOG_POINTS = 4000
UPLOAD_MAX_BYTES, UPLOAD_TTL_S, UPLOADS_MAX = 50_000_000, 600.0, 4
TRACK_POINTS = 1500


def _err(exc: Exception, status: int = 422) -> RouteError:
    d = exc.as_dict()
    return RouteError(d["code"], d["message"], d.get("why", ""), d.get("fix", ""), d.get("field", ""), status=int(getattr(exc, "status", 0) or status))


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------------------------- what the page shows

def _values(sc: Any, keep: tuple[str, ...] | None = None) -> tuple[dict | None, str]:
    """(the solved flight's values, or only `keep` of them, copied; status)."""
    def pick(v, rs, st, why, err):
        if rs != "solved" or not v:
            return None, st
        return copy.deepcopy({k: v[k] for k in (keep or v) if k in v}), st
    return sc.session.peek("flight", pick)


def _need_flight(sc: Any, keep: tuple[str, ...] | None = None) -> tuple[dict, str]:
    v, st = _values(sc, keep)
    if v is None:
        raise RouteError("NOT_SOLVED", "the flight has no result yet", "", "run the flight", "flight", status=409)
    return v, st


def _site(sc: Any) -> dict:
    from ..flight import environment
    try:
        return environment.resolve(sc.session.inputs_of("environment") or {})["site"]
    except ValidationError:
        return environment.resolve({})["site"]


def _declination(lat: Any, lon: Any, elevation_m: float = 0.0, when: str | None = None) -> dict | None:
    from ..flight import wmm
    if lat is None or lon is None:
        return None
    try:
        return wmm.declination(float(lat), float(lon), float(elevation_m or 0.0), when)
    except wmm.WmmError as exc:
        return {"error": str(exc)}


def _downloads(sc: Any, site: dict) -> dict:
    """The five buttons with what each would do at this site; a button that cannot work says why instead of failing when pressed."""
    from ..net import BUTTONS
    from ..weather import WeatherError, sources
    from ..weather.cache import Cache
    from . import t10
    on = bool(t10.state(sc).online.get().get("enabled"))
    out = []
    for k, s in sources.SOURCES.items():
        why = None
        params = {**{a: site.get(a) for a in ("latitude_deg", "longitude_deg", "elevation_m")}, "valid_utc": site.get("date_utc")}
        if not on:
            why = "Online data is off (Settings, Online data)."
        elif None in (params["latitude_deg"], params["longitude_deg"]):
            why = "Enter the site's latitude and longitude first."
        else:
            try:
                sources.prepare(s["button"], params)
            except WeatherError as exc:
                why = f"{exc.message[0].upper()}{exc.message[1:]}. {exc.fix[0].upper() + exc.fix[1:] + '.' if exc.fix else ''}".strip()
        out.append({"id": k, "button": s["button"], "label": BUTTONS[s["button"]]["label"], "title": s["title"], "about": s["about"], "size": s["size"],
                    "licence": s["licence"], "hosts": list(BUTTONS[s["button"]]["hosts"]), "ready": why is None, "why_not": why})
    return {"online": on, "sources": out, "entries": Cache(sc.user_dir).entries()}


def _log_view(x: dict) -> dict:
    return {k: v for k, v in x.items() if k not in ("traces", "points")} | {"trace_names": sorted(x.get("traces") or {})}


def extras(sc: Any) -> dict:
    """GET /v1/flight/extras."""
    from ..flight import airbrakes, avionics, module as fmod, simtable, sites, timeline, wmm
    from .t15 import _full
    v, st = _values(sc, ("events", "staging", "summary", "engine", "air_brakes"))
    site = _site(sc)
    try:
        lib, lib_err = sites.Library(sc.user_dir).all(), None
    except sites.SiteError as exc:
        lib, lib_err = [], exc.as_dict()
    doc = sc.session.document_copy()
    return _clean({
        "status": st, "timeline": timeline.build(v) if v else None, "staging": (v or {}).get("staging"), "air_brakes": (v or {}).get("air_brakes"),
        "engine": (v or {}).get("engine"), "downloads": _downloads(sc, site), "sites": lib, "sites_error": lib_err, "site": site,
        "declination": _declination(site.get("latitude_deg"), site.get("longitude_deg"), site.get("elevation_m"), site.get("date_utc")),
        "magnetic_model": {"valid": list(wmm.VALID), "name": "WMM2025"},
        "simulations": {"rows": simtable.table(doc), "columns": [a for a, _ in simtable.COLUMNS]},
        "logs": [_log_view(x) for x in (doc.settings.simulations or {}).get("logs") or []],
        "defaults": {"air_brakes": _full(airbrakes.AirBrakes()), "avionics": _full(avionics.Avionics()), "earth": _full(fmod.Earth())}})


def _thin(n: int, keep: int) -> list[int]:
    return list(range(n)) if n <= keep else sorted({round(i * (n - 1) / (keep - 1)) for i in range(keep)})


def track3d(sc: Any, body: dict) -> dict:
    from ..flight import timeline
    from .t15 import ring_step
    v, st = _need_flight(sc, ("series", "events", "staging", "summary"))
    s, V = v["series"], v["series"]["vars"]
    rows = [r for r in zip(s["t"], V["x_east"], V["y_north"], V["altitude"]) if None not in r]
    t = [r[0] for r in rows]

    def at(x: float) -> list[float]:
        import bisect
        i = min(max(bisect.bisect_right(t, x) - 1, 0), max(len(t) - 2, 0))
        if len(t) < 2:
            return list(rows[0][1:])
        f = min(max((x - t[i]) / ((t[i + 1] - t[i]) or 1.0), 0.0), 1.0)
        return [a + f * (b - a) for a, b in zip(rows[i][1:], rows[i + 1][1:])]
    parts = []
    for p in (v.get("staging") or {}).get("parts") or []:
        tr = p["track"]
        parts.append({"name": p["name"], "points": [[tr["t_s"][i], tr["x_m"][i], tr["y_m"][i], tr["z_agl_m"][i]] for i in _thin(len(tr["t_s"]), 300)]})
    pts = [rows[i] for i in _thin(len(rows), TRACK_POINTS)]
    ext = max([math.hypot(p[1], p[2]) for p in pts] + [math.hypot(q[1], q[2]) for x in parts for q in x["points"]] + [1.0])
    return _clean({"status": st, "points": [list(p) for p in pts], "parts": parts, "extent_m": ext, "ring_step_m": ring_step(ext), "top_m": max(p[3] for p in pts),
                   "events": [{**e, "at": at(e["t_s"])} for e in timeline.build(v)["events"]]})


class KmlReq(_M):
    title: str = Field("", max_length=120)


def _filename(name: str, ext: str) -> str:
    return (re.sub(r"[^\w\- ]", "_", name).strip()[:60] or "flight") + ext


def kml(sc: Any, body: dict) -> dict:
    from ..flight import kml as K
    r = _parse(KmlReq, body)
    v, st = _need_flight(sc)
    if st != "solved":
        raise RouteError("STALE", "the flight is out of date", "its inputs have changed since it was run", "run the flight again", "flight", status=409)
    title = r.title or f"{sc.session.status().get('name') or 'Flight'}"
    try:
        return {"filename": _filename(title, ".kml"), "text": K.write(v, title)}
    except K.KmlError as exc:
        raise _err(exc) from None


# --------------------------------------------------------------------------------------------- launch sites, declination, downloads

class DeclReq(_M):
    latitude_deg: float = Field(ge=-90, le=90)
    longitude_deg: float = Field(ge=-180, le=180)
    elevation_m: float = Field(0.0, ge=-500, le=9000)
    date_utc: str | None = Field(None, max_length=32, pattern=r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?$")


def declination(sc: Any, body: dict) -> dict:
    r = _parse(DeclReq, body)
    try:
        return _clean(_declination(r.latitude_deg, r.longitude_deg, r.elevation_m, r.date_utc))
    except ValueError as exc:
        raise RouteError("BAD_REQUEST", f"date_utc: {exc}", field="date_utc", status=422) from None


def _set_environment(sc: Any, raw: dict) -> None:
    from ..flight.environment import EnvironmentInputs
    from .session import SessionError
    m = _parse(EnvironmentInputs, raw)
    try:
        sc.session.set_inputs("environment", inputs=m.model_dump(mode="python"))
    except SessionError as exc:
        raise _session_err(exc) from None


def site_save(sc: Any, body: dict) -> dict:
    from ..flight import sites
    try:
        return {"site": sites.Library(sc.user_dir).save(body.get("site"))}
    except sites.SiteError as exc:
        raise _err(exc) from None


def site_remove(sc: Any, body: dict) -> dict:
    from ..flight import sites
    try:
        sites.Library(sc.user_dir).remove(str(body.get("id")))
    except sites.SiteError as exc:
        raise _err(exc) from None
    return {"removed": True}


def site_use(sc: Any, body: dict) -> dict:
    from ..flight import sites
    try:
        s = sites.Library(sc.user_dir).get(str(body.get("id")))
    except sites.SiteError as exc:
        raise _err(exc) from None
    _set_environment(sc, sites.onto(sc.session.inputs_of("environment"), s))
    return {"site": s}


def weather_apply(sc: Any, body: dict) -> dict:
    from ..flight import geodesy
    from ..weather import WeatherError, profile
    from ..weather.cache import Cache
    try:
        d = Cache(sc.user_dir).load(body.get("id"))
        env = copy.deepcopy(sc.session.inputs_of("environment") or {})
        site = dict(env.get("site") or {})
        warnings: list[str] = []
        if None not in (site.get("latitude_deg"), site.get("longitude_deg")):
            km = geodesy.inverse(site["latitude_deg"], site["longitude_deg"], d["lat"], d["lon"])[0] / 1000.0
            if km > (0.05 if d["source"] == "terrain" else 30.0):
                warnings.append(f"This was downloaded for a place {km:.1f} km from the launch site.")
        if d["source"] == "terrain":
            if (env.get("wind") or {}).get("levels") and (env.get("atmosphere") or {}).get("model") == "custom":
                warnings.append("The wind levels count from the old height of the site: apply the weather profile again.")
            site["elevation_m"] = round(float(d["elevation_m"]), 2)
            env["site"] = site
        else:
            x = profile.to_inputs(d, float(site.get("elevation_m") or 0.0))
            env["atmosphere"], env["wind"] = x["atmosphere"], x["wind"]
            warnings += x["warnings"]
    except WeatherError as exc:
        raise _err(exc) from None
    _set_environment(sc, env)
    return _clean({"applied": d["id"], "source": d["source"], "warnings": warnings})


def weather_remove(sc: Any, body: dict) -> dict:
    from ..weather import WeatherError
    from ..weather.cache import Cache
    if not isinstance(body.get("id"), str):
        raise RouteError("BAD_REQUEST", "give the download's id", field="id", status=422)
    try:
        return {"removed": Cache(sc.user_dir).remove(body["id"])}
    except WeatherError as exc:
        raise _err(exc) from None


# --------------------------------------------------------------------------------------------- the flight worker

def _worker(sc: Any, ctx: Any, op: str, args: dict, here: Callable[[], dict], progress: Callable[[float, str], None]) -> dict:
    """`op` in the flight engine; in this process when that engine cannot start (as project.solve does)."""
    from ..core.jobs import JobCancelled
    from .engines import EngineError
    try:
        state = str((sc.engines.status().get("flight") or {}).get("state")) if sc.engines is not None else "error"
    except Exception:  # noqa: BLE001
        state = ""
    if state == "error":
        return here()

    def on_progress(msg: dict) -> None:
        progress(float(msg.get("fraction", 0.0) or 0.0), str(msg.get("message", "")))
    try:
        return sc.engines.request("flight", op, args, timeout=1800.0, on_progress=on_progress)
    except EngineError:
        if ctx.cancelled:
            raise JobCancelled(ctx.job_id) from None
        raise


def simulations_job(sc: Any, ctx: Any, ids: list[str]) -> dict:
    from ..core.jobs import JobCancelled
    from ..core.appinfo import utc_now
    from ..flight import simtable
    from ..io import project_file
    from ..plugins import PluginError
    from ..plugins import process as plugin_process
    from .engines import EngineError
    from .worker import pipeline_solve
    ctx.on_cancel(lambda: getattr(sc.engines, "interrupt", lambda n: None)("flight"))
    done = []
    for i, rid in enumerate(ids):
        p = sc.session.document_copy()
        row = next((r for r in (p.settings.simulations or {}).get("rows") or [] if r["id"] == rid), None)
        if row is None:                                           # removed while the job ran
            continue
        h = simtable.row_hash(p, row)

        def step(f: float, msg: str) -> None:
            ctx.progress((i + min(max(f, 0.0), 1.0)) / len(ids), f"{row['name']} ({i + 1} of {len(ids)})" + (f": {msg}" if msg else ""))
        step(0.02, "")
        no = simtable.refused(p, row)
        if no is not None:
            sc.session.put_simulation_run(rid, simtable.record(row, h, None, no, utc_now()))
            done.append({"id": rid, "status": "aborted"})
            continue
        rp = simtable.project_of(p, row)
        args = {"document": project_file.dumps(rp), "module": "flight", "use_cache": True, "force": False, "store": "default"}
        try:
            ctx.check_cancelled()
            if plugin_process.needed(rp, "flight"):                # T25 (FLT-16): a plugin that is stopped ends its row, not the table
                try:
                    res = plugin_process.request(sc, ctx, args, lambda m: step(float(m.get("fraction", 0.0) or 0.0), str(m.get("message", ""))))
                except (EngineError, PluginError) as exc:
                    res = {"outcomes": [{"module": "flight", "status": "failed", "error": exc.as_dict()}]}
            else:
                res = _worker(sc, ctx, "pipeline_solve", args, lambda: pipeline_solve({**args, "store": None}, None, ctx), step)
            ctx.check_cancelled()
        except JobCancelled:
            sc.session.put_simulation_run(rid, simtable.record(row, h, None, None, utc_now()))
            raise
        bad = next((o for o in res.get("outcomes") or [] if o.get("status") == "failed"), None)
        q = None if bad else project_file.loads(res["document"]).results.get("flight")
        rec = (simtable.record(row, h, q.values, None, utc_now()) if q is not None else
               simtable.record(row, h, None, (bad or {}).get("error") or {"code": "NO_RESULT", "message": "the flight gave no result"}, utc_now()))
        sc.session.put_simulation_run(rid, rec)
        done.append({"id": rid, "status": rec["status"]})
    ctx.progress(1.0, "all rows stored")
    return {"rows": done}


def avionics_job(sc: Any, ctx: Any, config: dict | None, title: str) -> dict:
    from ..flight import avionics
    from . import ui_routes
    ctx.progress(0.05, "flying with the sensors on")
    ctx.on_cancel(lambda: getattr(sc.engines, "interrupt", lambda n: None)("flight"))
    doc = sc.session.document()
    res = _worker(sc, ctx, "avionics", {"document": doc, "config": config, "title": title}, lambda: avionics.export(doc, config, title), lambda f, m: None)
    ctx.check_cancelled()
    name = _filename(f"{title or sc.session.status().get('name') or 'flight'} sensors", ".csv")
    saved = ui_routes.export_save(sc.export_dir, {"filename": name, "text": res["text"]})
    ctx.progress(1.0, "saved")
    return {**{k: v for k, v in res.items() if k != "text"}, **saved}


class SimReq(_M):
    ids: list[str] | None = Field(None, max_length=200)


class AvionicsReq(_M):
    config: dict | None = None
    title: str = Field("", max_length=80)


def job_kinds(sc: Any) -> dict:
    def sims(params: dict) -> dict:
        from ..flight import simtable
        r = _parse(SimReq, params)
        rows = simtable.table(sc.session.document_copy())
        ids = [x["id"] for x in rows if (x["id"] in r.ids if r.ids is not None else x["status"] != "up_to_date")]
        if not ids:
            raise RouteError("NOTHING_TO_RUN", "no row to run" if not rows else "every row is up to date" if r.ids is None else "none of these rows is in the table",
                             "", "add a row" if not rows else "", "ids", status=409)
        return {"ids": ids}

    def sensors(params: dict) -> dict:
        from ..flight.avionics import Avionics
        r = _parse(AvionicsReq, params)
        if r.config is not None:
            _parse(Avionics, r.config)
        v, st = _need_flight(sc, ("engine",))
        if st != "solved":
            raise RouteError("STALE", "the flight is out of date", "its inputs have changed since it was run", "run the flight again", "flight", status=409)
        if v.get("engine") != "6dof":
            raise RouteError("NEEDS_6DOF", "sensor data needs a 6-DOF flight", "the 3-DOF point has no attitude, so nothing turns the sensors",
                             "choose the 6-DOF engine and run the flight", "flight.engine", status=409)
        return {"config": r.config, "title": r.title}
    return {"flight.simulations": (sims, lambda ctx, ids: simulations_job(sc, ctx, ids)),
            "flight.avionics": (sensors, lambda ctx, config, title: avionics_job(sc, ctx, config, title))}


# --------------------------------------------------------------------------------------------- simulation table

class RowsReq(_M):
    rows: list[dict] = Field(max_length=200)


def sim_rows(sc: Any, body: dict) -> dict:
    from ..flight import simtable
    r = _parse(RowsReq, body)
    base = {m: sc.session.inputs_of(m) or {} for m in simtable.MODULES}
    try:
        sc.session.set_simulations(rows=simtable.check_rows(r.rows, base))
    except simtable.SimError as exc:
        raise _err(exc) from None
    return _clean({"rows": simtable.table(sc.session.document_copy())})


def sim_run(sc: Any, body: dict) -> dict:
    return {"job_id": sc.submit_job("flight.simulations", {"ids": body.get("ids")}), "kind": "flight.simulations"}


def sim_csv(sc: Any, body: dict) -> dict:
    from ..flight import simtable
    rows = simtable.table(sc.session.document_copy())
    if not rows:
        raise RouteError("NO_ROWS", "the table is empty", "", "add a row first", "rows", status=409)
    return {"filename": _filename(f"{sc.session.status().get('name') or 'flight'} simulations", ".csv"), "text": simtable.to_csv(rows)}


# --------------------------------------------------------------------------------------------- comparison

class Item(_M):
    kind: Literal["flight", "row", "log"]
    id: str | None = Field(None, max_length=64)
    offset_s: float | None = Field(None, ge=-3600, le=3600)


class CompareReq(_M):
    items: list[Item] = Field(max_length=12)
    reference: int = Field(0, ge=0, le=11)
    variables: list[str] | None = Field(None, max_length=8)


class AlignReq(_M):
    reference: Item
    log: str = Field(max_length=64)


def _curve(sc: Any, it: Item, sim: dict) -> dict:
    from ..flight import compare as C
    if it.kind == "flight":
        v, _ = _need_flight(sc, ("series",))
        return C.curve_of_run("flight", "The flight on this page", v["series"])
    if it.kind == "row":
        row = next((r for r in sim.get("rows") or [] if r["id"] == it.id), None)
        run = (sim.get("runs") or {}).get(it.id)
        if row is None or not run or "trace" not in run:
            raise RouteError("NOT_RUN", f"{(row or {}).get('name') or 'this row'} has no result yet", "", "run it first", "items", status=409)
        return C.curve_of_run(f"row:{it.id}", row["name"], run["trace"])
    log = next((x for x in sim.get("logs") or [] if x["id"] == it.id), None)
    if log is None or not log.get("traces"):
        raise RouteError("UNKNOWN_LOG", "that log is not in the project, or it holds positions only", field="items", status=404)
    return C.curve_of_log(f"log:{it.id}", log["name"], log["traces"], float(it.offset_s if it.offset_s is not None else log.get("offset_s") or 0.0))


def compare(sc: Any, body: dict) -> dict:
    from ..flight import compare as C
    r = _parse(CompareReq, body)
    sim = sc.session.simulations()
    try:
        cs = [_curve(sc, it, sim) for it in r.items]
        if len({c["id"] for c in cs}) != len(cs):
            raise C.CompareError("TWICE", "the same flight is chosen twice", field="items")
        return _clean(C.overlay(cs, cs[r.reference]["id"] if r.reference < len(cs) else None, r.variables))
    except C.CompareError as exc:
        raise _err(exc) from None


def compare_align(sc: Any, body: dict) -> dict:
    """The found offset is stored with the log (one undo step), so that it lines up from then on."""
    from ..flight import compare as C
    r = _parse(AlignReq, body)
    sim = sc.session.simulations()
    try:
        out = C.align(_curve(sc, r.reference, sim), _curve(sc, Item(kind="log", id=r.log, offset_s=0.0), sim))
    except C.CompareError as exc:
        raise _err(exc) from None
    sc.session.set_simulations(logs=[{**x, "offset_s": out["offset_s"]} if x["id"] == r.log else x for x in sim.get("logs") or []])
    return _clean(out)


# --------------------------------------------------------------------------------------------- altimeter and tracker files

class _Uploads:
    def __init__(self):
        self.lock, self.by = threading.Lock(), {}

    def add(self, ident: str | None, name: str, raw: bytes) -> str:
        with self.lock:
            now = time.monotonic()
            self.by = {k: v for k, v in self.by.items() if now - v["at"] < UPLOAD_TTL_S}
            if ident is None:
                while len(self.by) >= UPLOADS_MAX:
                    self.by.pop(min(self.by, key=lambda k: self.by[k]["at"]))
                ident = uuid.uuid4().hex
                self.by[ident] = {"at": now, "files": {}}
            u = self.by.get(ident)
            if u is None:
                raise RouteError("UNKNOWN_UPLOAD", "this upload is no longer there", "files are kept for 10 minutes", "choose the file again", "upload_id", status=404)
            if name not in u["files"] and len(u["files"]) >= 2:
                raise RouteError("TOO_MANY_FILES", "at most two files make one log", "", "import them one after the other", "name", status=422)
            u["files"].setdefault(name, bytearray()).extend(raw)
            u["at"] = now
            if sum(len(f) for f in u["files"].values()) > UPLOAD_MAX_BYTES:
                self.by.pop(ident)
                raise RouteError("FILE_TOO_LARGE", f"more than {UPLOAD_MAX_BYTES // 1_000_000} MB", field="base64", status=413)
            return ident

    def get(self, ident: str, name: str) -> bytes:
        with self.lock:
            u = self.by.get(ident)
            if u is None or name not in u["files"]:
                raise RouteError("UNKNOWN_UPLOAD", "this upload is no longer there", "files are kept for 10 minutes", "choose the file again", "upload_id", status=404)
            return bytes(u["files"][name])


def _uploads(sc: Any) -> _Uploads:
    if getattr(sc, "t23_uploads", None) is None:
        sc.t23_uploads = _Uploads()
    return sc.t23_uploads


class UploadReq(_M):
    upload_id: str | None = Field(None, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    base64: str = Field(max_length=1_000_000)


class PreviewReq(_M):
    upload_id: str = Field(max_length=64)
    name: str = Field(max_length=200)
    mapping: dict | None = None


class ImportReq(_M):
    upload_id: str = Field(max_length=64)
    names: list[str] = Field(min_length=1, max_length=2)
    mappings: dict[str, dict] = Field(default_factory=dict)
    title: str = Field("", max_length=80)
    offset_s: float | None = Field(None, ge=-3600, le=3600)


def log_upload(sc: Any, body: dict) -> dict:
    r = _parse(UploadReq, body)
    try:
        raw = base64.b64decode(r.base64, validate=True)
    except (binascii.Error, ValueError):
        raise RouteError("BAD_BASE64", "base64 data does not decode", field="base64", status=422) from None
    return {"upload_id": _uploads(sc).add(r.upload_id, r.name, raw)}


def _is_track(name: str, raw: bytes) -> bool:
    return name.lower().endswith((".gpx", ".kml")) or raw[:400].lstrip(b"\xef\xbb\xbf \r\n\t").startswith((b"<?xml", b"<gpx", b"<kml"))


def _short(tr: dict) -> dict:
    """A trace for the preview's small plot."""
    k = _thin(len(tr["t"]), 300)
    return {"t": [tr["t"][i] for i in k], "v": [tr["v"][i] for i in k]}


def log_preview(sc: Any, body: dict) -> dict:
    from ..flight import logs
    r = _parse(PreviewReq, body)
    raw = _uploads(sc).get(r.upload_id, r.name)
    try:
        if _is_track(r.name, raw):
            t = logs.track(raw)
            return _clean({"kind": "track", "format": t["format"], "points": len(t["points"]), "landing": t["landing"]})
        pv = logs.preview(raw)
        try:
            log = logs.read(raw, r.name, r.mapping)
        except logs.LogError as exc:
            if exc.code not in ("NEEDS_MAPPING", "BAD_MAPPING", "NO_TRACES", "BAD_FILE"):
                raise
            return _clean({"kind": "log", "table": pv, "read": None, "problem": exc.as_dict()})
        d = log.as_dict()
        d["traces"] = {k: _short(v) for k, v in d["traces"].items()}
        return _clean({"kind": "log", "table": pv, "read": d, "problem": None})
    except logs.LogError as exc:
        raise _err(exc) from None


def _stored(tr: dict) -> dict:
    """At most LOG_POINTS samples of a trace: evenly spread, with the largest and the smallest kept."""
    n = len(tr["t"])
    k = set(_thin(n, LOG_POINTS - 2))
    if n > LOG_POINTS:
        k |= {max(range(n), key=tr["v"].__getitem__), min(range(n), key=tr["v"].__getitem__)}
    k = sorted(k)
    return {"t": [round(tr["t"][i], 6) for i in k], "v": [tr["v"][i] for i in k]}


def log_import(sc: Any, body: dict) -> dict:
    from ..flight import geodesy, logs, simtable
    r = _parse(ImportReq, body)
    old = sc.session.simulations().get("logs") or []
    if len(old) >= simtable.LOGS_MAX:
        raise RouteError("TOO_MANY_LOGS", f"a project holds up to {simtable.LOGS_MAX} logs", "", "remove one first", "names", status=409)
    up = _uploads(sc)
    raws = [up.get(r.upload_id, n) for n in r.names]
    name = r.title or re.sub(r"\.[^.]*$", "", r.names[0])[:80]
    entry: dict[str, Any] = {"id": uuid.uuid4().hex[:12], "name": name, "files": r.names}
    try:
        if _is_track(r.names[0], raws[0]):
            if len(raws) > 1:
                raise RouteError("NOT_A_PAIR", "a tracker's track is imported on its own", field="names", status=422)
            t, site = logs.track(raws[0]), _site(sc)
            entry.update(kind="track", format=t["format"], landing=t["landing"], points_read=len(t["points"]))
            if None not in (site.get("latitude_deg"), site.get("longitude_deg")):
                la, lo = float(site["latitude_deg"]), float(site["longitude_deg"])
                far = geodesy.inverse(la, lo, t["landing"]["lat"], t["landing"]["lon"])[0]
                if far > 500_000.0:
                    raise RouteError("FAR_AWAY", f"this track ends {far / 1000.0:.0f} km from the launch site", "", "check the site's position", "names", status=422)
                entry["landing_m"] = list(geodesy.east_north(la, lo, t["landing"]["lat"], t["landing"]["lon"]))
                pts = [t["points"][i] for i in _thin(len(t["points"]), LOG_POINTS)]
                entry["points"] = [[*geodesy.east_north(la, lo, p["lat"], p["lon"]), p["alt_m"]] for p in pts]
            else:
                entry["notes"] = ["The launch site has no latitude and longitude, so the landing point cannot be placed on the ground track."]
        else:
            ls = [logs.read(b, n, r.mappings.get(n)) for n, b in zip(r.names, raws)]
            how = None
            if len(ls) == 2:                                      # the file with the smaller step is the fast one
                step = [min(logs._step(t["t"]) or math.inf for t in x.traces.values()) for x in ls]
                lo, hi = (ls[0], ls[1]) if step[0] >= step[1] else (ls[1], ls[0])
                lg, how = logs.merge(lo, hi, r.offset_s)
            else:
                lg = ls[0]
            d = lg.as_dict()
            entry.update({k: d[k] for k in ("maker", "format", "events", "summary", "rows_in_file", "rows_read", "mapping", "notes", "sha256")}, kind="log", merged=how,
                         offset_s=0.0, traces={k: _stored(v) for k, v in d["traces"].items()})
            if any(len(v["t"]) > LOG_POINTS for v in d["traces"].values()):
                entry["notes"] = [*entry["notes"], f"The project keeps {LOG_POINTS} evenly spaced samples of each trace, with its highest and lowest."]
    except logs.LogError as exc:
        raise _err(exc) from None
    sc.session.set_simulations(logs=[*old, _clean(entry)])
    return _clean({"log": _log_view(entry)})


class OffsetReq(_M):
    id: str = Field(max_length=64)
    offset_s: float = Field(ge=-3600, le=3600)


def log_offset(sc: Any, body: dict) -> dict:
    r = _parse(OffsetReq, body)
    old = sc.session.simulations().get("logs") or []
    if not any(x["id"] == r.id and x["kind"] == "log" for x in old):
        raise RouteError("UNKNOWN_LOG", "that log is not in the project", field="id", status=404)
    sc.session.set_simulations(logs=[{**x, "offset_s": r.offset_s} if x["id"] == r.id else x for x in old])
    return {"id": r.id, "offset_s": r.offset_s}


def log_remove(sc: Any, body: dict) -> dict:
    old = sc.session.simulations().get("logs") or []
    if not any(x["id"] == body.get("id") for x in old):
        raise RouteError("UNKNOWN_LOG", "that log is not in the project", field="id", status=404)
    sc.session.set_simulations(logs=[x for x in old if x["id"] != body["id"]])
    return {"removed": True}


def brakes_check(sc: Any, body: dict) -> dict:
    from ..flight import airbrakes
    text = body.get("expression")
    if not isinstance(text, str) or not 0 < len(text) <= 400:
        return {"ok": False, "problem": "write a formula (up to 400 characters)", "names": list(airbrakes.NAMES)}
    bad = airbrakes.check_expression(text)
    return {"ok": bad is None, "problem": bad, "names": list(airbrakes.NAMES)}


GET = {"/v1/flight/extras": extras}
POST = {"/v1/flight/track3d": track3d, "/v1/flight/kml": kml, "/v1/flight/declination": declination, "/v1/flight/sites/save": site_save,
        "/v1/flight/sites/remove": site_remove, "/v1/flight/sites/use": site_use, "/v1/flight/weather/apply": weather_apply,
        "/v1/flight/weather/remove": weather_remove, "/v1/flight/simulations/rows": sim_rows, "/v1/flight/simulations/run": sim_run,
        "/v1/flight/simulations/csv": sim_csv, "/v1/flight/compare": compare, "/v1/flight/compare/align": compare_align,
        "/v1/flight/logs/upload": log_upload, "/v1/flight/logs/preview": log_preview, "/v1/flight/logs/import": log_import,
        "/v1/flight/logs/offset": log_offset, "/v1/flight/logs/remove": log_remove, "/v1/flight/airbrakes/check": brakes_check}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer one of the routes above; False when the path is not one of them (then T15's flight routes answer)."""
    if path in GET:
        if method != "GET":
            handler._err(405, "METHOD", f"use GET on {path}")
        else:
            handler._json(200, GET[path](handler.sc))
        return True
    if path in POST:
        if method != "POST":
            handler._err(405, "METHOD", f"use POST on {path}")
        else:
            handler._json(202 if path.endswith("/run") else 200, POST[path](handler.sc, handler._body()))
        return True
    return False
