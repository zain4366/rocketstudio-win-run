"""Sidecar side of T25: Home, all of Settings, the search behind Ctrl+K, autosave and recovery, plugins, the agent server's switch, document
packs, the failure table and the competition checks (ADR-025). Numbers and texts come from the engine package; the pages compute nothing.

Routes (SI; errors {code, message, why, fix, field}):
  GET  /v1/home                    the open project's headline numbers, its rocket and motor as drawings with their state (HOME-03, UX-H2)
  GET  /v1/home/picture?recent=<path> | ?example=<id>      the side view of a project in the recent list, or of an example (UX-H4)
  GET  /v1/search?q=&kinds=&limit= one index: actions, pages, settings, parts, terms, features (A16, SH-07, UX-SE1)
  GET  /v1/settings                every setting with its section, choices, limits, default and value
  POST /v1/settings/set            {values: {key: value}}      (null: back to the default)
  POST /v1/settings/reset          {section}
  POST /v1/settings/export         {save?}: {filename, text} or, with save, the file in the export folder {path}
  POST /v1/settings/import         {text}: every setting of the file; {changed, left}: what an import never turns on (decision 10)
  GET  /v1/folders · POST /v1/folders/move {folder}            the data folder and what lies in it (SET-05)
  GET  /v1/gpus                    the graphics cards of this computer (SET-07)
  GET  /v1/autosave                status, and the copies earlier runs left behind (SH-08)
  POST /v1/autosave/write          the page is about to go: write the copy now
  POST /v1/autosave/open {id} · /v1/autosave/discard {id}
  GET  /v1/plugins · GET /v1/plugins/text?name=                the switch, the folder, every file with its state (FLT-16)
  POST /v1/plugins/enable {on} · /limit {limit_s} · /trust {name, sha256} · /untrust {name} · /examples {} · /flight {plugins: [{name, params?}]}
  GET  /v1/agent                   the agent server: on, address, key, the open question, the log of its calls (API-04)
  POST /v1/agent/switch {on} · /answer {id, allow} · /key {}
  GET  /v1/packs?pack=             the documents of a pack, each with its state and where to make it (CERT-02, CERT-03, UX-CE3)
  POST /v1/packs/set               {pack? | docs? | texts?}: one undo step
  GET  /v1/fmea · POST /v1/fmea/set {rows? | add? | remove? | hide? | show? | reset?}      the failure table (CERT-10): one undo step
  GET  /v1/irec                    the guide's points for this rocket (CERT-09)
  POST /v1/irec/limit              {rule, field, value | null}: one undo step
  POST /v1/irec/csv                {record_id?}: a static fire in the guide's layout, into the export folder
A plugin's marks on results travel with the project's status; combined, HTML and pack reports are kinds and a format of /v1/reports (t17)."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .ui_routes import RouteError, export_save

SETTINGS_FILE = "settings.json"


def _err(exc: Any, status: int | None = None) -> RouteError:
    return RouteError(exc.code, exc.message, getattr(exc, "why", ""), getattr(exc, "fix", ""), getattr(exc, "field", "") or "", status=status or getattr(exc, "status", 422) or 422)


def _q(q: dict, k: str) -> str:
    return str((q.get(k) or [""])[0])


# ----------------------------------------------------------------------------- Home

def _values(sc: Any, module: str) -> tuple[dict | None, str]:
    """(the values of a solved result, the module's state)."""
    st = (sc.session.status()["modules"].get(module) or {}).get("status") or "absent"
    if st == "absent":
        return None, st
    return sc.session.peek(module, lambda v, rs, *_: v if rs == "solved" else None), st


def _first(state: str, *rows: Any) -> dict:
    for v, extra in rows:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return {"value": float(v), "state": state, **extra}
    return {"value": None, "state": state}


def home(sc: Any, q: dict) -> dict:
    from ..plugins import marks_of
    from ..reports import pictures
    lib, lib_st = _values(sc, "motor_library")
    fl, fl_st = _values(sc, "flight")
    aero, aero_st = _values(sc, "aero")
    solid, solid_st = _values(sc, "solid")
    s = (fl or {}).get("summary") or {}
    conf = next((c for c in (lib or {}).get("configurations") or [] if c.get("id") == lib.get("active")), None)
    mounts = [m for st in (conf or {}).get("stages") or [] for m in st.get("mounts") or [] if m.get("motor")]
    prop = sum((m.get("propellant_mass_kg") or 0.0) * (m.get("count") or 1) for m in mounts)
    nom = ((solid or {}).get("nominal") or {}) if not conf else {}
    from ..solid.ballistics import G0
    impulse = conf.get("total_impulse_Ns") if conf else nom.get("total_impulse_Ns")
    motor_state = lib_st if conf else solid_st
    kpis = [
        {"id": "impulse", "label": "Total impulse", "kind": "impulse", "page": "motor-library" if conf else "solid", "class": (conf or {}).get("class"), **_first(motor_state, (impulse, {}))},
        {"id": "isp", "label": "Isp (average)", "kind": "isp", "page": "motor-library" if conf else "solid", **_first(motor_state, (impulse / (prop * G0) if impulse and prop > 0 else None, {}))},
        {"id": "apogee", "label": "Apogee", "kind": "apogee", "page": "flight", **_first(fl_st, (s.get("apogee_agl_m"), {}))},
        {"id": "margin", "label": "Stability margin", "kind": "stability", "page": "designer", **(_first(fl_st, (s.get("static_margin_t0_cal"), {})) if s else _first(aero_st, (((aero or {}).get("margin_cal") or {}).get("launch"), {})))},
        {"id": "landing", "label": "Landing distance", "kind": "apogee", "page": "flight", **_first(fl_st, (s.get("landing_distance_m"), {}))}]
    marks = marks_of(fl)
    for k in kpis:
        if marks and k["value"] is not None and (k["page"] == "flight" or k["id"] == "margin" and s):
            k["marks"] = marks
    design = sc.session.inputs_of("design")
    marks_x = {k: v for k, v in (("cg", (((aero or {}).get("mass") or {}).get("launch") or {}).get("cg_x_m")), ("cp", (aero or {}).get("cp_x_m"))) if v is not None} if aero_st == "solved" else {}
    rocket = motor = None
    try:
        rocket = pictures.rocket(design, None, marks_x) if design else None
    except Exception:  # noqa: BLE001 - a rocket that cannot be drawn yet is not an error of the page
        pass
    try:
        motor = pictures.motor_of(sc.session.inputs_of, conf)
    except Exception:  # noqa: BLE001
        pass
    mods = sc.session.status()["modules"]
    own = next((m for m in ("solid", "hybrid") if m in mods and (not mounts or any(str(x["motor"]) == f"project:{m}" for x in mounts))), None)
    if own is None and not mounts and "liquid" in mods:                      # T27: a project of an engine; its drawing needs the engine's result
        own = "liquid"
        motor = motor or pictures.liquid(_values(sc, "liquid")[0])
    return {"kpis": kpis, "rocket": {"picture": rocket, "state": (mods.get("design") or {}).get("status") or "absent"},
            "motor": {"picture": motor, "page": own or "motor-library", "state": (mods.get(own) or {}).get("status") if own else lib_st,
                      "names": list(dict.fromkeys(str(m.get("designation") or m["motor"]) for m in mounts))}}


class _Pictures:
    """Side views of files, by path and time of change; a project file is read once."""

    def __init__(self) -> None:
        self.lock, self.kept = threading.Lock(), {}

    def of(self, path: Path) -> dict | None:
        from ..io import project_file
        from ..reports import pictures
        key = (str(path), path.stat().st_mtime_ns)
        with self.lock:
            if key in self.kept:
                return self.kept[key]
        pic = None
        try:
            p = project_file.loads(path.read_text(encoding="utf-8"))
            d = p.modules.get("design")
            pic = pictures.rocket(d.inputs) if d else None
            if pic is None:
                pic = pictures.motor_of(lambda m: p.modules[m].inputs if m in p.modules else None, None)
            if pic is None and "liquid" in p.results:                        # T27: a saved engine with its result
                pic = pictures.liquid(p.results["liquid"].values)
        except Exception:  # noqa: BLE001 - a file that cannot be read or drawn has no picture
            pass
        with self.lock:
            self.kept[key] = pic
            while len(self.kept) > 60:
                self.kept.pop(next(iter(self.kept)))
        return pic


_PICTURES = _Pictures()


def home_picture(sc: Any, q: dict) -> dict:
    from .. import examples
    x = None
    if _q(q, "example"):
        x = next((e for e in examples.index().get("examples") or [] if e.get("id") == _q(q, "example")), None)
        path = examples.examples_dir() / str(x["file"]) if x else None
    else:
        known = {r.get("path") for r in sc.prefs.get().get("recent") or [] if isinstance(r, dict)}
        path = Path(_q(q, "recent")) if _q(q, "recent") in known else None
    if path is None or not path.is_file():
        raise RouteError("NO_PROJECT", "that project is not in the lists of this page", field="recent", status=404)
    return {"picture": _PICTURES.of(path) or (x or {}).get("drawing")}               # T27: an engine's drawing comes with the example (tools/t27/make_examples.py)


# ----------------------------------------------------------------------------- search

def search(sc: Any, q: dict) -> dict:
    from ..help import search as S
    kinds = [k for k in _q(q, "kinds").split(",") if k]
    if any(k not in S.KINDS for k in kinds):
        raise RouteError("BAD_KIND", "kinds are " + ", ".join(S.KINDS), field="kinds")
    try:
        limit = max(1, min(200, int(_q(q, "limit") or 30)))
    except ValueError:
        raise RouteError("BAD_LIMIT", "limit is a whole number", field="limit") from None
    return {"q": _q(q, "q"), "found": S.find(_q(q, "q")[:200], sc.session, kinds or None, limit)}


# ----------------------------------------------------------------------------- settings

def _store(sc: Any) -> Any:
    from ..plugins.trust import Store
    return Store(sc.user_dir)


def _online(sc: Any) -> Any:
    from . import t10
    return t10.state(sc).online


def _doors(sc: Any) -> list[dict]:
    """What an import never turns on, as it stands."""
    from ..core.settings_file import DOORS
    st = _store(sc)
    on = {"online_data": _online(sc).get()["enabled"], "plugins_on": st.enabled(), "plugin_trust": bool(st.trusted()), "mcp_on": sc.agent is not None}
    return [{"id": k, "title": t, "on": bool(on[k])} for k, t in DOORS.items()]


def settings(sc: Any, q: dict | None = None) -> dict:
    from ..core import settings_file as S
    prefs, limit = sc.prefs.get(), _store(sc).limit()
    val = S.everything(prefs, limit)
    return {"sections": list(S.SECTIONS), "prefs": prefs,
            "settings": [{"key": s.key, "section": s.section, "label": s.label, "what": s.what, "default": s.default, "value": val[s.key], "unit": s.unit, "lo": s.lo, "hi": s.hi,
                          "choices": [[k, v] for k, v in s.choices.items()] if s.choices else None} for s in S.SETTINGS]}


def _apply(sc: Any, values: dict) -> list[str]:
    """Write checked settings; the keys whose value changed."""
    from ..core import settings_file as S
    before = S.everything(sc.prefs.get(), _store(sc).limit())
    patch, limit = S.to_patch(values)
    if patch:
        sc.prefs.update(patch)
    if limit is not None:
        _store(sc).set_limit(limit)
    after = S.everything(sc.prefs.get(), _store(sc).limit())
    return [k for k in after if after[k] != before[k]]


def settings_set(sc: Any, body: dict) -> dict:
    from ..core import settings_file as S
    v = body.get("values")
    if not isinstance(v, dict) or not v:
        raise RouteError("BAD_SETTINGS", "give {values: {key: value}}", field="values")
    try:
        v = {k: (S.BY_KEY[k].default if x is None and k in S.BY_KEY else x) for k, x in v.items()}
        for k, x in v.items():
            S.check(k, x)
    except S.SettingsError as exc:
        raise _err(exc) from None
    return {"changed": _apply(sc, v), **settings(sc)}


def settings_reset(sc: Any, body: dict) -> dict:
    from ..core import settings_file as S
    sec = body.get("section")
    try:
        changed = _apply(sc, S.section_defaults(str(sec)))
    except S.SettingsError as exc:
        raise _err(exc) from None
    if sec == "Online data" and _online(sc).get()["enabled"]:
        _online(sc).set_enabled(False)
        changed.append("online_data")
    if sec == "Plugins" and _store(sc).enabled():
        _store(sc).set_enabled(False)
        changed.append("plugins_on")
    if sec == "AI agents" and sc.agent is not None:
        agent_switch(sc, {"on": False})
        changed.append("mcp_on")
    if sec == "Safety checks":
        from . import t14
        t14.limits_set(sc, {"reset": True})
        changed.append("safety")
    return {"changed": changed, **settings(sc)}


def settings_export(sc: Any, body: dict) -> dict:
    from ..core import settings_file as S
    from ..core.appinfo import app_ref
    text = S.dumps(sc.prefs.get(), _store(sc).limit(), app_ref()["version"])
    if body.get("save"):
        return {"filename": SETTINGS_FILE, **export_save(sc.export_dir, {"filename": SETTINGS_FILE, "text": text})}
    return {"filename": SETTINGS_FILE, "text": text}


def settings_import(sc: Any, body: dict) -> dict:
    from ..core import settings_file as S
    try:
        values = S.loads(body.get("text"))
    except S.SettingsError as exc:
        raise _err(exc) from None
    doors = _doors(sc)
    changed = _apply(sc, values)
    return {"changed": changed, "count": len(values), "left": doors, **settings(sc)}


def folders(sc: Any, q: dict | None = None) -> dict:
    from ..core import folders as F
    return {**F.listing(sc.user_dir), "exports": str(sc.export_dir)}


def folders_move(sc: Any, body: dict) -> dict:
    from ..core import folders as F
    from ..core.settings_file import SettingsError
    if sc.user_dir is None:
        raise RouteError("NO_FOLDER", "this app was started without a data folder", status=409)
    try:
        return {**F.move(sc.user_dir, body.get("folder")), "folders": folders(sc)}
    except SettingsError as exc:
        raise _err(exc) from None


def gpus(sc: Any, q: dict | None = None) -> dict:
    from ..core import gpus as G
    return {"gpus": G.listing(), "preference": (sc.prefs.get().get("gpu") or {}).get("preference") or "auto"}


# ----------------------------------------------------------------------------- autosave and recovery

def autosave(sc: Any, q: dict | None = None) -> dict:
    return {**sc.autosave.status(), "offers": sc.autosave.offers()}


def autosave_write(sc: Any, body: dict) -> dict:
    return {"written": sc.autosave.write(), **sc.autosave.status()}


def autosave_open(sc: Any, body: dict) -> dict:
    return sc.autosave.open(str(body.get("id") or ""))


def autosave_discard(sc: Any, body: dict) -> dict:
    sc.autosave.discard(str(body.get("id") or ""))
    return autosave(sc)


# ----------------------------------------------------------------------------- plugins

def plugins(sc: Any, q: dict | None = None) -> dict:
    from ..plugins.api import HOOKS
    from ..plugins.trust import LIMIT_RANGE, examples
    st = _store(sc)
    flight = [r for r in ((sc.session.inputs_of("flight") or {}).get("plugins") or []) if isinstance(r, dict)]
    files = st.files()
    good = {f["name"]: f["sha256"] for f in files if f["state"] == "trusted"}
    return {"on": st.enabled(), "folder": str(st.folder) if st.folder else None, "output": str(st.output) if st.output else None, "limit_s": st.limit(), "limit_range": list(LIMIT_RANGE), "files": files,
            "hooks": HOOKS, "examples": [p.name for p in examples()],
            "flight": [{**r, "ready": st.enabled() and good.get(r.get("name")) == r.get("sha256")} for r in flight]}


def _with_store(fn: Any) -> Any:
    def go(sc: Any, body: dict) -> dict:
        from ..plugins import PluginError
        try:
            extra = fn(_store(sc), body, sc)
        except PluginError as exc:
            raise _err(exc) from None
        return {**plugins(sc), **(extra or {})}
    return go


def _attach(st: Any, body: dict, sc: Any) -> None:
    """The plugins that fly with the open project's flight, each with the hash this user trusts."""
    from ..plugins import PluginError
    from ..plugins.trust import check_params
    rows, out = body.get("plugins"), []
    if not isinstance(rows, list):
        raise PluginError("BAD_PLUGINS", "give a list of plugins")
    files = {f["name"]: f for f in st.files()}
    for r in rows:
        f = files.get(r.get("name")) if isinstance(r, dict) else None
        if f is None or f["state"] != "trusted":
            raise PluginError("PLUGIN_NOT_TRUSTED", f"{(r or {}).get('name') if isinstance(r, dict) else 'that'} is not a plugin you trust", fix="look at it and trust it in Settings, Plugins")
        params = check_params(r["params"]) if r.get("params") else {}
        out.append({"name": f["name"], "sha256": f["sha256"], **({"params": params} if params else {})})
    cur = dict(sc.session.inputs_of("flight") or {})
    cur.pop("plugins", None)
    if out:
        cur["plugins"] = out
    sc.session.set_inputs("flight", inputs=cur)


# ----------------------------------------------------------------------------- the agent server

def agent(sc: Any, q: dict | None = None) -> dict:
    from ..mcp.tools import TOOLS
    from . import agent as A
    return {**A.state(sc), "tools": [{"name": k, "title": t["title"], "asks": not t["annotations"]["readOnlyHint"]} for k, t in TOOLS.items()]}


def agent_switch(sc: Any, body: dict) -> dict:
    from . import agent as A
    if not isinstance(body.get("on"), bool):
        raise RouteError("BAD_SWITCH", "on is true or false", field="on")
    try:
        A.switch(sc, body["on"])
    except OSError as exc:
        raise RouteError("NO_PORT", "the agent server could not open its port", str(exc), "close other programs that listen on this computer and try again", status=500) from None
    return agent(sc)


def agent_answer(sc: Any, body: dict) -> dict:
    if sc.agent is None or not sc.agent.answer(str(body.get("id") or ""), body.get("allow") is True):
        raise RouteError("NO_QUESTION", "that question is not open any more", "it was answered, or two minutes went by", status=409)
    return agent(sc)


def agent_key(sc: Any, body: dict) -> dict:
    from . import agent as A
    A.new_key(sc)
    return agent(sc)


# ----------------------------------------------------------------------------- packs, failure table, competition checks

def _ctx(sc: Any) -> Any:
    from ..reports.doc import Formatter
    from ..reports.kinds import Ctx
    return Ctx(sc, Formatter(sc.prefs.get()))


def _changed(sc: Any, part: str, fn: Any, body: dict) -> None:
    from ..cert import CertError
    try:
        new = fn(sc.session.fly_day().get(part), body)
    except CertError as exc:
        raise _err(exc) from None
    sc.session.set_fly_day(part, new)


def packs(sc: Any, q: dict | None = None) -> dict:
    from ..cert import CertError
    from ..cert import packs as P
    try:
        return P.state(_ctx(sc), sc.session.fly_day(), _q(q or {}, "pack") or None)
    except CertError as exc:
        raise _err(exc) from None


def packs_set(sc: Any, body: dict) -> dict:
    from ..cert import packs as P
    _changed(sc, "packs", P.edited, body)
    return packs(sc)


def fmea(sc: Any, q: dict | None = None) -> dict:
    from ..cert import fmea as F
    return F.table(_ctx(sc), sc.session.fly_day().get("fmea"))


def fmea_set(sc: Any, body: dict) -> dict:
    from ..cert import fmea as F
    _changed(sc, "fmea", F.edited, body)
    return fmea(sc)


def irec(sc: Any, q: dict | None = None) -> dict:
    from ..cert import irec as I
    return I.state(_ctx(sc), sc.session.fly_day().get("irec"))


def irec_limit(sc: Any, body: dict) -> dict:
    from ..cert import irec as I
    _changed(sc, "irec", lambda cur, b: I.merge_limits(cur, str(b.get("rule")), str(b.get("field")), b.get("value")), body)
    return irec(sc)


def irec_csv(sc: Any, body: dict) -> dict:
    from ..cert import CertError
    from ..cert import irec as I
    recs = (sc.session.inputs_of("test_data") or {}).get("records") or []
    rid = body.get("record_id")
    rec = next((r for r in recs if r.get("id") == rid), None) if rid else (recs[0] if recs else None)
    if rec is None:
        raise RouteError("NO_RECORD", "the project has no such static fire", fix="import one on the Test Data page", field="record_id", status=404)
    try:
        text = I.static_csv(rec)
    except CertError as exc:
        raise _err(exc) from None
    name = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(rec.get("name") or rec["id"]))[:60] or "static_fire"
    return {"record_id": rec["id"], "samples": text.count("\n") - 1, **export_save(sc.export_dir, {"filename": f"{name}_static_fire.csv", "text": text})}


GET = {"/v1/home": home, "/v1/home/picture": home_picture, "/v1/search": search, "/v1/settings": settings, "/v1/folders": folders, "/v1/gpus": gpus, "/v1/autosave": autosave, "/v1/plugins": plugins,
       "/v1/plugins/text": lambda sc, q: _with_text(sc, _q(q, "name")), "/v1/agent": agent, "/v1/packs": packs, "/v1/fmea": fmea, "/v1/irec": irec}
POST = {"/v1/settings/set": settings_set, "/v1/settings/reset": settings_reset, "/v1/settings/export": settings_export, "/v1/settings/import": settings_import, "/v1/folders/move": folders_move,
        "/v1/autosave/write": autosave_write, "/v1/autosave/open": autosave_open, "/v1/autosave/discard": autosave_discard,
        "/v1/plugins/enable": _with_store(lambda st, b, sc: st.set_enabled(b.get("on"))), "/v1/plugins/limit": _with_store(lambda st, b, sc: st.set_limit(b.get("limit_s"))),
        "/v1/plugins/trust": _with_store(lambda st, b, sc: st.trust(str(b.get("name") or ""), str(b.get("sha256") or ""))), "/v1/plugins/untrust": _with_store(lambda st, b, sc: {"had": st.untrust(str(b.get("name") or ""))}),
        "/v1/plugins/examples": _with_store(lambda st, b, sc: {"copied": st.copy_examples()}), "/v1/plugins/flight": _with_store(_attach),
        "/v1/agent/switch": agent_switch, "/v1/agent/answer": agent_answer, "/v1/agent/key": agent_key, "/v1/packs/set": packs_set, "/v1/fmea/set": fmea_set, "/v1/irec/limit": irec_limit, "/v1/irec/csv": irec_csv}
PREFIXES = ("/v1/home", "/v1/search", "/v1/settings", "/v1/folders", "/v1/gpus", "/v1/autosave", "/v1/plugins", "/v1/agent", "/v1/packs", "/v1/fmea", "/v1/irec")


def _with_text(sc: Any, name: str) -> dict:
    from ..plugins import PluginError
    try:
        return _store(sc).text(name)
    except PluginError as exc:
        raise _err(exc) from None
    except OSError:
        raise RouteError("NO_PLUGIN", f"no plugin {name[:60]!r} in the folder", field="name", status=404) from None


def handle(handler: Any, method: str, path: str, q: dict) -> None:
    if path in GET or path in POST:
        want = "GET" if path in GET else "POST"
        if method != want:
            return handler._err(405, "METHOD", f"use {want} on {path}")
        r = GET[path](handler.sc, q) if want == "GET" else POST[path](handler.sc, handler._body())
        return handler._json(200, json.loads(json.dumps(r, default=str)))
    return handler._err(404, "NOT_FOUND", f"no route {path}")
