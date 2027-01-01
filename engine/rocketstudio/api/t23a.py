"""Sidecar side of T23a (UI_SPEC 5.8 UX-ML4, 5.12 UX-F9, 5.16 UX-LB1..3, UX-GN1; MOT-05, MOT-06, FLT-23, FLT-24): the motor finder, the recommended
ejection delay, the flight logbook with its drag corrections, and the go/no-go check. The numbers come from rocketstudio.motors.finder and
rocketstudio.flight.{delay, logbook, calibrate, fieldday}; the pages compute nothing.

Nothing here reaches the network: motors come from the library on this computer, weather from the cache. The Download buttons stay in api/t10.py.

Job kinds (all in the flight engine, in this process when it cannot start)
  flier.finder      {mount?, longest_m?, filters?, every_file?}: fly every fitting motor that passes the filters and has not been flown yet. What is
                    flown is kept in memory as it comes, so a cancelled run leaves its rows
  flier.calibrate   {id}: the drag correction from a logbook flight; stored in the logbook as one undo step
  flier.field_day   {}: the go/no-go check with the stored settings

Routes (SI; errors {code, message, why, fix, field})
  POST /v1/flier/finder            {mount?, longest_m?, filters?, every_file?, sort?, descending?, offset?, limit?}: mounts, filter choices, rows
  POST /v1/flier/finder/run        the same body: 202 {job_id}
  POST /v1/flier/finder/use        {key, mount}: the motor with its recommended delay into the active configuration, one undo step
  POST /v1/flier/finder/csv        the same body as /finder: {filename, text}
  GET  /v1/flier/delay             the recommended ejection delay of the solved flight
  POST /v1/flier/delay/use         {}: set it in the motor configuration, one undo step
  GET  /v1/flier/logbook           flights (without photo data and traces), drag corrections, the logs that can be linked, what a new flight would say
  POST /v1/flier/logbook/add       {prediction: bool, fields...}: one undo step (as every change below)
  POST /v1/flier/logbook/edit      {id, fields...}
  POST /v1/flier/logbook/remove    {id}
  POST /v1/flier/logbook/photo     {id, name, base64}
  POST /v1/flier/logbook/photo/remove  {id, photo}
  POST /v1/flier/logbook/photo/get     {id, photo}: {name, type, base64}
  POST /v1/flier/logbook/overlay   {id}: predicted against measured, as POST /v1/flight/compare gives it
  POST /v1/flier/logbook/align     {id}: line the log's clock up with the prediction
  POST /v1/flier/logbook/calibrate {id}: 202 {job_id}
  POST /v1/flier/logbook/apply     {id}: the correction becomes the flight input drag_calibration
  POST /v1/flier/logbook/clear     {}: fly with the predicted drag again
  GET  /v1/flier/field-day         settings, downloaded profiles, the last check with its ages brought up to now
  POST /v1/flier/field-day         {settings}: one undo step
  POST /v1/flier/field-day/check   {}: 202 {job_id}
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
import uuid
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from .t14 import _clean, _design, _limits, _parse, _session_err
from .ui_routes import RouteError

BATCH_S = 0.4                    # how long a request to the engine should take: a cancel is noticed between two of them
STATES_KEPT = 4
PREFIX = "/v1/flier/"


def _err(exc: Exception) -> RouteError:
    d = exc.as_dict()
    return RouteError(d["code"], d["message"], d.get("why", ""), d.get("fix", ""), d.get("field", ""), status=int(getattr(exc, "status", 0) or 422))


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _State:
    """What T23a keeps in memory: the flown motors per rocket and mount, the catalogue facts, the last go/no-go check."""

    def __init__(self):
        self.lock = threading.Lock()
        self.flown: dict[str, dict[str, dict]] = {}              # {case key: {motor key: numbers}}, the newest last
        self.facts: tuple[Any, dict] = (None, {})
        self.check: dict | None = None


def state(sc: Any) -> _State:
    st = getattr(sc, "_t23a", None)
    if st is None:
        with sc._lock:
            st = getattr(sc, "_t23a", None) or _State()
            sc._t23a = st
    return st


def _digest(x: Any) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _utc() -> str:
    from ..core.appinfo import utc_now
    return utc_now()


# --------------------------------------------------------------------------------------------- the flight engine

def _engine(sc: Any, op: str, args: dict, progress: Callable[[float, str], None] | None = None) -> dict:
    """`op` of api/worker.py's flight engine; in this process when that engine cannot start (as project.solve does)."""
    try:
        down = sc.engines is None or str((sc.engines.status().get("flight") or {}).get("state")) == "error"
    except Exception:  # noqa: BLE001
        down = False
    if down:
        return OPS[op](args, progress)
    return sc.engines.request("flight", op, args, timeout=1800.0,
                              on_progress=lambda m: progress and progress(float(m.get("fraction", 0.0) or 0.0), str(m.get("message", ""))))


_cases: dict[str, dict] = {}                                        # the worker's last cases, by key


def _case_of(args: dict, recovery: bool = False) -> dict:
    from ..flight import case as C
    from ..io import project_file
    k = str(args["case"]) + ("+recovery" if recovery else "")
    if k not in _cases:
        if not args.get("document"):
            raise C.CaseError("NO_CASE", "the engine was restarted", "", "send the project again", "case")
        c = C.of_project(project_file.loads(str(args["document"])), recovery)
        while len(_cases) >= 2:
            _cases.pop(next(iter(_cases)))
        _cases[k] = c
    return _cases[k]


def op_finder(args: dict, progress: Any = None) -> dict:
    """{case, document?, mount, motors, only} -> {numbers: {key: numbers}, seconds}: a few motors flown."""
    import time
    from ..motors import finder
    c, t0 = _case_of(args), time.perf_counter()
    out = {m["key"]: finder.fly(c, args["mount"], m, bool(args.get("only", True))) for m in args["motors"]}
    return {"numbers": _clean(out), "seconds": time.perf_counter() - t0}


def op_calibrate(args: dict, progress: Any = None) -> dict:
    """{case, document, environment, configuration, measured_m} -> flight.calibrate.find's answer, flown in the weather of the day."""
    from ..flight import calibrate
    c = dict(_case_of(args))
    if args.get("environment"):
        c["env"] = args["environment"]
    ids = {x["id"] for x in c["ml"].get("configurations") or []}
    if args.get("configuration") in ids:
        c["inputs"] = c["inputs"].model_copy(update={"configuration": args["configuration"]})
    return _clean(calibrate.find(c, float(args["measured_m"]), progress))


def op_field_day(args: dict, progress: Any = None) -> dict:
    """{case, document, conditions, settings, limits, now_utc, mc?, mc_parameters?} -> flight.fieldday.check's answer."""
    from ..flight import fieldday
    c = _case_of(args, True)
    return _clean(fieldday.check(c, args["conditions"], args["settings"], args["limits"], str(args["now_utc"]), args.get("mc"), args.get("mc_parameters"), c.get("recovery"), progress))


OPS = {"finder": op_finder, "calibrate": op_calibrate, "field_day": op_field_day}


def _no_plugins(sc: Any, what: str) -> None:
    """T25 (FLT-16): these flights are many, or the 3-DOF, which flies no plugin; without them they would be other flights than the project's own."""
    if (sc.session.inputs_of("flight") or {}).get("plugins"):
        raise RouteError("PLUGINS_NOT_HERE", f"{what} does not fly plugins", "its flights are flown without any plugin, so they would not be this project's flight",
                         "take the plugins out of the flight first (Flight page)", "flight.plugins", status=409)


# --------------------------------------------------------------------------------------------- motor finder (MOT-05, UX-ML4)

class Filters(_M):
    class_min: str | None = Field(None, max_length=4)
    class_max: str | None = Field(None, max_length=4)
    certified: bool = False
    cert_org: str | None = Field(None, max_length=120)
    availability: list[str] | None = Field(None, max_length=4)
    same_diameter: bool = False
    manufacturer: list[str] | None = Field(None, max_length=60)
    checks_pass: bool = False
    text: str = Field("", max_length=60)


class FinderReq(_M):
    mount: str | None = Field(None, max_length=64)
    longest_m: float | None = Field(None, gt=0.0, le=10.0)
    every_file: bool = False
    filters: Filters = Field(default_factory=Filters)
    sort: str = Field("apogee_agl_m", max_length=40)
    descending: bool | None = None
    offset: int = Field(0, ge=0)
    limit: int = Field(100, ge=1, le=5000)


def _library(sc: Any) -> tuple[Any, list[dict], dict]:
    from ..motors import finder
    from . import t10
    lib, st = t10.state(sc).library, state(sc)
    mark = []
    for folder in (lib.bundled_tc_dir, lib.tc_dir):
        try:
            s = (folder / "manifest.json").stat()
            mark.append((s.st_mtime_ns, s.st_size))
        except (OSError, TypeError):
            mark.append(None)
    with st.lock:
        if st.facts[0] != mark:
            st.facts = (mark, finder.facts(lib))
        known = st.facts[1]
    return lib, lib.records(t10._project_motor(sc)), known


def _solved_motors(sc: Any) -> dict | None:
    """The motor configurations as solved values, worked out here so that the page needs no solve; None when they cannot be."""
    from ..design import mounts
    from . import t10
    try:
        return mounts.solved_configurations(sc.session.inputs_of("motor_library") or {}, own=t10.own_values(sc))
    except Exception:  # noqa: BLE001 - e.g. the project's own motor is not solved yet: the finder's flight reports it
        return None


def _finder(sc: Any, r: FinderReq) -> dict:
    """Everything the list is made of."""
    from ..motors import finder
    from ..recovery.module import devices_of
    from ..flight import delay
    d = _design(sc)
    if d is None:
        raise RouteError("NO_ROCKET", "the project has no rocket yet", "the finder flies your rocket with each motor", "build or import a rocket first", "design", status=409)
    cfg = (sc.session.inputs_of("flight") or {}).get("configuration")
    ml = _solved_motors(sc)
    ms = finder.mounts(d, ml, cfg)
    if not ms:
        raise RouteError("NO_MOUNT", "the rocket has no motor mount", "", "in the Rocket Designer, choose the tube that holds the motor and switch Motor mount on", "design", status=409)
    m = next((x for x in ms if x["id"] == r.mount), None) or max(ms, key=lambda x: (x["stage"] == 0, x["bore_m"], x["count"]))
    lib, recs, known = _library(sc)
    c = finder.candidates(recs, m, known, r.longest_m, r.every_file)
    conf = finder.active(ml, cfg)
    f = r.filters.model_dump(mode="python")
    wanted = [x for x in c["cards"] if finder.matches(x, f)]
    return {"design": d, "ml": ml, "mounts": ms, "mount": m, "only": len(ms) == 1, "cards": c["cards"], "wanted": wanted, "left_out": c["left_out"], "library": len(recs),
            "filters": f, "case": _case_key(sc, m), "lag": delay.lag_of(devices_of(d, (conf or {}).get("id"), None))}


def _case_key(sc: Any, mount: dict) -> str:
    """What a flown row depends on: every input a flight reads, without the motor that is in this mount now (each row brings its own)."""
    from ..motors import own
    ml = copy.deepcopy(sc.session.inputs_of("motor_library") or {})
    want = (sc.session.inputs_of("flight") or {}).get("configuration") or ml.get("active")
    conf = next((c for c in ml.get("configurations") or [] if c.get("id") == want), (ml.get("configurations") or [None])[0])
    others = [[si, m.get("name"), m.get("motor"), m.get("count"), m.get("ignition_delay_s"), m.get("ejection_delay"), _digest((ml.get("motors") or {}).get(m.get("motor")))]
              for si, s in enumerate((conf or {}).get("stages") or []) for m in s.get("mounts") or [] if (m.get("name") or mount["id"]) != mount["id"]]
    env = {k: v for k, v in (sc.session.inputs_of("environment") or {}).items()}
    return _digest([sc.session.inputs_of("design"), sc.session.inputs_of("aero"), env, sc.session.inputs_of("flight"), mount["id"], mount["count"], others,
                    [_digest([sc.session.result_values(own.MODULE_OF[k]), sc.session.inputs_of("hybrid") if k == own.HYBRID else None])
                     for k in own.MODULE_OF if any(o[2] == k for o in others)] or None])


def _motor_key(card: dict) -> str:
    return f"{card['key']}|{card['total_impulse_Ns']!r}|{card['total_mass_kg']!r}|{card['length_m']!r}"


def _limits_here(sc: Any) -> dict:
    """The safety limits in force, with the launch site's ceiling before the general one (as FLT-18)."""
    lim = copy.deepcopy(_limits(sc)[1])
    site = ((sc.session.inputs_of("environment") or {}).get("site") or {}).get("ceiling_agl_m")
    if site is not None:
        lim["altitude_ceiling"]["max_m"] = float(site)
    return lim


def _rows(sc: Any, x: dict) -> tuple[list[dict], int]:
    """(the flown rows that pass every filter, how many wanted motors are not flown yet)."""
    from ..motors import finder
    with state(sc).lock:
        got = dict(state(sc).flown.get(x["case"]) or {})
    lim, rows, left = _limits_here(sc), [], 0
    for c in x["wanted"]:
        n = got.get(_motor_key(c))
        if n is None:
            left += 1
            continue
        q = finder.row(c, n, lim, x["lag"]["lag_s"])
        if finder.matches(q, x["filters"]) and not (x["filters"].get("checks_pass") and q.get("error")):
            rows.append(q)
    return rows, left


def finder_query(sc: Any, body: dict) -> dict:
    from ..motors import finder
    r = _parse(FinderReq, body)
    x = _finder(sc, r)
    rows, left = _rows(sc, x)
    try:
        rows = finder.order(rows, r.sort, r.descending)
    except finder.FinderError as exc:
        raise _err(exc) from None
    with state(sc).lock:
        flown = len(state(sc).flown.get(x["case"]) or {})
    return _clean({"mounts": x["mounts"], "mount": x["mount"]["id"], "longest_m": r.longest_m or x["mount"]["longest_m"], "library": x["library"], "fitting": len(x["cards"]),
                   "wanted": len(x["wanted"]), "to_fly": left, "flown": flown, "left_out": x["left_out"], "choices": finder.choices(x["cards"]), "lag": x["lag"],
                   "matches": len(rows), "failed": sum(1 for q in rows if q.get("error")), "offset": r.offset, "rows": rows[r.offset:r.offset + r.limit], "sort": r.sort,
                   "corrected": (sc.session.inputs_of("flight") or {}).get("drag_calibration"), "engine": "3-DOF estimate"})


def finder_csv(sc: Any, body: dict) -> dict:
    from ..motors import finder
    from .t23 import _filename
    r = _parse(FinderReq, body)
    rows, _ = _rows(sc, _finder(sc, r))
    if not rows:
        raise RouteError("NO_ROWS", "the list is empty", "", "find motors first", "rows", status=409)
    try:
        return {"filename": _filename(f"{sc.session.status().get('name') or 'rocket'} motors", ".csv"), "text": finder.to_csv(finder.order(rows, r.sort, r.descending))}
    except finder.FinderError as exc:
        raise _err(exc) from None


def finder_job(sc: Any, ctx: Any, **params: Any) -> dict:
    from ..core.jobs import JobCancelled
    from ..flight.case import CaseError
    from .engines import EngineError
    x = _finder(sc, _parse(FinderReq, params))
    st, doc = state(sc), sc.session.document(photos=False)
    with st.lock:
        got = st.flown.pop(x["case"], {})
        st.flown[x["case"]] = got                                               # newest last
        while len(st.flown) > STATES_KEPT:
            st.flown.pop(next(iter(st.flown)))
        todo = [c for c in x["wanted"] if _motor_key(c) not in got]
    n, size, i, sent, bad = len(todo), 2, 0, False, 0
    if n == 0:
        return {"flown": 0, "failed": 0, "wanted": len(x["wanted"])}
    # the motors most like what the filters ask for come first anyway; a mixed order shows a useful picture early
    todo = [todo[j] for s in range(7) for j in range(s, n, 7)]
    while i < n:
        ctx.check_cancelled()
        part = todo[i:i + size]
        ctx.progress(i / n, f"{part[0]['designation']} ({i + 1} of {n})")
        args = {"case": x["case"], "mount": x["mount"], "only": x["only"], "motors": part, "document": None if sent else doc}
        try:
            res = _engine(sc, "finder", args)
        except (EngineError, CaseError) as exc:
            if ctx.cancelled:
                raise JobCancelled(ctx.job_id) from None
            if exc.code != "NO_CASE" or not sent:
                raise
            sent = False                                                        # the engine was restarted in between: send the project again
            continue
        sent = True
        with st.lock:
            for c in part:
                q = res["numbers"][c["key"]]
                got[_motor_key(c)] = q
                bad += 1 if q.get("error") else 0
        i += len(part)
        per = max(float(res["seconds"]) / len(part), 1e-3)
        size = max(1, min(25, int(BATCH_S / per)))
    ctx.progress(1.0, "every motor flown")
    return {"flown": n, "failed": bad, "wanted": len(x["wanted"])}


class UseReq(_M):
    key: str = Field(min_length=1, max_length=120)
    mount: str = Field(min_length=1, max_length=64)


def finder_use(sc: Any, body: dict) -> dict:
    """The motor into the active configuration, in every tube of the mount, with its recommended delay; one undo step."""
    from ..motors import finder, own
    from . import t10
    r = _parse(UseReq, body)
    x = _finder(sc, FinderReq(mount=r.mount, longest_m=10.0, every_file=True))
    if x["mount"]["id"] != r.mount:
        raise RouteError("NO_MOUNT", "that motor mount is not in the rocket any more", "", "choose a mount", "mount", status=404)
    rec = t10._call(t10.state(sc).library.get, r.key, t10._project_motor(sc))
    card = next((c for c in x["cards"] if c["key"] == r.key), None)
    if card is None:
        raise RouteError("DOES_NOT_FIT", f"{rec['designation']} does not fit {x['mount']['name']}", "", "choose a motor from the list", "key", status=409)
    with state(sc).lock:
        n = (state(sc).flown.get(x["case"]) or {}).get(_motor_key(card))
    row = finder.row(card, n, _limits_here(sc), x["lag"]["lag_s"])
    delay = row.get("delay_s")
    if delay is None:
        secs = card["sold"]["seconds"]
        delay = "plugged" if card["sold"]["plugged"] and not secs else (secs[len(secs) // 2] if secs else None)
    mk = own.key_of(rec, r.key)
    inputs, conf = _configuration(sc, x["mount"]["stage"])
    if mk not in own.MODULE_OF:
        inputs.setdefault("motors", {})[mk] = t10._embed(rec)
    new = {"motor": mk, "count": x["mount"]["count"], "ejection_delay": delay, "ignition_delay_s": 0.0, "name": r.mount}
    at = finder._entry(conf, r.mount, x["only"])
    if at:
        old = conf["stages"][at[0]]["mounts"][at[1]]
        conf["stages"][at[0]]["mounts"][at[1]] = {**new, "ignition_delay_s": old.get("ignition_delay_s", 0.0)}
    else:
        conf["stages"][x["mount"]["stage"]]["mounts"].append(new)
    _store_motors(sc, inputs)
    return {"used": {"key": mk, "designation": rec["designation"], "mount": r.mount, "count": x["mount"]["count"], "ejection_delay": delay, "configuration": conf["id"]},
            "delay": row.get("delay")}


def _configuration(sc: Any, stage: int) -> tuple[dict, dict]:
    """(the motor_library inputs, the configuration the flight uses in them), made when there is none."""
    from . import t10
    inputs = sc.session.inputs_of("motor_library") or {}
    inputs.setdefault("motors", {})
    confs = inputs.setdefault("configurations", [])
    if not confs:
        confs.append({"id": t10.DEFAULT_CONFIG, "name": "Default", "stages": [{"name": "Stage 1", "mounts": []}]})
        inputs["active"] = t10.DEFAULT_CONFIG
    want = (sc.session.inputs_of("flight") or {}).get("configuration")
    want = want if any(c["id"] == want for c in confs) else inputs.get("active")
    conf = next((c for c in confs if c["id"] == want), confs[0])
    while len(conf["stages"]) <= stage:
        conf["stages"].append({"name": f"Stage {len(conf['stages']) + 1}", "mounts": []})
    return inputs, conf


def _store_motors(sc: Any, inputs: dict) -> None:
    from . import t10
    from .session import SessionError
    used = {m["motor"] for c in inputs["configurations"] for s in c["stages"] for m in s["mounts"]}
    inputs["motors"] = {k: v for k, v in (inputs.get("motors") or {}).items() if k in used}
    try:
        sc.session.set_inputs("motor_library", None, t10._validate_configs(inputs))
    except SessionError as exc:
        raise _session_err(exc) from None


# --------------------------------------------------------------------------------------------- recommended delay (MOT-06, UX-F9)

def _flight(sc: Any, keep: tuple[str, ...]) -> tuple[dict | None, str]:
    from .t23 import _values
    return _values(sc, keep)


def _delay_mount(sc: Any, stage: str | None) -> tuple[dict | None, dict | None, tuple[int, int] | None]:
    """(motor_library inputs, the mount row that carries the charge, its indices): the last stage to burn that has a motor."""
    ml = sc.session.inputs_of("motor_library") or {}
    want = (sc.session.inputs_of("flight") or {}).get("configuration")
    confs = ml.get("configurations") or []
    want = want if any(c["id"] == want for c in confs) else ml.get("active")
    conf = next((c for c in confs if c["id"] == want), confs[0] if confs else None)
    for si in reversed(range(len((conf or {}).get("stages") or []))):
        for mi, m in enumerate(conf["stages"][si].get("mounts") or []):
            return ml, m, (confs.index(conf), si, mi)
    return ml, None, None


def recommended_delay(sc: Any) -> dict:
    """GET /v1/flier/delay; the flight card reads it too."""
    from ..flight import delay
    from ..recovery.module import devices_of
    v, status = _flight(sc, ("summary", "staging", "configuration"))
    d = _design(sc)
    if v is None or d is None:
        return {"available": False, "status": status, "why": "run the flight first" if d is not None else "the project has no rocket yet"}
    ml, m, _ = _delay_mount(sc, None)
    motor = None
    if m is not None:
        motor = (ml.get("motors") or {}).get(m["motor"])
        if motor is None:                                                       # the project's own motor: no ejection charge
            motor = {"designation": m["motor"], "manufacturer": "", "delays": "P"}
    _, _, known = _library(sc)
    f = known.get(str((m or {}).get("motor") or "").split(":")[1]) if str((m or {}).get("motor") or "").startswith("tc:") else None
    sold = delay.sold(motor.get("delays"), motor.get("manufacturer"), (f or {}).get("adjustable")) if motor else None
    mc = sc.session.peek("mc", lambda x, rs, st, why, err: {"runs": copy.deepcopy(x["runs"])} if rs == "solved" and st == "solved" and x and x.get("runs") else None)
    r = delay.of_flight(v, devices_of(d, (v.get("configuration") or {}).get("id"), None), sold, mc)
    if r is None:
        return {"available": False, "status": status, "why": "the flight has no apogee" if (v.get("summary") or {}).get("apogee_t_s") is None else
                "the motor still burns when the rocket is at its highest: no ejection delay fits"}
    now = (m or {}).get("ejection_delay")
    return _clean({"available": True, "status": status, **r, "sold": sold, "designation": (motor or {}).get("designation"), "current": now,
                   "in_use": r["delay_s"] is not None and isinstance(now, (int, float)) and abs(float(now) - r["delay_s"]) < 1e-9})


def delay_use(sc: Any, body: dict) -> dict:
    r = recommended_delay(sc)
    if not r["available"] or r.get("delay_s") is None:
        raise RouteError("NO_DELAY", "there is no delay to set", r.get("why") or r.get("warning") or "", "run the flight with a motor that has an ejection charge", "delay", status=409)
    ml, m, at = _delay_mount(sc, None)
    ml["configurations"][at[0]]["stages"][at[1]]["mounts"][at[2]]["ejection_delay"] = float(r["delay_s"])
    _store_motors(sc, ml)
    return {"delay_s": r["delay_s"]}


# --------------------------------------------------------------------------------------------- logbook (FLT-23, UX-LB1..3)

def _logs(sc: Any) -> list[dict]:
    return sc.session.simulations().get("logs") or []


def _design_hash(sc: Any) -> str | None:
    d = sc.session.inputs_of("design")
    return _digest(d) if d else None


def _motor_names(sc: Any) -> str:
    """The motors of the flown configuration as a flier writes them: "TX38-200N, 2 x TX29-125R"."""
    from ..motors import finder
    conf = finder.active(_solved_motors(sc), (sc.session.inputs_of("flight") or {}).get("configuration"))
    return ", ".join((f"{m['count']} x " if int(m.get("count") or 1) > 1 else "") + str(m.get("designation")) for s in (conf or {}).get("stages") or [] for m in s.get("mounts") or [])[:80]


def logbook_get(sc: Any) -> dict:
    from ..flight import environment, logbook
    book, logs = sc.session.logbook(), _logs(sc)
    applied = (sc.session.inputs_of("flight") or {}).get("drag_calibration")
    out = logbook.view(book, logs, applied, _design_hash(sc))
    v, status = _flight(sc, ("summary", "configuration", "engine"))
    try:
        env = environment.resolve(sc.session.inputs_of("environment") or {})
    except Exception:  # noqa: BLE001
        env = environment.resolve({})
    return _clean({**out, "applied": applied, "logs": [{"id": x["id"], "name": x["name"], "summary": x.get("summary")} for x in logs if x.get("traces")],
                   "flight": {"status": status, "apogee_agl_m": ((v or {}).get("summary") or {}).get("apogee_agl_m"), "engine": (v or {}).get("engine")},
                   "suggest": {"date": _utc()[:10], "site": env["site"].get("name") or "", "motor": _motor_names(sc),
                               "weather": logbook.weather_text(env)}})


def _book(sc: Any, fn: Callable[[dict], dict], coalesce: str | None = None) -> dict:
    from ..flight import logbook
    try:
        sc.session.set_logbook(fn(sc.session.logbook()), coalesce)
    except logbook.LogbookError as exc:
        raise _err(exc) from None
    return logbook_get(sc)


def _given(sc: Any, body: dict, drop: tuple[str, ...]) -> dict:
    g = {k: v for k, v in body.items() if k not in drop}
    from ..flight import logbook
    bad = set(g) - set(logbook.TEXTS) - {"outcome", "apogee_m", "log_id"}
    if bad:
        raise RouteError("BAD_REQUEST", f"a flight has no {sorted(bad)[0][:40]!r}", field=sorted(bad)[0][:40], status=422)
    if g.get("log_id") is not None and not any(x["id"] == g["log_id"] and x.get("traces") for x in _logs(sc)):
        raise RouteError("UNKNOWN_LOG", "that log is not in the project, or it holds positions only", "", "import it on the Flight page, Compare", "log_id", status=404)
    return g


def logbook_add(sc: Any, body: dict) -> dict:
    from ..flight import logbook
    g = _given(sc, body, ("prediction",))
    pred = None
    if body.get("prediction", True):
        v, status = _flight(sc, ("summary", "series", "engine", "configuration", "flown_inputs", "environment", "plugins"))
        if v is None or status != "solved":
            raise RouteError("NO_FLIGHT", "there is no up-to-date flight to keep as the prediction", "the logbook keeps a copy of what was predicted for this flight",
                             "run the flight first, or add the flight without a prediction", "prediction", status=409)
        from ..flight import environment
        env = environment.resolve(sc.session.inputs_of("environment") or {})
        pred = _clean(logbook.prediction(v, env, _design_hash(sc), _utc()))
        s = logbook_get(sc)["suggest"]
        g = {**{k: s[k] for k in ("site", "motor", "weather") if k not in g}, **g}
    ident = uuid.uuid4().hex[:12]
    out = _book(sc, lambda b: logbook.add(b, ident, g, pred, _utc()))
    return {**out, "id": ident}


def logbook_edit(sc: Any, body: dict) -> dict:
    from ..flight import logbook
    g = _given(sc, body, ("id",))
    return _book(sc, lambda b: logbook.edit(b, body.get("id"), g), f"logbook:{body.get('id')}:{','.join(sorted(g))}")


def logbook_remove(sc: Any, body: dict) -> dict:
    from ..flight import logbook
    return _book(sc, lambda b: logbook.remove(b, body.get("id")))


def photo_add(sc: Any, body: dict) -> dict:
    from ..flight import logbook
    pid = uuid.uuid4().hex[:12]
    out = _book(sc, lambda b: logbook.add_photo(b, body.get("id"), pid, logbook.photo(body.get("name"), body.get("base64"))))
    return {**out, "photo": pid}


def photo_remove(sc: Any, body: dict) -> dict:
    from ..flight import logbook
    return _book(sc, lambda b: logbook.remove_photo(b, body.get("id"), body.get("photo")))


def photo_get(sc: Any, body: dict) -> dict:
    from ..flight import logbook
    try:
        f = logbook.find(sc.session.logbook(), body.get("id"))
    except logbook.LogbookError as exc:
        raise _err(exc) from None
    p = next((x for x in f.get("photos") or [] if x["id"] == body.get("photo")), None)
    if p is None:
        raise RouteError("UNKNOWN_PHOTO", "that photo is not there any more", field="photo", status=404)
    return p


def _record(sc: Any, ident: Any) -> dict:
    from ..flight import logbook
    try:
        return logbook.find(sc.session.logbook(), ident)
    except logbook.LogbookError as exc:
        raise _err(exc) from None


def overlay(sc: Any, body: dict) -> dict:
    from ..flight import compare, logbook
    f = _record(sc, body.get("id"))
    try:
        return _clean({**logbook.overlay(f, _logs(sc)), "measured": logbook.measured(f, _logs(sc))})
    except (logbook.LogbookError, compare.CompareError) as exc:
        raise _err(exc) from None


def align(sc: Any, body: dict) -> dict:
    """The log's clock starts at launch detect, not at ignition: the seconds that line it up with the kept prediction, stored with the log."""
    from ..flight import compare, logbook
    f, logs = _record(sc, body.get("id")), _logs(sc)
    bare = [{**x, "offset_s": 0.0} for x in logs]
    cs = logbook.curves(f, bare)
    if len(cs) < 2:
        overlay(sc, body)                                                       # says what is missing
    try:
        a = compare.align(cs[0], cs[1])
    except compare.CompareError as exc:
        raise _err(exc) from None
    sc.session.set_simulations(logs=[{**x, "offset_s": a["offset_s"]} if x["id"] == f["log_id"] else x for x in logs])
    return _clean({"id": f["log_id"], **a})


# ---- drag correction

class IdReq(_M):
    id: str = Field(min_length=1, max_length=64)


def _to_calibrate(sc: Any, params: dict) -> dict:
    from ..flight import logbook
    r = _parse(IdReq, params)
    f = _record(sc, r.id)
    m = logbook.measured(f, _logs(sc))
    if m["apogee_m"] is None:
        raise RouteError("NO_APOGEE", "this flight has no measured apogee", "the log it was linked to is no longer in the project" if m["log_missing"] else "",
                         "link an imported log, or enter the measured apogee", "apogee_m", status=409)
    if _design(sc) is None:
        raise RouteError("NO_ROCKET", "the project has no rocket", field="design", status=409)
    _no_plugins(sc, "the drag correction")
    return {"id": r.id}


def calibrate_job(sc: Any, ctx: Any, id: str) -> dict:  # noqa: A002 - the job's parameter
    from ..flight import logbook
    from ..core.jobs import JobCancelled
    from .engines import EngineError
    f = _record(sc, id)
    m, p = logbook.measured(f, _logs(sc)), f.get("prediction") or {}
    doc = sc.session.document(photos=False)
    ctx.on_cancel(lambda: getattr(sc.engines, "interrupt", lambda n: None)("flight"))
    try:
        r = _engine(sc, "calibrate", {"case": _digest(doc), "document": doc, "environment": p.get("environment"), "configuration": (p.get("configuration") or {}).get("id"),
                                      "measured_m": m["apogee_m"]}, ctx.progress)
    except EngineError:
        if ctx.cancelled:
            raise JobCancelled(ctx.job_id) from None
        raise
    ctx.check_cancelled()
    cid = uuid.uuid4().hex[:12]
    _book(sc, lambda b: logbook.add_calibration(b, cid, id, r, _utc()))
    return {**r, "id": cid}


def _flight_inputs(sc: Any, change: Callable[[dict], dict]) -> None:
    from ..flight.module import FlightInputs
    from .session import SessionError
    m = _parse(FlightInputs, change(sc.session.inputs_of("flight") or {}))
    try:
        sc.session.set_inputs("flight", inputs=m.model_dump(mode="python"))
    except SessionError as exc:
        raise _session_err(exc) from None


def calibration_apply(sc: Any, body: dict) -> dict:
    from ..flight import logbook
    r = _parse(IdReq, body)
    try:
        c = logbook.find(sc.session.logbook(), r.id, "calibrations")
    except logbook.LogbookError as exc:
        raise _err(exc) from None
    _flight_inputs(sc, lambda i: {**i, "drag_calibration": logbook.applied_input(c)})
    return logbook_get(sc)


def calibration_clear(sc: Any, body: dict) -> dict:
    if (sc.session.inputs_of("flight") or {}).get("drag_calibration") is None:
        raise RouteError("NOT_APPLIED", "no drag correction is applied", field="drag_calibration", status=409)
    _flight_inputs(sc, lambda i: {k: v for k, v in i.items() if k != "drag_calibration"})
    return logbook_get(sc)


# --------------------------------------------------------------------------------------------- go/no-go (FLT-24, UX-GN1)

def _field_settings(sc: Any) -> dict:
    from ..flight import fieldday
    try:
        return fieldday.settings(sc.session.field_day())
    except fieldday.FieldDayError:                                              # a hand-edited file: the untouched page
        return fieldday.settings(None)


def _profiles(sc: Any) -> list[dict]:
    from ..weather.cache import Cache
    return [x for x in Cache(sc.user_dir).entries() if x.get("source") not in (None, "terrain")]          # None: a file that cannot be read


def _field_key(sc: Any, s: dict) -> str:
    return _digest([{m: sc.session.inputs_of(m) for m in ("design", "aero", "environment", "motor_library", "recovery", "flight", "mc")}, {k: s[k] for k in ("weather_id", "observed")}, _limits(sc)[1]])


def field_day_get(sc: Any) -> dict:
    from ..flight import fieldday
    s = _field_settings(sc)
    with state(sc).lock:
        last = copy.deepcopy(state(sc).check)
    current = bool(last) and last["key"] == _field_key(sc, s)
    if last and current:                                                        # the clock runs on: judge again, fly nothing
        last["result"].update(fieldday.assess({**last["result"]["facts"], "launch_utc": s["launch_utc"], "now_utc": _utc()}, s["limits"]))
    if last:
        from . import t16
        m = last["result"]["map"]
        m["ground"] = t16._ground({"landing": {"ellipses": m["ellipses"]}, "nominal": {"track": m["track"]}}, m["field"])
    prof = _profiles(sc)
    env = sc.session.inputs_of("environment") or {}
    return _clean({"settings": s, "defaults": fieldday.DEFAULTS, "ranges": fieldday.RANGES, "profiles": prof, "missing": bool(s["weather_id"]) and not any(x["id"] == s["weather_id"] for x in prof),
                   "project_levels": len((env.get("wind") or {}).get("levels") or []), "result": last["result"] if last else None, "current": current, "now_utc": _utc()[:16],
                   "has_rocket": _design(sc) is not None, "guidance": fieldday.GUIDANCE})


def field_day_set(sc: Any, body: dict) -> dict:
    from ..flight import fieldday
    cur = sc.session.field_day() or {}
    try:
        s = fieldday.settings({**cur, **body, "limits": {**(cur.get("limits") or {}), **(body.get("limits") or {})} if body.get("limits") is not None or cur.get("limits") else {}})
    except fieldday.FieldDayError as exc:
        raise _err(exc) from None
    if "weather_id" in body and s["weather_id"] is not None and not any(x["id"] == s["weather_id"] for x in _profiles(sc)):
        raise RouteError("UNKNOWN_PROFILE", "that download is no longer there", "", "choose another, or download it again on the Flight page", "weather_id", status=404)
    sc.session.set_field_day(fieldday.stored(s), f"field_day:{','.join(sorted(body))}")
    return field_day_get(sc)


def _field_ready(sc: Any, params: dict) -> dict:
    if params:
        raise RouteError("BAD_PARAMS", "the check takes no parameters", field="params", status=422)
    if _design(sc) is None:
        raise RouteError("NO_ROCKET", "the project has no rocket yet", "", "build or import a rocket first", "design", status=409)
    _no_plugins(sc, "the go/no-go check")
    return {}


def field_day_job(sc: Any, ctx: Any) -> dict:
    from ..core.jobs import JobCancelled
    from ..flight import fieldday
    from ..weather import WeatherError
    from ..weather.cache import Cache
    from .engines import EngineError
    s = _field_settings(sc)
    key, doc = _field_key(sc, s), sc.session.document(photos=False)
    try:
        prof = Cache(sc.user_dir).load(s["weather_id"]) if s["weather_id"] else None
        cond = fieldday.conditions(sc.session.inputs_of("environment"), prof, s["observed"])
    except WeatherError as exc:
        raise _err(exc) from None
    mc = None
    if prof is None and s["observed"] is None:                                  # the Monte Carlo flew the project's own weather
        mc = sc.session.peek("mc", lambda v, rs, st, why, err: {"landing": copy.deepcopy(v.get("landing")), "stats": copy.deepcopy(v.get("stats"))} if rs == "solved" and st == "solved" and v else None)
    ctx.on_cancel(lambda: getattr(sc.engines, "interrupt", lambda n: None)("flight"))
    try:
        r = _engine(sc, "field_day", {"case": _digest(doc), "document": doc, "conditions": cond, "settings": s, "limits": _limits(sc)[1], "now_utc": _utc(), "mc": mc,
                                      "mc_parameters": (sc.session.inputs_of("mc") or {}).get("parameters")}, ctx.progress)
    except EngineError:
        if ctx.cancelled:
            raise JobCancelled(ctx.job_id) from None
        raise
    ctx.check_cancelled()
    with state(sc).lock:
        state(sc).check = {"key": key, "result": r}
    return {"verdict": r["verdict"], "reasons": r["reasons"]}


# --------------------------------------------------------------------------------------------- registration

def job_kinds(sc: Any) -> dict:
    def find(params: dict) -> dict:
        r = _parse(FinderReq, params)
        _no_plugins(sc, "the motor finder")
        x = _finder(sc, r)
        if not x["wanted"]:
            raise RouteError("NOTHING_FITS", "no motor of the library fits this mount and the filters", "", "clear a filter, or import or download motors", "filters", status=409)
        return r.model_dump(mode="python")
    return {"flier.finder": (find, lambda ctx, **p: finder_job(sc, ctx, **p)),
            "flier.calibrate": (lambda p: _to_calibrate(sc, p), lambda ctx, id: calibrate_job(sc, ctx, id)),
            "flier.field_day": (lambda p: _field_ready(sc, p), lambda ctx: field_day_job(sc, ctx))}


def _job(kind: str) -> Callable:
    return lambda sc, body: {"job_id": sc.submit_job(kind, body), "kind": kind}


GET = {"/v1/flier/delay": recommended_delay, "/v1/flier/logbook": logbook_get, "/v1/flier/field-day": field_day_get}
POST = {"/v1/flier/finder": finder_query, "/v1/flier/finder/run": _job("flier.finder"), "/v1/flier/finder/use": finder_use, "/v1/flier/finder/csv": finder_csv,
        "/v1/flier/delay/use": delay_use, "/v1/flier/logbook/add": logbook_add, "/v1/flier/logbook/edit": logbook_edit, "/v1/flier/logbook/remove": logbook_remove,
        "/v1/flier/logbook/photo": photo_add, "/v1/flier/logbook/photo/remove": photo_remove, "/v1/flier/logbook/photo/get": photo_get, "/v1/flier/logbook/overlay": overlay,
        "/v1/flier/logbook/align": align, "/v1/flier/logbook/calibrate": _job("flier.calibrate"), "/v1/flier/logbook/apply": calibration_apply,
        "/v1/flier/logbook/clear": calibration_clear, "/v1/flier/field-day": field_day_set, "/v1/flier/field-day/check": _job("flier.field_day")}
JOB_ROUTES = ("/v1/flier/finder/run", "/v1/flier/logbook/calibrate", "/v1/flier/field-day/check")


def handle(handler: Any, method: str, path: str) -> None:
    if method == "GET" and path in GET:
        handler._json(200, GET[path](handler.sc))
    elif method == "POST" and path in POST:
        handler._json(202 if path in JOB_ROUTES else 200, POST[path](handler.sc, handler._body()))
    elif path in GET or path in POST:
        handler._err(405, "METHOD", f"{method} not allowed on {path}")
    else:
        handler._err(404, "NOT_FOUND", f"no route {path}")
