"""Sidecar side of the Flight Computer Bench (T30a; UI_SPEC 5.23 UX-HB1 to UX-HB4; FLT-25; ADR-035).

A test runs in an engine process of its own (`BenchWorker`: the flight engine's program, started for the first test, stopped after ten idle minutes), so neither a page redraw nor a running flight
disturbs the pace. One test at a time. What the process reports about ten times a second is what the page asks for (GET /v1/bench/live).

A test with a real port starts only with the user's word that nothing is connected that can fire. The routes ask for it, the job asks for it, and the engine process asks for it again before it
opens the port. The agent server has no tool that reaches any of this.

Routes (SI; errors {code, message, why, fix, field})
  GET  /v1/bench/state     the planned events, the settings (the project's or the first ones), the columns and choices, example lines and how full the line is, the kept tests, the last one
  GET  /v1/bench/ports     the serial ports of this computer, and the one used last
  GET  /v1/bench/example   an example receiver for the format as it is set
  POST /v1/bench/inputs    {inputs}: settings.bench.inputs (BenchInputs), one undo step
  POST /v1/bench/run       {port, word}: 202 {job_id} (job bench.run)
  GET  /v1/bench/live      ?since=k: the running test and the log from line k on
  GET  /v1/bench/last      the last test in full
  POST /v1/bench/keep      {name}: the last test into the project, one undo step
  POST /v1/bench/remove    {id}: a kept test away, one undo step
  POST /v1/bench/csv       {id}: the events of a kept test or of the last one: {filename, text}
  POST /v1/bench/log       the lines that came back in the last test: {filename, text}
"""

from __future__ import annotations

import copy
import csv
import io
import json
import logging
import math
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import t30
from .t14 import _clean, _parse, _session_err
from .ui_routes import RouteError

log = logging.getLogger("rocketstudio.api.t30a")
LIMIT_S = 7200.0
WORDS = {"on_time": "on time", "early": "early", "late": "late", "missing": "missing", "unexpected": "came, though it must not", "as_wanted": "did not come, as wanted", "no_event": "the flight has no such event",
         "not_sent": "the test ended before it", "waiting": "still to come"}
NOT_CONFIRMED = ("NOT_CONFIRMED", "say first that nothing is connected that can fire", "the flight computer switches its outputs in this test as it does in flight",
                 "disconnect igniters, e-matches and charges, then tick the box", "word")


# ----------------------------------------------------------------------------- the engine process

class BenchWorker(t30.OptWorker):
    def _make(self) -> Any:
        from .engines import EngineProcess
        tmpl = (getattr(self.sc.engines, "engines", None) or {}).get("flight") if self.sc.engines is not None else None
        if not isinstance(tmpl, EngineProcess) or tmpl.state == "error":
            return None                                                      # no engine processes here (tests, a broken install): in this process
        folder = Path(tmpl.log_path).parent if tmpl.log_path else None
        return EngineProcess("bench1", [*tmpl.argv[:-1], "bench"], env=tmpl.env, cwd=tmpl.cwd, log_path=folder / "engine_bench1.log" if folder else None, ready_timeout=max(tmpl.ready_timeout, 300.0),
                             default_timeout=LIMIT_S, max_restarts=1000)


def worker_of(sc: Any) -> BenchWorker:
    w = getattr(sc, "bench_worker", None)
    if w is None:
        w = sc.bench_worker = BenchWorker(sc)
    return w


def stop(sc: Any) -> None:
    w = getattr(sc, "bench_worker", None)
    if w is not None:
        w.stop()


_TRACE: dict[str, Any] = {}


def op_run(args: dict, emit: Any) -> dict:
    """In the engine process: one test. The readings of the last flight are kept, so a second test starts at once."""
    from ..bench import loop, runner, settings, trace
    inp = settings.BenchInputs.model_validate(args["inputs"])
    if inp.connection == "port" and args.get("word") is not True:
        raise trace.BenchError(*NOT_CONFIRMED)
    if _TRACE.get("key") != args["key"]:
        _TRACE.clear()
        _TRACE.update(trace=(loop.prepare if inp.board_flies else trace.of_flight)(str(args["document"]), inp), key=args["key"])
    flight = loop.BoardFlight(_TRACE["trace"], inp, settings.rules_of(inp, _TRACE["trace"].trace.planned)) if inp.board_flies else None         # T32a: what this test's board makes of it
    return runner.run(flight.trace if flight else _TRACE["trace"], inp, args.get("port"), emit, Path(args["cancel_file"]).exists, flight)


# ----------------------------------------------------------------------------- the job

class _Live:
    """What the page draws while a test runs."""

    def __init__(self, job_id: str):
        self.job_id, self.lock, self.log = job_id, threading.Lock(), []
        self.t0, self.state, self.now = time.perf_counter(), "flying the rocket with its sensors on", {}

    def take(self, m: dict) -> None:
        with self.lock:
            self.log += m.pop("log", [])
            self.state, self.now = m.pop("state", self.state), m

    def fraction(self) -> float:
        n = self.now.get("of") or 0
        return 0.05 + 0.94 * (self.now.get("sent") or 0) / n if n else 0.03

    def view(self, since: int) -> dict:
        with self.lock:
            return {"job_id": self.job_id, "state": self.state, "elapsed_s": time.perf_counter() - self.t0, **self.now, "log": self.log[since:], "next": len(self.log)}


def _busy(sc: Any) -> bool:
    lv = getattr(sc, "bench_live", None)
    return lv is not None and lv.state != "finished"


def _trace_key(inputs: dict, flight_hash: str, avionics: Any) -> str:
    """What the readings depend on."""
    import hashlib
    own = {k: inputs.get(k) for k in ("pad_s", "stop", "stop_after_s")} if not inputs.get("board_flies") else {"pad_s": inputs.get("pad_s"), "board_flies": True}
    ends = [[r.get("event"), r.get("on", True), r.get("late_s")] for r in inputs["rules"]] if inputs.get("rules") is not None and inputs.get("stop", "after_last") == "after_last" and not inputs.get("board_flies") else None
    return hashlib.sha256(json.dumps([own, ends, flight_hash, avionics], sort_keys=True, default=str).encode()).hexdigest()


def run_job(sc: Any, ctx: Any, port: str, word: bool) -> dict:
    from ..core.jobs import JobCancelled
    from .engines import EngineError
    born, doc = sc.session.opened, sc.session.document_copy()
    from ..io import project_file
    b, fl = _block(doc), doc.results.get("flight")
    args = {"document": project_file.dumps(doc), "inputs": b["inputs"], "port": port, "word": word, "key": _trace_key(b["inputs"], fl.input_hash if fl else "", (doc.modules["flight"].inputs or {}).get("avionics"))}
    live = getattr(sc, "bench_live", None)
    if live is None or live.job_id != ctx.job_id:
        live = sc.bench_live = _Live(ctx.job_id)
    folder = Path(tempfile.mkdtemp(prefix="rocketstudio-bench-"))
    flag = folder / "cancel"
    args["cancel_file"] = str(flag)
    holder: dict[str, Any] = {}

    def cancel() -> None:
        flag.write_text("cancel", encoding="utf-8")
        t = threading.Timer(t30.CANCEL_S, lambda: holder["proc"].interrupt() if holder.get("proc") is not None and holder.get("busy") else None)
        t.daemon = True
        t.start()

    def on_message(m: dict) -> None:
        if "live" in m:
            live.take(dict(m["live"]))
            t = live.now.get("t_s")
            ctx.progress(live.fraction(), live.state + (f", {t:+.1f} s" if t is not None and live.state == "sending" else ""))
    worker = worker_of(sc)
    try:
        ctx.progress(0.03, live.state)
        p = holder["proc"] = worker.get()
        ctx.on_cancel(cancel)
        holder["busy"] = True
        try:
            out = p.request("bench_run", args, timeout=LIMIT_S, on_progress=on_message) if p is not None else op_run(args, on_message)
        except EngineError:
            if ctx.cancelled:
                raise JobCancelled(ctx.job_id) from None
            raise
        finally:
            holder["busy"] = False
            worker.idle()
    finally:
        live.state = "finished"
        flag.unlink(missing_ok=True)
        folder.rmdir()
    out.update(id=uuid.uuid4().hex[:12], time=time.time(), flight=fl.input_hash if fl else "", born=born, port=port if out["connection"] == "port" else None, name=sc.session.status().get("name") or "")
    sc.bench_last = _clean(out)
    if out["state"] == "cancelled":
        raise JobCancelled(ctx.job_id)                                       # what there is stays to be looked at
    ctx.progress(1.0, "finished")
    return {"id": out["id"], "summary": out["summary"], "timing": out["timing"]}


def job_kinds(sc: Any) -> dict:
    def validate(params: dict) -> dict:
        return ready_to_run(sc, _parse(RunReq, params))

    def job(ctx, port: str, word: bool) -> dict:
        return run_job(sc, ctx, port, word)
    return {"bench.run": (validate, job)}


# ----------------------------------------------------------------------------- what the page shows

def _inputs(raw: dict) -> Any:
    from ..bench.settings import BenchInputs
    try:
        return BenchInputs.model_validate(raw or {})
    except ValidationError:                                                  # of a later version, or edited by hand
        return BenchInputs()


def _block(project: Any) -> dict:
    """{inputs with every default, tests}."""
    from ..bench import settings
    from .t15 import _full
    b = settings.of(project.settings)
    b["inputs"] = _full(_inputs(b["inputs"]))
    return b


def _flight(sc: Any) -> tuple[dict | None, str, str]:
    """(values without the plots, status, the fingerprint of what was flown)."""
    keep = ("engine", "events", "staging", "deployments")
    from ..core import state as S

    def pick(v, rs, st, why, err):
        return ({**copy.deepcopy({k: v[k] for k in keep if k in v}), "series": {"t": list(v["series"]["t"]), "vars": {"altitude": list(v["series"]["vars"]["altitude"])}}} if rs == "solved" and v else None), st
    v, st = sc.session.peek("flight", pick)
    r = sc.session.peek("flight", lambda *_: sc.session._ensure().results.get("flight"))
    return v, st, r.input_hash if r is not None else ""


def _why_not(v: dict | None, status: str) -> dict | None:
    if v is None:
        return {"code": "NOT_SOLVED", "message": "There is no flight yet", "why": "the bench sends the sensor readings of a simulated flight", "fix": "fly the rocket on the Flight page first", "field": "flight"}
    if v.get("engine") != "6dof":
        return {"code": "NEEDS_6DOF", "message": "The bench needs a flight in six degrees of freedom", "why": "the 3-DOF point has no attitude, so nothing turns the sensors", "fix": "choose the 6-DOF engine on the Flight page and fly again",
                "field": "flight.engine"}
    if status != "solved":
        return {"code": "STALE", "message": "The flight is out of date", "why": "the project has changed since it was flown", "fix": "fly the rocket again on the Flight page", "field": "flight"}
    return None


def _sensors(sc: Any) -> tuple[Any, list[dict]]:
    from ..flight import avionics
    try:
        cfg = avionics.Avionics.model_validate((sc.session.inputs_of("flight") or {}).get("avionics") or {})
    except ValidationError:
        cfg = avionics.Avionics()
    from .t23 import _site
    site = _site(sc)
    here = site.get("latitude_deg") is not None and site.get("longitude_deg") is not None
    rows = [{"id": k, "on": getattr(cfg, k).enabled and (k != "gnss" or here), "rate_hz": float(getattr(cfg, k).rate_hz), "no_site": k == "gnss" and getattr(cfg, k).enabled and not here} for k in avionics.COLUMNS]
    return site, rows


def example_trace(site: dict, sensors: list[dict]) -> Any:
    """One second of made-up readings at the sensors' rates, for the example lines and for how full the line gets before anything has flown."""
    import numpy as np

    from ..bench import trace
    level = float(site.get("elevation_m") or 0.0)
    here = [float(site.get("latitude_deg") or 0.0), float(site.get("longitude_deg") or 0.0), level + 1234.5]
    typical = {"accelerometer": [-1.234, 0.567, 98.765], "gyroscope": [-0.01234, 0.02345, -1.23456], "barometer": [88765.43], "gnss": here}
    rec = {s["id"]: {"t": np.arange(max(1, math.ceil(s["rate_hz"] - 1e-9))) / s["rate_hz"], "values": np.tile(typical[s["id"]], (max(1, math.ceil(s["rate_hz"] - 1e-9)), 1))} for s in sensors if s["on"]}
    if not rec:
        raise trace.BenchError("NO_SENSOR", "no sensor is switched on", "there is nothing to send", "switch on at least one sensor", "sensors")
    t, new, held = trace.merge(rec)
    return trace.Trace(t=t, new=new, values=held, velocity=np.zeros((len(t), 3)), rate_hz=max(s["rate_hz"] for s in sensors if s["on"]), planned=[])


def _hex(data: bytes) -> str:
    return data.hex(" ").upper()


def preview(sc: Any, inp: Any) -> dict:
    """The first lines as they would go out, and the load of the line (before the flight: with typical readings)."""
    from ..bench import mavlink, runner, text, trace
    site, sensors = _sensors(sc)
    out: dict[str, Any] = {"sensors": sensors, "lines": [], "header": None, "load": None, "why": None}
    try:
        tr = example_trace(site, sensors)
        trace.check_rate(trace.per_second(tr.t))
        frames = runner.frames_of(tr, inp)
    except trace.BenchError as exc:
        return {**out, "why": exc.as_dict()}
    x = runner.load(tr.t, [len(f) for f in frames], inp)
    if inp.format == "text":
        out["lines"] = [f.decode("ascii").rstrip("\r\n") for f in frames[:3]]
        out["header"] = text.header(inp.text).decode("ascii").rstrip("\r\n") if inp.text.header else None
    else:
        p = mavlink.Parser()
        out["lines"] = [f"{mavlink.MESSAGES[n][2]}: {_hex(mavlink.packet(n, v, k, inp.mavlink.system, inp.mavlink.component))}" for k, (n, v) in enumerate(p.feed(b"".join(frames[:2])))]
    out["load"] = {**x, "lines_per_s": trace.per_second(tr.t), "nearly": x["percent"] is not None and runner.NEARLY < x["percent"] <= runner.FULL, "full": x["percent"] is not None and x["percent"] > runner.FULL}
    return out


def _catalogue() -> dict:
    from ..bench import settings as S
    return {"columns": [{"id": k, "label": w, "sensor": s, "units": [{"unit": u, "digits": d} for u, (_, d) in units.items()]} for k, (w, s, units) in S.COLUMNS.items()], "baud": list(S.BAUD), "axes": list(S.AXES),
            "players": [{"id": k, "label": v} for k, v in S.PLAYERS.items()], "pins": [{"id": k, "label": v} for k, v in S.PINS.items()], "words": WORDS}


def _short(t: dict, flight: str) -> dict:
    """`flight`: the fingerprint of the flight that counts now; none when the project has changed since it was flown."""
    return {**t, "outdated": t.get("flight") != flight}


def _credibility() -> dict:
    from ..core import credibility as cr
    return cr.CredibilityRecord(method_id="flight.bench", badge=cr.ESTIMATE, reference="the stream read back by independent receivers (verify_T30a C1, C2); the sensors are models").model_dump(mode="json")


def _chutes(v: dict | None, events: list[dict]) -> list[tuple[str, str]]:
    """(event, name) of each parachute that the planned flight opens."""
    names = {d["id"]: d["name"] for d in (v or {}).get("deployments") or [] if d.get("id")}
    return [(e["key"], names.get(e["device"]) or e["label"]) for e in events if e.get("device")]


def state(sc: Any) -> dict:
    from ..bench import settings as S
    from ..bench import trace
    from .t15 import _full
    b = _block(sc.session.document_copy())
    inp = S.BenchInputs.model_validate(b["inputs"])
    v, st, flown = _flight(sc)
    now = flown if st == "solved" else ""
    events = S.planned(v) if v else []
    rules = S.rules_of(inp, events)
    last = _here(sc)
    lv = getattr(sc, "bench_live", None)
    return _clean({"why": _why_not(v, st), "inputs": {**b["inputs"], "rules": [_full(r) for r in rules]}, "own_rules": inp.rules is not None, "planned": events, "unheard": [n for k, n in _chutes(v, events) if not any(r.on and r.event == k for r in rules)], "curve": trace.curve_of(v) if v else [],
                   "end_s": S.end_of(inp, events, rules) if events else None, "preview": preview(sc, inp), "choices": _catalogue(), "credibility": _credibility(), "tests": [_short(t, now) for t in b["tests"]],
                   "last": _short({k: x for k, x in last.items() if k != "log"}, now) if last else None, "kept": bool(last) and any(t["id"] == last["id"] for t in b["tests"]),
                   "job": {"job_id": lv.job_id} if _busy(sc) else None})


def _remember(sc: Any) -> Path | None:
    return Path(sc.user_dir) / "bench_port.json" if sc.user_dir else None


def ports(sc: Any) -> dict:
    from ..bench import ports as P
    last, f = None, _remember(sc)
    try:
        last = P.checked(json.loads(f.read_text(encoding="utf-8"))["port"]) if f is not None and f.is_file() else None
    except Exception:  # noqa: BLE001 - a file that was edited is no port
        last = None
    try:
        found = P.listed()
    except Exception as exc:  # noqa: BLE001 - said, and a name can still be typed
        log.exception("no list of ports")
        return {"ports": [], "last": last, "error": str(exc)[:200]}
    return {"ports": found, "last": last, "error": None}


def example(sc: Any) -> dict:
    from ..bench import example as X
    inp = _inputs(_block(sc.session.document_copy())["inputs"])
    v, _, _ = _flight(sc)
    from ..bench import settings as S
    words = next((r.text for r in S.rules_of(inp, S.planned(v) if v else []) if r.on and r.way == "text"), "EVENT DROGUE")
    return {"format": inp.format, "text": X.receiver(inp, words.replace('"', "'"))}


# ----------------------------------------------------------------------------- routes that change something

class InputsReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inputs: dict
    coalesce: str | None = Field(None, max_length=60)


class RunReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    port: str = Field("", max_length=120)
    word: bool = False


class KeepReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("", max_length=80)


class IdReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(None, max_length=40)


def _store(sc: Any, inputs: dict, tests: list, coalesce: str | None = None) -> None:
    from ..bench import settings
    from .session import SessionError
    try:
        sc.session.set_bench(settings.stored(inputs, tests), coalesce)
    except SessionError as exc:
        raise _session_err(exc) from None


def set_inputs(sc: Any, body: dict) -> dict:
    """POST /v1/bench/inputs. What a setting's own rules refuse is said in their words, for the field that was typed in."""
    from ..bench import settings as S
    r = _parse(InputsReq, body)
    try:
        m = S.BenchInputs.model_validate(r.inputs)
    except ValidationError as exc:
        e = exc.errors()[0]
        loc = ".".join(str(x) for x in e["loc"])
        if e["type"] == "value_error":
            raise RouteError("BAD_SETTINGS", str(e["ctx"]["error"]), "", "", loc, status=422) from None
        lo, hi = (e.get("ctx") or {}).get("ge"), (e.get("ctx") or {}).get("le")
        raise RouteError("BAD_SETTINGS", f"it must be at least {lo:g}" if lo is not None else f"it can be {hi:g} at most" if hi is not None else e["msg"], "", "", loc, status=422) from None
    known = {e["key"] for e in S.planned(v)} if (v := _flight(sc)[0]) else None
    old = _block(sc.session.document_copy())
    if known is not None and m.rules is not None:
        there = {x["event"] for x in old["inputs"].get("rules") or []}
        if bad := [x.event for x in m.rules if x.event != "none" and x.event not in known and x.event not in there]:
            raise RouteError("NO_EVENT", f"the flight has no event {bad[0]!r}", "", "choose one of the planned events", "rules", status=422)
    _store(sc, m.model_dump(mode="python"), S.of(sc.session.document_copy().settings)["tests"], r.coalesce)
    return state(sc)


def ready_to_run(sc: Any, r: RunReq) -> dict:
    """Everything that can be said before a test starts is said here."""
    from ..bench import ports as P
    from ..bench import runner, trace
    if _busy(sc):
        raise RouteError("BUSY", "a test is running", "one runs at a time", "wait for it, or cancel it", status=409)
    inp = _inputs(_block(sc.session.document_copy())["inputs"])
    try:
        port = P.checked(r.port) if inp.connection == "port" else ""
        if inp.connection == "port" and r.word is not True:
            raise trace.BenchError(*NOT_CONFIRMED)
        v, st, _ = _flight(sc)
        if why := _why_not(v, st):
            raise trace.BenchError(*(why[k] for k in ("code", "message", "why", "fix", "field")))
        p = preview(sc, inp)
        if p["why"]:
            raise trace.BenchError(*(p["why"][k] for k in ("code", "message", "why", "fix", "field")))
        runner.check_load(p["load"], inp)
    except trace.BenchError as exc:
        d = exc.as_dict()
        raise RouteError(d["code"], d["message"], d["why"], d["fix"], d["field"], status=409 if d["code"] in ("NOT_SOLVED", "NEEDS_6DOF", "STALE") else 422) from None
    return {"port": port, "word": bool(r.word)}


def run(sc: Any, body: dict) -> dict:
    r = _parse(RunReq, body)
    jid = sc.submit_job("bench.run", r.model_dump())
    if getattr(sc, "bench_live", None) is None or sc.bench_live.job_id != jid:
        sc.bench_live = _Live(jid)
    if r.port and (f := _remember(sc)) is not None:
        from ..bench import ports as P
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"port": P.checked(r.port)}), encoding="utf-8")
        except (OSError, Exception):  # noqa: BLE001 - only a convenience
            pass
    return {"job_id": jid, "kind": "bench.run"}


def live(sc: Any, query: dict) -> dict:
    lv = getattr(sc, "bench_live", None)
    if lv is None:
        return {"state": "none", "log": [], "next": 0}
    try:
        since = int((query.get("since") or ["0"])[0] or 0)
    except ValueError:
        raise RouteError("BAD_SINCE", "since must be an integer", field="since", status=422) from None
    return _clean(lv.view(max(0, since)))


def _here(sc: Any) -> dict | None:
    """The last test, when it was one of the project that is open."""
    v = getattr(sc, "bench_last", None)
    return v if v and v["born"] == sc.session.opened else None


def _last(sc: Any) -> dict:
    v = _here(sc)
    if not v:
        raise RouteError("NO_TEST", "there is no test yet", "", "start one first", status=409)
    return v


KEPT = ("id", "time", "state", "connection", "player", "format", "lines", "lines_of_the_trace", "samples", "rate_hz", "from_s", "until_s", "timing", "events", "summary", "echo", "flight", "flown")


def keep(sc: Any, body: dict) -> dict:
    from ..bench import settings as S
    r, v = _parse(KeepReq, body), _last(sc)
    b = S.of(sc.session.document_copy().settings)
    if any(t["id"] == v["id"] for t in b["tests"]):
        raise RouteError("ALREADY_KEPT", "this test is in the project already", field="id", status=409)
    if len(b["tests"]) >= S.TESTS_KEPT:
        raise RouteError("FULL", f"the project keeps {S.TESTS_KEPT} tests", "", "remove one first", status=409)
    test = {"name": r.name.strip() or f"Test {len(b['tests']) + 1}", **{k: copy.deepcopy(v.get(k)) for k in KEPT if k != "flown" or k in v}}
    if "flown" in test:
        test["flown"]["curve"] = []                                              # the plot of a kept test is the planned one
    _store(sc, b["inputs"], [*b["tests"], test])
    return state(sc)


def remove(sc: Any, body: dict) -> dict:
    from ..bench import settings as S
    r, b = _parse(IdReq, body), S.of(sc.session.document_copy().settings)
    left = [t for t in b["tests"] if t["id"] != r.id]
    if len(left) == len(b["tests"]):
        raise RouteError("NO_TEST", "the project has no such test", field="id", status=404)
    _store(sc, b["inputs"], left)
    return state(sc)


def _file(sc: Any, what: str, ext: str) -> str:
    from .t23 import _filename
    return _filename(f"{sc.session.status().get('name') or 'rocket'} {what}", ext)


def to_csv(sc: Any, body: dict) -> dict:
    from ..bench import settings as S
    r = _parse(IdReq, body)
    v = next((t for t in S.of(sc.session.document_copy().settings)["tests"] if t["id"] == r.id), None) if r.id else None
    v = v or _last(sc)
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["Event", "Planned [s]", "Came back [s]", "Difference [s]", "Early allowed [s]", "Late allowed [s]", "Verdict", "Height planned [m]", "Height when it came [m]", "Repeats", "What came back"])
    for e in v["events"]:
        w.writerow([e["label"], e["planned_s"], e["landed_s"], e["off_s"], e["early_s"], e["late_s"], WORDS[e["verdict"]], e.get("planned_height_m"), e.get("landed_height_m"), e["repeats"], e["by"]])
    return {"filename": _file(sc, "flight computer test", ".csv"), "text": "\ufeff" + f.getvalue()}


def to_log(sc: Any, body: dict) -> dict:
    v = _last(sc)
    head = f"# {v['name']}: what the {'loop-back' if v['connection'] == 'loop' else 'flight computer'} sent back; seconds from ignition"
    rows = [f"{x['t_s']:+.3f}\t{x['text']}" if x["t_s"] is not None else f"before\t{x['text']}" for x in v["log"]]
    more = v["back"]["log_total"] - len(v["log"])
    return {"filename": _file(sc, "flight computer log", ".txt"), "text": "\n".join([head, *rows, *([f"# {more} more lines not kept"] if more > 0 else [])]) + "\n"}


GET = {"/v1/bench/state": state, "/v1/bench/ports": ports, "/v1/bench/example": example, "/v1/bench/last": _last}
POST = {"/v1/bench/inputs": set_inputs, "/v1/bench/run": run, "/v1/bench/keep": keep, "/v1/bench/remove": remove, "/v1/bench/csv": to_csv, "/v1/bench/log": to_log}


def handle(handler: Any, method: str, path: str, query: dict | None = None) -> bool:
    """Answer a /v1/bench/ route."""
    sc = handler.sc
    if method == "GET" and path == "/v1/bench/live":
        handler._json(200, live(sc, query or {}))
    elif method == "GET" and path in GET:
        handler._json(200, GET[path](sc))
    elif method == "POST" and path in POST:
        out = POST[path](sc, handler._body())
        handler._json(202 if path == "/v1/bench/run" else 200, out)
    elif path in GET or path in POST or path == "/v1/bench/live":
        handler._err(405, "METHOD", f"{method} not allowed on {path}")
    else:
        handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
