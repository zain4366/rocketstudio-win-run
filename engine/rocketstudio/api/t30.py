"""Sidecar side of the Optimize page (T30; UI_SPEC 5.14 UX-OP1, UX-OP2, UX-OP3; OPT-01, OPT-02, OPT-03, OPT-05; ADR-033) and of the local
sensitivity table beside the Monte Carlo's (MC-04).

Every number the page shows is the Optimise module's result (rocketstudio.opt.module) or, for the lists it offers, the project's inputs
read when asked. A study runs in an engine process of its own (`OptWorker`: the flight engine's program, started when the first study
starts, stopped after OPT_IDLE_S without one), so the Flight page's engine stays free. Every rocket flown is sent on as it lands: the page
asks for them (GET /v1/opt/live) while the job runs. Cancel puts down a flag that the study reads between two rockets and between the steps
of a long one; it then ends with the best design so far. A study that does not notice within CANCEL_S loses its process.

Routes (SI; errors {code, message, why, fix, field})
  GET  /v1/opt/state         what may change, the goals and limits, the settings (the project's or a first suggestion), the three results with
                             current / applied / outdated, the running job; why a study cannot run
  POST /v1/opt/inputs        {inputs}: modules.opt.inputs (OptInputs), one undo step
  POST /v1/opt/run           {what: rocket | engine | sensitivity}: 202 {job_id} (job opt.run); what is missing in the project is made first
                             (one undo step)
  GET  /v1/opt/live          ?since=k: the running study: its state and the points from k on
  POST /v1/opt/apply         {what: rocket | engine}: the best design into the project, one undo step; refused when the project changed
  POST /v1/opt/csv           {what: rocket | engine | sensitivity}: {filename, text}
"""

from __future__ import annotations

import copy
import csv
import io
import logging
import math
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from .t14 import _clean, _parse, _session_err
from .ui_routes import RouteError

log = logging.getLogger("rocketstudio.api.t30")
OPT_IDLE_S = 600.0
CANCEL_S = 8.0
LIMIT_S = 7200.0
MADE = ("aero", "environment", "recovery", "flight")


# ----------------------------------------------------------------------------- the engine process

class OptWorker:
    def __init__(self, sc: Any):
        self.sc, self.lock, self.proc, self.timer = sc, threading.Lock(), None, None

    def _make(self) -> Any:
        from .engines import EngineProcess
        tmpl = (getattr(self.sc.engines, "engines", None) or {}).get("flight") if self.sc.engines is not None else None
        if not isinstance(tmpl, EngineProcess) or tmpl.state == "error":
            return None                                                      # no engine processes here (tests, a broken install): in this process
        folder = Path(tmpl.log_path).parent if tmpl.log_path else None
        argv = [*tmpl.argv[:-1], "opt"]                                        # the same program, `--worker opt`
        return EngineProcess("opt1", argv, env=tmpl.env, cwd=tmpl.cwd, log_path=folder / "engine_opt1.log" if folder else None, ready_timeout=max(tmpl.ready_timeout, 300.0), default_timeout=LIMIT_S, max_restarts=1000)

    def get(self) -> Any:
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            if self.proc is None or self.proc.state in ("error", "stopped"):
                self.proc = self._make()
                if self.proc is not None:
                    self.proc.start()
            return self.proc

    def idle(self) -> None:
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
            self.timer = threading.Timer(OPT_IDLE_S, self.stop)
            self.timer.daemon = True
            self.timer.start()

    def stop(self) -> None:
        with self.lock:
            p, self.proc = self.proc, None
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
        if p is not None:
            p.stop()


def worker_of(sc: Any) -> OptWorker:
    w = getattr(sc, "opt_worker", None)
    if w is None:
        w = sc.opt_worker = OptWorker(sc)
    return w


def stop(sc: Any) -> None:
    w = getattr(sc, "opt_worker", None)
    if w is not None:
        w.stop()


def op_run(args: dict, emit: Any) -> dict:
    """In the engine process: one study. {result} or {error} (a study that cannot run says why; the process lives on)."""
    from ..io import project_file
    from ..opt import module as M
    from ..opt.optimise import Cancelled
    flag = Path(args["cancel_file"])
    try:
        return {"result": M.run_part(project_file.loads(str(args["document"])), args["what"], args["spec"], lambda row: emit({"row": row}), flag.exists, lambda f, m: emit({"fraction": f, "message": m}))}
    except Cancelled:
        return {"cancelled": True}


# ----------------------------------------------------------------------------- the job

class _Live:
    """What the page draws while a study runs."""

    def __init__(self, job_id: str, what: str, expected: int):
        self.job_id, self.what, self.expected = job_id, what, max(expected, 1)
        self.lock, self.rows, self.best = threading.Lock(), [], None
        self.t0, self.state, self.message = time.perf_counter(), "preparing", "starting the engine"

    def row(self, r: dict) -> None:
        with self.lock:
            self.state, self.message = "running", ""
            self.rows.append(r)
            if r.get("best"):
                self.best = r

    def fraction(self) -> float:
        return 0.04 + 0.86 * (1.0 - math.exp(-len(self.rows) / self.expected))

    def view(self, since: int) -> dict:
        with self.lock:
            return {"job_id": self.job_id, "what": self.what, "state": self.state, "message": self.message, "elapsed_s": time.perf_counter() - self.t0, "n": len(self.rows), "rows": self.rows[since:], "next": len(self.rows), "best": self.best}


def _expected(what: str, spec: dict) -> int:
    """About how many points a search takes: only for the progress bar, which never reaches the end before the study does."""
    if what == "rocket":
        return (len(spec["variables"]) * (3 if spec["method"] == "gradient" else 8) + 4) * max(len(spec["motors"] or [1]), 1) // 2
    return 10


def run_job(sc: Any, ctx: Any, what: str | None = None) -> dict:
    """One study of the open project (or, without a name, every one that is set up); the result is merged into the session, also after a cancel when a design was found."""
    from ..core import pipeline, state
    from ..core.jobs import JobCancelled
    from ..core.modules import Registry
    from ..io import project_file
    from ..opt import module as M
    from .engines import EngineError
    reg = Registry.default()
    proj = project_file.loads(sc.session.document(photos=False))
    r = proj.results.get("opt")
    ctx.opt_project, ctx.opt_part = proj, what
    ctx.opt_previous = r.values if r is not None and r.status == "solved" else {}
    holder: dict[str, Any] = {}
    worker = worker_of(sc)
    flag = Path(tempfile.mkdtemp(prefix="rocketstudio-opt-")) / "cancel"

    def cancel() -> None:
        flag.write_text("cancel", encoding="utf-8")
        p = holder.get("proc")
        if p is not None:
            t = threading.Timer(CANCEL_S, lambda: p.interrupt() if holder.get("busy") else None)
            t.daemon = True
            t.start()

    def run(part: str, spec: dict) -> dict:
        live = getattr(sc, "opt_live", None)
        if live is None or live.job_id != ctx.job_id or live.what != part:
            live = _Live(ctx.job_id, part, _expected(part, spec))
            sc.opt_live = live
        live.expected = _expected(part, spec)

        def on_message(m: dict) -> None:
            if "row" in m:
                live.row(m["row"])
                ctx.progress(live.fraction(), f"{len(live.rows)} " + ("rockets flown" if part == "rocket" else "engines tried"))
            else:
                live.state, live.message = "running", str(m.get("message", ""))
                ctx.progress(max(live.fraction() if live.rows else 0.0, min(float(m.get("fraction", 0.0)), 0.98)), live.message)
        args = {"document": project_file.dumps(proj), "what": part, "spec": spec, "cancel_file": str(flag)}
        p = holder["proc"] = worker.get()
        ctx.on_cancel(cancel)
        holder["busy"] = True
        try:
            out = p.request("opt_run", args, timeout=LIMIT_S, on_progress=on_message) if p is not None else op_run(args, on_message)
        except EngineError:
            if ctx.cancelled:
                raise JobCancelled(ctx.job_id) from None
            raise
        finally:
            holder["busy"] = False
            live.state = "finished"
            worker.idle()
        if out.get("cancelled"):
            raise JobCancelled(ctx.job_id)
        return out["result"]
    ctx.opt_runner = run
    from .t31 import history
    try:
        with history(sc) as store:                                           # T31 (EXP-01): every study is in the history of runs
            outs = pipeline.solve(proj, "opt", registry=reg, store=store, use_cache=False, force=True, upstream=False, ctx=ctx)
    finally:
        lv = getattr(sc, "opt_live", None)
        if lv is not None and lv.job_id == ctx.job_id:
            lv.state = "finished"
        try:
            flag.unlink(missing_ok=True)
            flag.parent.rmdir()
        except OSError:
            pass
    last = outs[-1]
    if last.status == "failed":                                              # the other studies' results stay as they are
        e = last.error or {}
        raise EngineError(str(e.get("code") or "OPT_FAILED"), str(e.get("message") or "the study could not run"), str(e.get("why") or ""), str(e.get("fix") or ""), str(e.get("field") or ""))
    sc.session.merge_solved(project_file.dumps(proj), ["opt"])
    ctx.progress(1.0, "results merged")
    return {"outcomes": [o.as_dict() for o in outs], "what": what, "states": state.statuses(proj)}


def job_kinds(sc: Any) -> dict:
    def validate(params: dict) -> dict:
        w = (params or {}).get("what")
        if w not in ("rocket", "engine", "sensitivity"):
            raise RouteError("BAD_PARAM", "what must be rocket, engine or sensitivity", field="what")
        return {"what": w}

    def job(ctx, what: str) -> dict:
        return run_job(sc, ctx, what)
    return {"opt.run": (validate, job)}


# ----------------------------------------------------------------------------- what the page shows

def _err(exc: Any) -> dict:
    return {k: str(getattr(exc, k, "") or "") for k in ("code", "message", "why", "fix", "field")}


def _words(table: dict, keys: Any = None) -> list[dict]:
    return [{"id": k, "label": v[0], "kind": v[1]} for k, v in table.items() if keys is None or k in keys]


def _study(sc: Any, project: Any, part: str, values: dict, inputs: Any) -> dict:
    """The stored result and whether it still answers for the project: current, applied (the project has this design in it), outdated or none."""
    from ..opt import module as M
    v = values.get(part)
    if not v:
        return {"status": "none", "result": None}
    now = M.key_of(project, part, v["spec"])
    status = "current" if now == v["key"] else "applied" if (getattr(sc, "opt_applied", None) or {}).get(v["key"]) == now else "outdated"
    settings = True
    try:
        settings = M.spec_of(project, inputs, part) == v["spec"] or (part == "engine" and v["spec"]["variables"] is None)
    except Exception:  # noqa: BLE001 - the settings do not run as they are now
        settings = False
    return {"status": status, "same_settings": settings, "result": copy.deepcopy(v)}


def standings(sc: Any, values: dict) -> dict[str, str]:
    """{study: current | applied | outdated} of a solved Optimise module, for the reports."""
    from ..opt import module as M
    project = sc.session.document_copy()
    return {k: _study(sc, project, k, values, None)["status"] for k in M.PARTS if values.get(k)}


def _monte_carlo(sc: Any) -> dict | None:
    """MC-04 beside OPT-05: the global first-order and total indices per parameter, as the Monte Carlo solved them."""
    def pick(values, rstatus, status, why, error):
        s = (values or {}).get("sensitivity") if rstatus == "solved" else None
        return {"status": status, "sensitivity": copy.deepcopy(s)} if s else None
    return sc.session.peek("mc", pick)


def _spreads(sc: Any, nominal: dict) -> dict[str, float]:
    """The standard deviations of the Monte Carlo's parameters that are switched on, in the units of their factors and additions."""
    from pydantic import ValidationError
    from ..mc import module as mc
    from ..mc import params as P
    try:
        inp = mc.McInputs.model_validate(sc.session.inputs_of("mc") or {})
    except ValidationError:
        inp = mc.McInputs()
    out = {}
    for r in P.resolve({k: v.model_dump(mode="python") for k, v in (inp.parameters or {}).items()}, nominal):
        if r["on"] and r["dist"] == "normal":
            out[r["id"]] = float(r["sd"])
        elif r["on"] and r["dist"] == "uniform":
            out[r["id"]] = float(r["half_range"]) / math.sqrt(3.0)
        elif r["on"]:                                                        # a table of values with weights
            x = r.get("values") or []
            w = r.get("weights") or [1.0] * len(x)
            m = sum(a * b for a, b in zip(x, w)) / sum(w)
            out[r["id"]] = math.sqrt(sum(b * (a - m) ** 2 for a, b in zip(x, w)) / sum(w))
    return out


def state(sc: Any) -> dict:
    from pydantic import ValidationError
    from ..opt import chain, engine_opt, gradients
    from ..opt import module as M
    from ..opt import optimise
    project = sc.session.document_copy()
    raw = project.modules["opt"].inputs if "opt" in project.modules else {}
    try:
        inputs = M.OptInputs.model_validate(raw or {})
    except ValidationError:
        inputs = M.OptInputs()
    res = project.results.get("opt")
    values = res.values if res is not None and res.status == "solved" else {}
    out: dict[str, Any] = {"inputs": raw or None, "outputs": _words(chain.OUTPUTS), "goals": list(optimise.GOALS), "limits": list(optimise.LIMITS), "methods": list(optimise.METHODS), "sensitivity_outputs": list(gradients.OUTPUTS)}
    rocket: dict[str, Any] = {"ready": True, "why": None, "catalog": [], "suggested": None, "motors": []}
    try:
        rocket["catalog"] = M.catalog(project)
        rocket["suggested"] = M.suggest_rocket(project, project.settings.safety)
        ml = project.modules["motor_library"].inputs
        rocket["motors"] = [{"id": c["id"], "name": c.get("name") or c["id"], "motors": [_designation(ml, m["motor"]) for s in c.get("stages") or [] for m in s.get("mounts") or []]} for c in ml.get("configurations") or []]
        rocket["active_motor"] = chain.complete_inputs(project)["motor_library"]["active"] or ml["configurations"][0]["id"]
    except chain.ChainError as exc:
        rocket.update(ready=False, why=_err(exc))
    except Exception as exc:  # noqa: BLE001 - a rocket that cannot be read is said, not thrown
        rocket.update(ready=False, why={"code": "NOT_READABLE", "message": f"the rocket cannot be optimised: {exc}"[:300], "why": "", "fix": "", "field": "design"})
    out["rocket"] = {**rocket, **_study(sc, project, "rocket", values, inputs)}
    eng: dict[str, Any] = {"ready": True, "why": None, "kinds": engine_opt.kinds(project), "goals": _words(engine_opt.GOALS), "variables": _words(engine_opt.VARIABLES), "outputs": _words(engine_opt.OUTPUTS), "now": None, "suggested": None,
                           "solid": bool(chain._inputs(project, "solid"))}
    try:
        kind = (inputs.engine.engine if inputs.engine else None) or (eng["kinds"][0] if eng["kinds"] else None)
        e = engine_opt.subject(project, kind)
        now = e.quick() or _solved_hybrid(project)
        if now is None:
            raise engine_opt.EngineError("NOT_SOLVED", "the hybrid motor is not solved yet", "its mixture ratio and pressure follow from its burn", "solve it on the Hybrid Motor page", "hybrid")
        goal = inputs.engine.goal if inputs.engine else "isp_s"
        eng.update(kind=e.kind, pair=e.pair, ambient_p_Pa=e.ambient, now=now, suggested=engine_opt.default_ranges(now, e, goal))
        if goal == "apogee_m":
            engine_opt.Rocket(project)
    except Exception as exc:  # noqa: BLE001
        eng.update(ready=False, why=_err(exc) if hasattr(exc, "code") else {"code": "NOT_READABLE", "message": str(exc)[:300], "why": "", "fix": "", "field": "engine"})
    out["engine"] = {**eng, **_study(sc, project, "engine", values, inputs)}
    out["sensitivity"] = {"ready": rocket["ready"], "why": rocket["why"], **_study(sc, project, "sensitivity", values, inputs)}
    out["monte_carlo"] = _monte_carlo(sc)
    if out["sensitivity"]["result"]:
        try:
            sp = _spreads(sc, out["sensitivity"]["result"]["nominal"])
            out["sensitivity"]["shares"] = {k: gradients.shares(out["sensitivity"]["result"]["rows"], sp, k) for k in gradients.OUTPUTS}
        except Exception:  # noqa: BLE001 - the table stands without the comparison
            log.exception("no shares")
    out["credibility"] = {r.method_id: r.model_dump(mode="json") for r in (res.credibility if res is not None else [])}
    live = getattr(sc, "opt_live", None)
    out["job"] = live.view(len(live.rows)) if live is not None and live.state != "finished" else None
    return _clean(out)


def _designation(ml: dict, key: str) -> str:
    return str(((ml.get("motors") or {}).get(key) or {}).get("designation") or ("this project's solid motor" if key == "project:solid" else key))


def _solved_hybrid(project: Any) -> dict | None:
    r = project.results.get("hybrid")
    n = (r.values or {}).get("nominal") if r is not None and r.status == "solved" else None
    return {"of": float(n["of_average"]), "eps": float(n["eps"]), "pc_Pa": float(n["pc_ignition_Pa"])} if n else None


# ----------------------------------------------------------------------------- routes that change something

class InputsReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inputs: dict


class WhatReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    what: Literal["rocket", "engine", "sensitivity"]


def _raise(exc: Any, status: int = 422) -> None:
    d = _err(exc)
    raise RouteError(d["code"], d["message"], d["why"], d["fix"], d["field"], status=status) from None


def _settings(values: Any) -> Any:
    """The page's settings, checked. What a study's own rules refuse is said in their words, for the field that was typed in."""
    from ..opt import module as M
    try:
        return M.OptInputs.model_validate(values)
    except ValidationError as exc:
        e = exc.errors()[0]
        if e["type"] == "value_error":
            raise RouteError("BAD_SETTINGS", str(e["ctx"]["error"]), "", "", ".".join(str(x) for x in e["loc"]), status=422) from None
        return _parse(M.OptInputs, values)


def set_inputs(sc: Any, body: dict) -> dict:
    """POST /v1/opt/inputs: checked against the project, so that a variable that is not there is said now and not when the study runs."""
    from ..opt import chain
    from ..opt import module as M
    from .session import SessionError
    m = _settings(_parse(InputsReq, body).inputs)
    if m.rocket is not None and m.rocket.variables:
        try:
            known = {v["id"] for v in M.catalog(sc.session.document_copy())}
        except chain.ChainError:
            known = None
        ids = [v.id for v in m.rocket.variables]
        if known is not None and (bad := [i for i in ids if i not in known]):
            raise RouteError("UNKNOWN_VARIABLE", f"the project has no input {bad[0]!r} to change", "the part may have been removed", "remove the row", "rocket.variables", status=422)
        if len(set(ids)) != len(ids):
            raise RouteError("TWICE", "a variable is in the table twice", "", "remove one of the rows", "rocket.variables", status=422)
    if m.rocket is not None and m.rocket.motors:
        confs = {c["id"] for c in (sc.session.inputs_of("motor_library") or {}).get("configurations") or []}
        if bad := [c for c in m.rocket.motors if c not in confs]:
            raise RouteError("NO_CONFIGURATION", f"the project has no motor configuration {bad[0]!r}", "", "choose the motors again", "rocket.motors", status=422)
    try:
        sc.session.set_inputs("opt", inputs=m.model_dump(mode="python"))
    except SessionError as exc:
        raise _session_err(exc) from None
    return state(sc)


def run(sc: Any, body: dict) -> dict:
    """POST /v1/opt/run: everything that can be said before it starts is said here."""
    from ..core.settings_file import module_defaults
    from ..opt import chain, engine_opt
    from ..opt import module as M
    from .session import SessionError
    what = _parse(WhatReq, body).what
    live = getattr(sc, "opt_live", None)
    if live is not None and live.state != "finished":
        raise RouteError("BUSY", "a study is running", "one runs at a time", "wait for it, or cancel it", "what", status=409)
    project = sc.session.document_copy()
    raw = copy.deepcopy(project.modules["opt"].inputs if "opt" in project.modules else {}) or {}
    try:
        inputs = M.OptInputs.model_validate(raw)
        if what == "rocket" and inputs.rocket is None:
            raw["rocket"] = M.suggest_rocket(project, project.settings.safety)
        elif what == "engine" and inputs.engine is None:
            raw["engine"] = {"goal": "isp_s"}
        elif what == "sensitivity" and inputs.sensitivity is None:
            raw["sensitivity"] = {}
        if what == "engine" and not raw["engine"].get("engine"):
            raw["engine"]["engine"] = engine_opt.subject(project).kind
        inputs = M.OptInputs.model_validate(raw)
        spec = M.spec_of(project, inputs, what)
        if what != "engine" or spec["goal"] == "apogee_m":
            data = chain.complete_inputs(project)
            if what == "rocket":
                from ..opt import optimise
                known = {v.id for v in optimise.list_variables(data)}
                if bad := [v["id"] for v in spec["variables"] if v["id"] not in known]:
                    raise M.StudyError("UNKNOWN_VARIABLE", f"the project has no input {bad[0]!r} to change", "the part may have been removed since it was chosen", "remove the row and add another variable", "variables")
        if what == "engine":
            engine_opt.subject(project, spec["engine"])
            if spec["goal"] == "apogee_m":
                engine_opt.Rocket(project)
    except chain.ChainError as exc:
        _raise(exc, 409)
    prefs = sc.prefs.get() or {}
    changes: dict[str, dict] = {}
    if what != "engine" or spec["goal"] == "apogee_m":
        for m in MADE:
            if sc.session.inputs_of(m) is None:
                try:
                    changes[m] = module_defaults(prefs, m) if m in ("environment", "flight") else {}
                except Exception:  # noqa: BLE001 - a bad stored default never blocks a run
                    changes[m] = {}
    if raw != (project.modules["opt"].inputs if "opt" in project.modules else None):
        changes["opt"] = inputs.model_dump(mode="python")
    try:
        if changes:
            sc.session.set_many(changes)
        jid = sc.submit_job("opt.run", {"what": what})
    except SessionError as exc:
        raise _session_err(exc) from None
    sc.opt_live = _Live(jid, what, _expected(what, spec))
    return {"job_id": jid, "kind": "opt.run", "created": sorted(changes)}


def live(sc: Any, query: dict) -> dict:
    lv = getattr(sc, "opt_live", None)
    if lv is None:
        return {"state": "none", "rows": [], "next": 0}
    try:
        since = int((query.get("since") or ["0"])[0] or 0)
    except ValueError:
        raise RouteError("BAD_SINCE", "since must be an integer", field="since", status=422) from None
    return _clean(lv.view(max(0, since)))


def apply(sc: Any, body: dict) -> dict:
    """POST /v1/opt/apply (OPT-02): the numbers of the best design into the project, in one undo step."""
    from ..opt import chain
    from ..opt import module as M
    from .session import SessionError
    what = _parse(WhatReq, body).what
    if what == "sensitivity":
        raise RouteError("NOTHING_TO_APPLY", "a sensitivity table has no design", field="what", status=422)
    project = sc.session.document_copy()
    r = project.results.get("opt")
    v = (r.values if r is not None and r.status == "solved" else {}).get(what)
    if not v:
        raise RouteError("NOT_SOLVED", "the optimiser has no result yet", "", "run it first", "opt", status=409)
    if M.key_of(project, what, v["spec"]) != v["key"]:
        raise RouteError("PROJECT_CHANGED", "the project has changed since this run", "the numbers belong to the rocket as it was then", "run the optimiser again", "opt", status=409)
    try:
        changes = M.apply_changes(project, what, v)
        sc.session.set_many(changes)
    except chain.ChainError as exc:
        _raise(exc, 409)
    except SessionError as exc:
        raise _session_err(exc) from None
    sc.opt_applied = {**(getattr(sc, "opt_applied", None) or {}), v["key"]: M.key_of(sc.session.document_copy(), what, v["spec"])}
    return {"changed": sorted(changes), "status": sc.session.status()}


def to_csv(sc: Any, body: dict) -> dict:
    """POST /v1/opt/csv: the history or the table as it is stored, in SI units."""
    from ..opt import chain, engine_opt
    from .t23 import _filename
    what = _parse(WhatReq, body).what

    def pick(values, rstatus, status, why, error):
        return copy.deepcopy((values or {}).get(what)) if rstatus == "solved" else None
    v = sc.session.peek("opt", pick)
    if not v:
        raise RouteError("NOT_SOLVED", "there is no result to write", "", "run it first", "opt", status=409)
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    if what == "sensitivity":
        w.writerow(["Part", "Input", "Value", "Unit", "Step"] + [f"{words} change for the step [{unit}]" for words, _, unit in (chain.OUTPUTS[k] for k in v["outputs"])] + [f"d({words})/d(input) [SI]" for words, _, _ in (chain.OUTPUTS[k] for k in v["outputs"])])
        for r in v["rows"]:
            w.writerow([r["part"], r["label"], r["value"], r["unit"], r["step_words"]] + [r["effect"][k] for k in v["outputs"]] + [r["derivative"][k] for k in v["outputs"]])
    elif what == "rocket":
        names = {x["id"]: x for x in (v["best"] or {}).get("variables") or []}
        ids = [x["id"] for x in v["spec"]["variables"]]
        keys = sorted({k for r in v["rows"] for k in r["values"]})
        w.writerow(["Flight", "Motor configuration", "Limits kept", "Best so far"] + [f"{names[i]['part']} {names[i]['label']} [{names[i]['unit']}]" if i in names else i for i in ids] + [f"{chain.OUTPUTS[k][0]} [{chain.OUTPUTS[k][2]}]" for k in keys] + ["Why it did not fly"])
        for r in v["rows"]:
            w.writerow([r["n"], r["motor"] or "", "yes" if r["kept"] else "no", "yes" if r["best"] else ""] + r["x"] + [r["values"].get(k) for k in keys] + [r["error"]])
    else:
        w.writerow(["Engine", "O/F", "Expansion ratio", "Chamber pressure [Pa]", engine_opt.GOALS[v["goal"]][0] + f" [{engine_opt.GOALS[v['goal']][2]}]", "Best so far", "Why it could not be worked out"])
        for r in v["rows"]:
            w.writerow([r["n"], *r["x"], r["goal"], "yes" if r["best"] else "", r["error"]])
    title = {"rocket": "optimiser history", "engine": "engine optimiser history", "sensitivity": "local sensitivity"}[what]
    return {"filename": _filename(f"{sc.session.status().get('name') or 'rocket'} {title}", ".csv"), "text": "\ufeff" + f.getvalue()}


GET = {"/v1/opt/state": state}
POST = {"/v1/opt/inputs": set_inputs, "/v1/opt/run": run, "/v1/opt/apply": apply, "/v1/opt/csv": to_csv}


def handle(handler: Any, method: str, path: str, query: dict | None = None) -> bool:
    """Answer a /v1/opt/ route."""
    sc = handler.sc
    if method == "GET" and path == "/v1/opt/live":
        handler._json(200, live(sc, query or {}))
    elif method == "GET" and path in GET:
        handler._json(200, GET[path](sc))
    elif method == "POST" and path in POST:
        out = POST[path](sc, handler._body())
        handler._json(202 if path == "/v1/opt/run" else 200, out)
    elif path in GET or path in POST or path == "/v1/opt/live":
        handler._err(405, "METHOD", f"{method} not allowed on {path}")
    else:
        handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
