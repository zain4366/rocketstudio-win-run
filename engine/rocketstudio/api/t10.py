"""Sidecar side of the Motor Library page and Settings > Online data (T10; UI_SPEC 5.8; MOT-01..04,
SET-06, UX-ML1..ML3).

Everything the page shows is built by rocketstudio.motors; these routes read the library and the
project and hand the result over. The ONLY place that asks rocketstudio.net for a grant is
`online_download` below, the route of the "Download ThrustCurve database" button (ADR-003, ADR-010,
verify_T10 N1).

Job kinds
  motors.import    {upload_id}: import the uploaded .eng/.rse files (staged; all or nothing)
  motors.reindex   {}: rebuild the index from the stored files
  thrustcurve.download   only through POST /v1/online/download (needs the button's grant)
Each is cancellable (<= 200 ms) and stores nothing when cancelled (library.commit).

Routes (all SI; errors {code, message, why, fix, field})
  POST /v1/motors/query        {filters}: records (summaries with sparklines) and facets (UX-ML1, ML2)
  POST /v1/motors/record       {key}: one motor with its curve, data table, licence and source (UX-ML3)
  POST /v1/motors/compare      {keys}: up to 6 curves on one time base (MOT-03)
  POST /v1/motors/favourite    {key, on}
  POST /v1/motors/upload       {upload_id?, files: [{name, base64}]}: stage files for an import (chunks
                               of < 1 MB; the upload lives in memory until imported or 10 min old)
  POST /v1/motors/import       {upload_id} -> job motors.import
  POST /v1/motors/reindex      {} -> job motors.reindex
  POST /v1/motors/remove       {key} or {keys: [...]}: imported motors (one index write for a list)
  GET  /v1/motors/configs      motor configurations: inputs, solved values, state, warnings
  POST /v1/motors/configs      {inputs}: validated, then written to the project (one undo step)
  POST /v1/motors/use          {key, configuration?, stage?, mount?}: "Use in flight" (embeds the motor)
  GET  /v1/online/status       master switch, cache summary, local request log summary (SET-06)
  PUT  /v1/online/settings     {enabled}
  POST /v1/online/download     {button: "thrustcurve.download", refresh?}: the Download button -> job
  POST /v1/online/clear-cache  {source: "thrustcurve"}: remove downloaded files (no network)
"""

from __future__ import annotations

import base64
import binascii
import copy
import threading
import time
import uuid
from typing import Any, Callable

from .ui_routes import RouteError

UPLOAD_MAX_BYTES = 60_000_000
UPLOAD_MAX_FILES = 5000
UPLOAD_TTL_S = 600.0
DEFAULT_CONFIG = "default"


def _route_error(exc: Exception, status: int | None = None) -> RouteError:
    d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "T10_ERROR", "message": str(exc)}
    st = status or int(getattr(exc, "status", 0) or 422)
    return RouteError(str(d.get("code") or "T10_ERROR"), str(d.get("message") or exc), str(d.get("why") or ""),
                      str(d.get("fix") or ""), str(d.get("field") or ""), status=st)


class _State:
    def __init__(self, sc: Any):
        from ..motors.library import Library
        from ..net import OnlineSettings
        self.library = Library(sc.user_dir)
        self.online = OnlineSettings(sc.user_dir)
        self.uploads: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.last_download: dict[str, Any] | None = None


def state(sc: Any) -> _State:
    st = getattr(sc, "_t10", None)
    if st is None:
        with sc._lock:
            st = getattr(sc, "_t10", None)
            if st is None:
                st = _State(sc)
                sc._t10 = st
    return st


def _project_motor(sc: Any) -> list[dict]:
    """The project's own engines that are solved (T32a: solid, hybrid and liquid)."""
    from ..motors import project
    return project.records(sc.session.module)


def own_values(sc: Any) -> dict[str, Any]:
    """What mounts.solved_configurations needs of the project's own engines that the motor configurations fly."""
    from ..motors import own
    used = own.used(sc.session.inputs_of("motor_library"))
    out = {m: v for m in used if (v := sc.session.result_values(m))}
    return dict(out, _inputs={"hybrid": sc.session.inputs_of("hybrid")}) if "hybrid" in out else out


def _call(fn: Callable, *a, **kw):
    try:
        return fn(*a, **kw)
    except RouteError:
        raise
    except Exception as exc:  # noqa: BLE001 - typed library / net errors become route errors
        if hasattr(exc, "as_dict"):
            raise _route_error(exc) from None
        raise


# ------------------------------------------------------------------------------ job kinds

def job_kinds(sc: Any) -> dict[str, tuple[Callable, Callable]]:
    def v_import(params: dict) -> dict:
        uid = params.get("upload_id")
        with state(sc).lock:
            if not isinstance(uid, str) or uid not in state(sc).uploads:
                raise RouteError("NO_UPLOAD", "no uploaded files with that id", fix="upload the files first", field="upload_id", status=404)
        return {"upload_id": uid}

    def j_import(ctx, upload_id: str) -> dict:
        st = state(sc)
        with st.lock:
            up = st.uploads.get(upload_id)
        if up is None:
            raise RouteError("NO_UPLOAD", "the upload is gone", status=404)
        out = st.library.import_files(up["files"], ctx)
        with st.lock:
            st.uploads.pop(upload_id, None)
        return out

    def v_reindex(params: dict) -> dict:
        if params:
            raise RouteError("BAD_PARAMS", "motors.reindex takes no parameters", field="params")
        return {}

    def j_reindex(ctx) -> dict:
        return state(sc).library.reindex(ctx)

    return {"motors.import": (v_import, j_import), "motors.reindex": (v_reindex, j_reindex)}


# ------------------------------------------------------------------------------ library routes

def motors_query(sc: Any, body: dict) -> dict:
    f = body.get("filters") or {}
    if not isinstance(f, dict):
        raise RouteError("BAD_FILTERS", "filters must be an object", field="filters")
    return _call(state(sc).library.query, f, _project_motor(sc))


def motors_record(sc: Any, body: dict) -> dict:
    rec = _call(state(sc).library.get, str(body.get("key") or ""), _project_motor(sc))
    st = rec["stats"]
    rec["table"] = {"columns": ["time_s", "thrust_N"], "rows": rec["points"]}
    from ..motors.library import ORIGIN_LABEL
    rec["inspector"] = {
        "origin": rec["origin"], "origin_label": ORIGIN_LABEL.get(rec["origin"], rec["origin"]), "licence": rec["licence"]["class"], "licence_name": rec["licence"]["name"],
        "licence_use": rec["licence"]["use"], "may_share": rec["licence"]["may_share"],
        "data_source": (rec.get("source") or {}).get("data_source") or (rec.get("source") or {}).get("kind"),
        "source_text": (rec.get("source") or {}).get("text"), "info_url": (rec.get("source") or {}).get("info_url"),
        "downloaded_utc": (rec.get("source") or {}).get("downloaded_utc"), "badge": rec.get("badge"),
        "labels": rec.get("labels") or [], "state": rec.get("state"), "thermo_source": rec.get("thermo_source"),
        "class": st.get("class"), "designation": st.get("designation")}
    return rec


def motors_compare(sc: Any, body: dict) -> dict:
    keys = body.get("keys")
    return _call(state(sc).library.compare, keys if isinstance(keys, list) else [], _project_motor(sc))


def motors_favourite(sc: Any, body: dict) -> dict:
    key = str(body.get("key") or "")
    if not key:
        raise RouteError("NO_KEY", "give the motor's key", field="key")
    return {"favourites": state(sc).library.set_favourite(key, bool(body.get("on", True)))}


def motors_upload(sc: Any, body: dict) -> dict:
    st = state(sc)
    files = body.get("files")
    if not isinstance(files, list) or not files:
        raise RouteError("NO_FILES", "give files: [{name, base64}]", field="files")
    now = time.monotonic()
    with st.lock:
        for k in [k for k, u in st.uploads.items() if now - u["t"] > UPLOAD_TTL_S]:
            st.uploads.pop(k, None)
        uid = body.get("upload_id")
        if uid is None:
            uid = uuid.uuid4().hex
            st.uploads[uid] = {"files": [], "bytes": 0, "t": now}
        up = st.uploads.get(uid) if isinstance(uid, str) else None
        if up is None:
            raise RouteError("NO_UPLOAD", "no upload with that id", field="upload_id", status=404)
        for f in files:
            if not isinstance(f, dict):
                raise RouteError("BAD_FILE", "each file is {name, base64}", field="files")
            try:
                data = base64.b64decode(str(f.get("base64") or ""), validate=True)
            except (binascii.Error, ValueError):
                raise RouteError("BAD_FILE", f"{str(f.get('name'))[:60]}: not valid Base64", field="files") from None
            up["bytes"] += len(data)
            if up["bytes"] > UPLOAD_MAX_BYTES or len(up["files"]) >= UPLOAD_MAX_FILES:
                st.uploads.pop(uid, None)
                raise RouteError("UPLOAD_TOO_LARGE", f"at most {UPLOAD_MAX_FILES} files and {UPLOAD_MAX_BYTES // 1_000_000} MB per import",
                                 status=413, field="files")
            up["files"].append({"name": str(f.get("name") or "motor")[:120], "data": data})
        up["t"] = now
        return {"upload_id": uid, "files": len(up["files"]), "bytes": up["bytes"]}


def motors_import(sc: Any, body: dict) -> dict:
    jid = sc.submit_job("motors.import", {"upload_id": body.get("upload_id")})
    return {"job_id": jid, "kind": "motors.import"}


def motors_reindex(sc: Any, body: dict) -> dict:
    jid = sc.submit_job("motors.reindex", {})
    return {"job_id": jid, "kind": "motors.reindex"}


def motors_remove(sc: Any, body: dict) -> dict:
    keys = body.get("keys")
    if isinstance(keys, list):
        return _call(state(sc).library.remove, [str(k) for k in keys])
    return _call(state(sc).library.remove, str(body.get("key") or ""))


# ------------------------------------------------------------------------------ configurations (MOT-04)

def _validate_configs(inputs: Any) -> dict:
    from pydantic import ValidationError
    from ..motors.module import MotorLibraryInputs
    if not isinstance(inputs, dict):
        raise RouteError("BAD_INPUTS", "inputs must be an object", field="inputs")
    try:
        return MotorLibraryInputs.model_validate(inputs).model_dump(mode="json")
    except ValidationError as exc:
        e = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in e.get("loc", ()))
        raise RouteError("BAD_INPUTS", f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")), field=loc or "inputs",
                         fix="correct the value named above", status=422) from None


def configs_get(sc: Any) -> dict:
    m = sc.session.module("motor_library")
    res = m.get("result") or {}
    return {"inputs": m.get("inputs"), "status": m.get("status") if m.get("inputs") is not None else "absent", "why": m.get("why") or [],
            "values": res.get("values") if res.get("status") == "solved" else None, "warnings": res.get("warnings") or [],
            "error": res.get("error"), "dependents": _dependents(sc)}


def _dependents(sc: Any) -> list[dict]:
    st = sc.session.status()
    out = []
    for mid, mm in (st.get("modules") or {}).items():
        if mid == "motor_library":
            continue
        try:
            inputs = sc.session.module(mid)["inputs"] or {}
        except Exception:  # noqa: BLE001
            continue
        if isinstance(inputs, dict) and isinstance(inputs.get("motor"), dict) and inputs["motor"].get("source") == "motor_library":
            out.append({"module": mid, "status": mm.get("status")})
    return out


def configs_set(sc: Any, body: dict) -> dict:
    clean = _validate_configs(body.get("inputs"))
    sc.session.set_inputs("motor_library", None, clean)
    return configs_get(sc)


def _embed(rec: dict) -> dict:
    return {"designation": rec["designation"][:64], "manufacturer": rec.get("manufacturer", "")[:64],
            "diameter_m": rec["diameter_m"], "length_m": rec["length_m"], "total_mass_kg": rec.get("total_mass_kg"),
            "propellant_mass_kg": rec.get("propellant_mass_kg"), "delays": rec.get("delays", "")[:64], "points": rec["points"],
            # a motor of the shipped ThrustCurve.org snapshot is ThrustCurve data in the project, as a downloaded one
            "origin": "thrustcurve" if rec["origin"] == "thrustcurve_bundled" else rec["origin"], "licence": rec["licence"]["class"],
            "source": str((rec.get("source") or {}).get("text") or "")[:300], "badge": rec.get("badge")}


def motors_use(sc: Any, body: dict) -> dict:
    """"Use in flight" (UX-ML3): put the motor into a configuration (one undo step)."""
    from ..motors import own
    key = str(body.get("key") or "")
    rec = _call(state(sc).library.get, key, _project_motor(sc))
    m = sc.session.module("motor_library")
    inputs = copy.deepcopy(m.get("inputs")) if isinstance(m.get("inputs"), dict) else {}
    inputs.setdefault("motors", {})
    inputs.setdefault("configurations", [])
    if not inputs["configurations"]:
        inputs["configurations"].append({"id": DEFAULT_CONFIG, "name": "Default", "stages": [{"name": "Stage 1", "mounts": []}]})
        inputs["active"] = DEFAULT_CONFIG
    cid = body.get("configuration") or inputs.get("active") or inputs["configurations"][0]["id"]
    conf = next((c for c in inputs["configurations"] if c["id"] == cid), None)
    if conf is None:
        raise RouteError("NO_CONFIGURATION", f"no configuration {str(cid)[:40]!r}", field="configuration", status=404)
    si = int(body.get("stage") or 0)
    if not 0 <= si < len(conf["stages"]):
        raise RouteError("NO_STAGE", f"configuration {cid} has {len(conf['stages'])} stages", field="stage", status=404)
    mk = own.key_of(rec, key)
    if mk not in own.MODULE_OF:
        inputs["motors"][mk] = _embed(rec)
    info = rec.get("delay_info") or {}
    delay = info["seconds"][len(info["seconds"]) // 2] if info.get("seconds") else ("plugged" if info.get("plugged") else None)
    mounts = conf["stages"][si]["mounts"]
    mi = body.get("mount")
    mount = {"motor": mk, "count": 1, "ejection_delay": delay, "ignition_delay_s": 0.0, "name": ""}
    if isinstance(mi, int) and 0 <= mi < len(mounts):
        mounts[mi] = dict(mounts[mi], motor=mk, ejection_delay=delay)
    elif mounts:
        mounts[0] = dict(mounts[0], motor=mk, ejection_delay=delay)
    else:
        mounts.append(mount)
    used = {mt["motor"] for c in inputs["configurations"] for s in c["stages"] for mt in s["mounts"]}
    inputs["motors"] = {k: v for k, v in inputs["motors"].items() if k in used}
    clean = _validate_configs(inputs)
    sc.session.set_inputs("motor_library", None, clean)
    out = configs_get(sc)
    out["used"] = {"key": mk, "configuration": cid, "stage": si}
    return out


# ------------------------------------------------------------------------------ online data (SET-06)

def _weather_sources(sc: Any) -> dict:
    """What was downloaded from each weather and terrain source (T25, SET-06)."""
    from ..net import BUTTONS
    from ..weather.cache import Cache
    have = Cache(sc.user_dir).summary()
    return {b["source"]: have.get(b["source"]) or {"files": 0, "bytes": 0, "last_download_utc": None} for b in BUTTONS.values() if b["source"] != "thrustcurve"}


def online_status(sc: Any) -> dict:
    from ..motors import thrustcurve
    from ..net import BUTTONS, read_log
    st = state(sc)
    return {**st.online.get(), "buttons": {k: {"label": v["label"], "hosts": list(v["hosts"]), "adr": v["adr"]} for k, v in BUTTONS.items()},
            "sources": {"thrustcurve": thrustcurve.status(st.library), **_weather_sources(sc)}, "net_log": read_log(st.online),
            "last_download": st.last_download,
            "note": "Online data is OFF by default. When it is on, nothing is sent until you press a Download button."}


def online_settings(sc: Any, body: dict) -> dict:
    _call(state(sc).online.set_enabled, body.get("enabled"))
    return online_status(sc)


def online_download(sc: Any, body: dict) -> dict:
    """The Download buttons: "Download ThrustCurve database" (MOT-02, SET-06) and the weather and terrain buttons (FLT-02, T23). The
    only grant in the app."""
    from ..motors import thrustcurve
    from ..net import BUTTONS, Client, NetError, default_user_agent, grant_for_button, require_online
    from ..weather import WeatherError, sources
    from ..weather.cache import Cache
    st = state(sc)
    button = body.get("button")
    plan = None
    if button in sources.BY_BUTTON:
        try:                                    # the switch, then the request itself: a site outside a model's domain gets no grant
            require_online(st.online)
            plan = sources.prepare(button, body.get("params") if isinstance(body.get("params"), dict) else {})
        except WeatherError as exc:
            raise RouteError(exc.code, exc.message, exc.why, exc.fix, exc.field, status=exc.status) from None
        except NetError as exc:
            raise _route_error(exc) from None
    try:
        grant = grant_for_button(button, st.online)
    except NetError as exc:
        raise _route_error(exc) from None
    if plan is not None:
        def weather_job(ctx) -> dict:
            client = Client(grant, min_gap_s=float(BUTTONS[button]["gap_s"]), user_agent=default_user_agent("weather"))
            return Cache(sc.user_dir).store(sources.fetch(plan, client, ctx))
        jid = sc.jobs.submit("weather.download", weather_job)
        return {"job_id": jid, "kind": "weather.download", "origin": grant.origin}
    refresh = bool(body.get("refresh", True))

    def job(ctx) -> dict:
        client = Client(grant)
        st.last_download = {"origin": grant.origin, "state": "running", "job_id": ctx.job_id, "started_utc": grant.issued_utc}
        try:
            out = thrustcurve.run_download(st.library, client, ctx, refresh=refresh)
            st.last_download = {**st.last_download, "state": "done", "files": out.get("files"), "requests": out.get("requests")}
            return out
        except BaseException as exc:
            st.last_download = {**st.last_download, "state": "cancelled" if type(exc).__name__ == "JobCancelled" else "failed",
                                "error": getattr(exc, "message", str(exc))[:200]}
            raise
    jid = sc.jobs.submit("thrustcurve.download", job)
    return {"job_id": jid, "kind": "thrustcurve.download", "origin": grant.origin}


def online_clear(sc: Any, body: dict) -> dict:
    from ..motors import thrustcurve
    if body.get("source") == "weather":                       # T23: downloaded profiles and terrain tiles
        from ..weather.cache import Cache
        return {"removed": Cache(sc.user_dir).remove() if sc.user_dir else 0, "status": online_status(sc)}
    if body.get("source") != "thrustcurve":
        raise RouteError("UNKNOWN_SOURCE", "source must be 'thrustcurve' or 'weather'", field="source")
    out = thrustcurve.clear_cache(state(sc).library)
    return {**out, "status": online_status(sc)}


GET = {"/v1/motors/configs": configs_get, "/v1/online/status": online_status}
POST = {"/v1/motors/query": motors_query, "/v1/motors/record": motors_record, "/v1/motors/compare": motors_compare,
        "/v1/motors/favourite": motors_favourite, "/v1/motors/upload": motors_upload, "/v1/motors/import": motors_import,
        "/v1/motors/reindex": motors_reindex, "/v1/motors/remove": motors_remove, "/v1/motors/configs": configs_set,
        "/v1/motors/use": motors_use, "/v1/online/download": online_download, "/v1/online/clear-cache": online_clear}
PUT = {"/v1/online/settings": online_settings}
ACCEPTED = {"/v1/motors/import", "/v1/motors/reindex", "/v1/online/download"}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a /v1/motors/ or /v1/online/ route; False when the path is not one."""
    if not path.startswith(("/v1/motors/", "/v1/online/")):
        return False
    sc = handler.sc
    tables = {"GET": GET, "POST": POST, "PUT": PUT}
    table = tables.get(method) or {}
    if path in table:
        out = table[path](sc) if method == "GET" else table[path](sc, handler._body())
        handler._json(202 if path in ACCEPTED else 200, out)
        return True
    allowed = [m for m, t in tables.items() if path in t]
    if allowed:
        handler._err(405, "METHOD", f"use {' or '.join(allowed)} on {path}")
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
