"""Sidecar side of the Rocket Designer page (T13; UI_SPEC 5.9, 5.21; UX-RD1-3, RD6-8, UX-NW1; DES-08-10, QA-04,
CERT-07; ADR-011 decision 8 carry-overs; ADR-013).

The page computes nothing: every edit is a command applied by rocketstudio.design.edit to the project's design
(modules.design.inputs) and kept by the session for undo (100 steps; a drag is one step through its coalesce key);
the drawing is rocketstudio.design.scene's, the numbers rocketstudio.design.live's. Every request body is checked by
a pydantic model (ADR-013 decision 6). Routes (SI; errors {code, message, why, fix, field}):

  GET  /v1/design/state       the design, quick mode, motor mounts and their linked motors, the palette, revision
  POST /v1/design/new         {kind: starter|empty|quick}: a new rocket (UX-NW1 wizard; one undo step)
  POST /v1/design/edit        {command | commands, coalesce?, live?, seq?, scene?: diff|full|none, design?}:
                              apply, store, and answer with the new revision, the scene (changed items only for
                              "diff"), the live numbers (newest request wins: an older one answers superseded)
  POST /v1/design/live        {seq?, nocache?}: the live numbers of the stored design (QA-04, DES-09, DES-10)
  POST /v1/design/scene       {}: the whole 2-D scene (and the base for later "diff" answers)
  POST /v1/design/palette     {selected?}: UX-RD2 buttons with the parent each would use or why it is disabled
  POST /v1/design/copy        {ids}: the components for the clipboard (UX-X6)
  POST /v1/design/import      {name, base64}: an .ork file (DES-13); motors resolved against the motor library
                              (T10) and written as motor configurations whose mounts name the rocket's mount
                              components; the rocket and its configurations are one undo step
  POST /v1/design/motor       {mount_id, key, configuration?}: put a library motor in a mount (CERT-07 path)
  POST /v1/design/materials   {text?, kind?}: the materials list (DES-04)
  POST /v1/design/presets     {text?, type?, diameter_m?}: parts presets (CERT-06)
  POST /v1/design/fin_import  {format: csv|svg, text, unit?}: freeform fin points (UX-RD8)
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import re
import threading
import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .ui_routes import RouteError

ORK_MAX_BYTES = 760_000          # one request body (server MAX_BODY 1 MiB) holds the file as Base64; .ork files are usually < 200 kB
LENGTH_UNITS = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048}


# ----------------------------------------------------------------------------- request models

class _Req(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewReq(_Req):
    kind: Literal["starter", "empty", "quick"] = "starter"


class FmtSpec(_Req):
    """The page's unit system, so the live answer carries its numbers formatted (no second round trip; UX-NF1 rules)."""
    system: Literal["SI", "Imperial"] = "SI"
    overrides: dict[str, str] = Field(default_factory=dict)
    sci: bool = True
    decimals: int | None = Field(default=None, ge=0, le=6)       # SET-01 (T25)


class EditReq(_Req):
    command: dict | None = None
    commands: list[dict] | None = Field(None, min_length=1, max_length=200)
    coalesce: str | None = Field(None, max_length=120)
    live: bool = False
    seq: int | None = Field(None, ge=0)
    scene: Literal["diff", "full", "none"] = "none"
    design: bool = True
    fmt: FmtSpec | None = None


class LiveReq(_Req):
    seq: int | None = Field(None, ge=0)
    nocache: bool = False
    fmt: FmtSpec | None = None


class PaletteReq(_Req):
    selected: str | None = Field(None, max_length=80)


class CopyReq(_Req):
    ids: list[str] = Field(min_length=1, max_length=500)


class ImportReq(_Req):
    name: str = Field("rocket.ork", max_length=200)
    base64: str = Field(min_length=4)


class MotorReq(_Req):
    mount_id: str = Field(min_length=1, max_length=80)
    key: str = Field(min_length=1, max_length=200)
    configuration: str | None = Field(None, max_length=80)


class MaterialsReq(_Req):
    text: str = Field("", max_length=80)
    kind: Literal["bulk", "surface", "line"] | None = None


class PresetsReq(_Req):
    text: str = Field("", max_length=80)
    type: str | None = Field(None, max_length=40)
    diameter_m: float | None = Field(None, gt=0, le=5)


class FinImportReq(_Req):
    format: Literal["csv", "svg"]
    text: str = Field(min_length=1, max_length=2_000_000)
    unit: Literal["m", "cm", "mm", "in", "ft"] = "mm"


def _parse(model: type[BaseModel], body: Any):
    try:
        return model.model_validate(body if isinstance(body, dict) else {})
    except ValidationError as exc:
        e = exc.errors()[0]
        loc = ".".join(str(x) for x in e.get("loc", ()))
        raise RouteError("BAD_REQUEST", f"{loc or 'body'}: {e.get('msg')}", "the request does not match the route's schema",
                         "send the fields the route lists", loc, status=422) from None


# ----------------------------------------------------------------------------- per-session state

class _State:
    """Newest-wins bookkeeping for the live numbers (a server-side generation: a request still computing when a newer one
    arrives stops at its next stage and answers "superseded"; ADR-013 decision 3) and the last scene sent ("diff")."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.gen = 0
        self.scene_sent: dict[str, str] = {}
        self.cache_key: str | None = None
        self.cache: dict | None = None
        self.engine_ms: list[float] = []


def _st(sc: Any) -> _State:
    st = getattr(sc, "_t13", None)
    if st is None:
        with sc._lock:
            st = getattr(sc, "_t13", None)
            if st is None:
                st = _State()
                sc._t13 = st
    return st


def _err(exc: Exception, status: int = 422) -> RouteError:
    d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "ERROR", "message": str(exc), "why": "", "fix": "", "field": ""}
    return RouteError(d.get("code", "ERROR"), d.get("message", str(exc)), d.get("why", ""), d.get("fix", ""), d.get("field", ""),
                      status=getattr(exc, "status", status) or status)


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def _design(sc: Any, required: bool = True) -> dict | None:
    from ..design import inputs as dinputs
    from ..design.model import DesignError
    raw = sc.session.inputs_of("design")
    if not isinstance(raw, dict) or not isinstance(raw.get("rocket"), dict):
        if required:
            raise RouteError("NO_ROCKET", "the project has no rocket yet", "the Rocket Designer edits the project's rocket",
                             "start one: New project, or Import an .ork file", "design", status=409)
        return None
    try:
        return dinputs.validate(raw)
    except DesignError as exc:
        raise RouteError(exc.code, exc.message, "the stored rocket does not pass the design checks", exc.fix or "undo the last edit",
                         exc.as_dict().get("field", ""), status=422) from None


def _stored(design: dict) -> dict:
    """What modules.design.inputs keeps: the design, its quick mode, the import report if any."""
    out = {"schema": design.get("schema", 1), "rocket": design["rocket"], "configurations": design.get("configurations") or [],
           "source": design.get("source") or {}}
    if design.get("quick") is not None:
        out["quick"] = design["quick"]
    return out


def _ml_values(sc: Any) -> dict | None:
    from ..design import mounts
    ml = sc.session.inputs_of("motor_library")
    if not isinstance(ml, dict) or not ml.get("configurations"):
        return None
    try:
        return mounts.solved_configurations(ml, sc.session.result_values("solid"))
    except Exception:        # noqa: BLE001 - motor configurations that do not solve are shown on their own page
        return None


# ----------------------------------------------------------------------------- live numbers

TEXT_KINDS = {"length": ("length_m", "length"), "diameter": ("diameter_m", "length"), "cg": ("cg_x_m", "length"),
              "cp": ("cp_x_m", "length")}


def _texts(r: dict, fmt: "FmtSpec | None") -> dict | None:
    """The strip's numbers formatted in the page's unit system by the same function as /v1/units/format."""
    if fmt is None or r.get("superseded") or r.get("error"):
        return None
    from .ui_routes import units_format
    items, keys = [], []
    for k, (field, kind) in TEXT_KINDS.items():
        if isinstance(r.get(field), (int, float)):
            items.append({"value": r[field], "kind": kind}); keys.append(k)
    m = r.get("mass") or {}
    for k, field in (("mass", "launch_kg"), ("mass0", "without_motor_kg")):
        if isinstance(m.get(field), (int, float)):
            items.append({"value": m[field], "kind": "mass"}); keys.append(k)
    if isinstance((r.get("apogee") or {}).get("apogee_m"), (int, float)):
        items.append({"value": r["apogee"]["apogee_m"], "kind": "apogee"}); keys.append("apogee")
    # T17: the margin and its share of the length through the same formatter (the reports and Show calculation quote them)
    if isinstance(r.get("margin_cal"), (int, float)):
        items.append({"value": r["margin_cal"], "kind": "stability"}); keys.append("margin")
    if isinstance(r.get("margin_pct_length"), (int, float)):
        items.append({"format": "number", "value": r["margin_pct_length"], "sig": 2}); keys.append("margin_pct")
    out = units_format({"items": items, "system": fmt.system, "overrides": fmt.overrides, "sci": fmt.sci, "decimals": fmt.decimals})["items"]
    return {k: o.get("text") for k, o in zip(keys, out) if "text" in o}


def _live(sc: Any, design: dict, seq: int | None, nocache: bool = False, fmt: "FmtSpec | None" = None) -> dict:
    from ..core.canonical import sha256_of
    from ..design import live
    st = _st(sc)
    with st.lock:
        st.gen += 1                       # newest request wins: any later live request supersedes this one while it runs
        my = st.gen
    ml = _ml_values(sc)
    from .t14 import guide as _guide
    g = _guide(sc)                        # T14: the stability bar reads the project's SET-09 limit
    key = sha256_of({"d": design, "m": ml, "g": g})
    if not nocache and st.cache_key == key and st.cache is not None:
        c = dict(st.cache, seq=seq, cached=True)
        t = _texts(c, fmt)
        return dict(c, text=t) if t is not None else c

    def cancelled() -> bool:
        return st.gen != my               # the client's seq only orders answers on its side (it never crosses clients)

    t0 = time.perf_counter()
    try:
        r = live.compute(design, ml, cancelled, guide=g)
    except Exception as exc:  # noqa: BLE001 - a design that cannot be computed says why, the page keeps working
        return {"seq": seq, "error": {"code": getattr(exc, "code", "LIVE_FAILED"), "message": getattr(exc, "message", str(exc))}}
    ms = (time.perf_counter() - t0) * 1000.0
    if r is None:
        return {"seq": seq, "superseded": True}
    r = _clean(r)
    r["engine_ms"] = ms
    with st.lock:
        st.engine_ms = (st.engine_ms + [ms])[-500:]
        st.cache_key, st.cache = key, r
    t = _texts(r, fmt)
    return dict(r, seq=seq, cached=False, **({"text": t} if t is not None else {}))


# ----------------------------------------------------------------------------- scene

def _scene(sc: Any, design: dict, mode: str) -> dict | None:
    from ..design import mounts, scene
    if mode == "none":
        return None
    ml = _ml_values(sc)
    link = mounts.link(design, ml) if ml else {"motors": {}}
    s = _clean(scene.build(design, link["motors"] or None))
    hashes = {it["id"]: hashlib.sha1(json.dumps(it, sort_keys=True).encode()).hexdigest() for it in s["side"]}
    bh = {it["id"]: hashlib.sha1(json.dumps(it, sort_keys=True).encode()).hexdigest() for it in s["back"]}
    st = _st(sc)
    meta = {k: s[k] for k in ("length_m", "max_radius_m", "span_radius_m", "components")}
    with st.lock:
        if mode == "full":
            st.scene_sent = {**{"s:" + k: v for k, v in hashes.items()}, **{"b:" + k: v for k, v in bh.items()}}
            return {"mode": "full", **meta, "side": s["side"], "back": s["back"]}
        prev = st.scene_sent
        side = [it for it in s["side"] if prev.get("s:" + it["id"]) != hashes[it["id"]]]
        back = [it for it in s["back"] if prev.get("b:" + it["id"]) != bh[it["id"]]]
        gone = sorted({k[2:] for k in prev} - set(hashes) - set(bh))
        st.scene_sent = {**{"s:" + k: v for k, v in hashes.items()}, **{"b:" + k: v for k, v in bh.items()}}
        return {"mode": "diff", **meta, "side": side, "back": back, "removed": gone, "order": [it["id"] for it in s["side"]]}


# ----------------------------------------------------------------------------- routes

def _mounts(design: dict | None, ml: dict | None) -> list[dict]:
    from ..design import mounts
    if design is None:
        return []
    link = mounts.link(design, ml) if ml else {"linked": []}
    by = {x["mount_id"]: x for x in link["linked"]}
    return [{"id": c["id"], "name": c["name"], "type": c["type"], "motor": by.get(c["id"])} for c in mounts.mount_components(design)]


def state(sc: Any) -> dict:
    from ..design import edit
    d = _design(sc, required=False)
    ml = _ml_values(sc)
    st = sc.session.status()
    out = {"has_design": d is not None, "revision": st["revision"], "undo": st["undo"], "redo": st["redo"],
           "palette": edit.palette(d, None), "mounts": _mounts(d, ml),
           "configurations": [{"id": c["id"], "name": c.get("name") or c["id"], "class": c.get("class")} for c in (ml or {}).get("configurations") or []],
           "active_configuration": (ml or {}).get("active")}
    if d is not None:
        out["design"] = _stored(d)
    else:
        out["why"] = "the project has no rocket yet"
        out["fix"] = "start one from the new-project wizard, or import an .ork file"
    return _clean(out)


def new(sc: Any, body: dict) -> dict:
    from ..design import edit
    r = _parse(NewReq, body)
    d = edit.starter("empty" if r.kind == "empty" else "simple")
    if r.kind == "quick":
        d["quick"] = {"enabled": True, "mass_kg": 1.0, "diameter_m": 0.055, "cd": 0.5}
    sc.session.set_inputs("design", inputs=_stored(d))
    return state(sc)


def do_edit(sc: Any, body: dict) -> dict:
    from ..design import edit
    r = _parse(EditReq, body)
    if (r.command is None) == (r.commands is None):
        raise RouteError("BAD_REQUEST", "give 'command' or 'commands'", field="command", status=422)
    d = _design(sc)
    try:
        new_d, info = edit.apply_all(d, r.commands) if r.commands else edit.apply(d, r.command)
    except edit.EditError as exc:
        raise _err(exc, 422) from None
    st = sc.session.set_inputs("design", inputs=_stored(new_d), coalesce=r.coalesce)
    out: dict[str, Any] = {"revision": st["revision"], "undo": st["undo"], "redo": st["redo"], "info": info}
    if r.design:
        out["design"] = _stored(new_d)
    sc_ = _scene(sc, new_d, r.scene)
    if sc_ is not None:
        out["scene"] = sc_
    if r.live:
        out["live"] = _live(sc, new_d, r.seq, False, r.fmt)
    return _clean(out)


def live_route(sc: Any, body: dict) -> dict:
    r = _parse(LiveReq, body)
    d = _design(sc)
    out = _live(sc, d, r.seq, r.nocache, r.fmt)
    out["revision"] = sc.session.status()["revision"]
    st = _st(sc)
    with st.lock:
        out["engine_ms_worst"] = max(st.engine_ms) if st.engine_ms else None
    return out


def scene_route(sc: Any, body: dict) -> dict:
    d = _design(sc)
    return _scene(sc, d, "full")


def palette_route(sc: Any, body: dict) -> dict:
    from ..design import edit
    r = _parse(PaletteReq, body)
    return {"buttons": edit.palette(_design(sc, required=False), r.selected)}


def copy_route(sc: Any, body: dict) -> dict:
    from ..design import edit
    r = _parse(CopyReq, body)
    return {"items": edit.copy_items(_design(sc), r.ids)}


def _library(sc: Any):
    from . import t10
    return t10.state(sc).library, t10._project_motor(sc)


def ork_motor_configs(design: dict, lib: Any, project_motor: Any = None) -> tuple[dict | None, list[str]]:
    """Motor configurations (modules.motor_library inputs) from an imported .ork's configurations: each mount named
    by the component that holds it; motors found in the library are embedded, the rest left out and warned."""
    from . import t10
    warns: list[str] = []
    motors: dict[str, dict] = {}
    confs = []
    for cfg in design.get("configurations") or []:
        mounts = []
        for mid, m in (cfg.get("mounts") or {}).items():
            key = m.get("library_key")
            if not key:
                continue
            try:
                rec = lib.get(key, project_motor)
            except Exception:  # noqa: BLE001
                continue
            mk = re.sub(r"[^A-Za-z0-9_.:-]", "_", key)[:80]
            motors[mk] = t10._embed(rec)
            delay = m.get("delay")
            ej = "plugged" if delay == "plugged" else (float(delay) if isinstance(delay, (int, float)) and 0 <= delay <= 60 else None)
            mounts.append({"motor": mk, "count": 1, "ejection_delay": ej,
                           "ignition_delay_s": 0.0, "name": mid})
        if mounts:
            cid = re.sub(r"[^A-Za-z0-9_.:-]", "_", str(cfg.get("id") or f"c{len(confs) + 1}"))[:80]
            confs.append({"id": cid, "name": (cfg.get("name") or "")[:80], "stages": [{"name": "Stage 1", "mounts": mounts}],
                          "default": bool(cfg.get("default"))})
    if not confs:
        return None, warns
    active = next((c["id"] for c in confs if c.pop("default", False)), confs[0]["id"])
    for c in confs:
        c.pop("default", None)
    return {"motors": motors, "configurations": confs, "active": active}, warns


def import_route(sc: Any, body: dict) -> dict:
    from ..design import mounts, ork
    r = _parse(ImportReq, body)
    try:
        data = base64.b64decode(r.base64, validate=True)
    except (binascii.Error, ValueError):
        raise RouteError("BAD_FILE", f"{r.name[:60]}: not valid Base64", field="base64") from None
    if len(data) > ORK_MAX_BYTES:
        raise RouteError("FILE_TOO_LARGE", f"{r.name[:60]} is larger than {ORK_MAX_BYTES // 1000} kB", "large .ork files carry decal images",
                         "remove the decals in the program that wrote it, or import a copy without them", status=413, field="base64")
    lib, pm = _library(sc)
    try:
        d = ork.import_ork(data, r.name, mounts.library_lookup(lib))
    except ork.OrkError as exc:
        raise _err(exc, 422) from None
    changes = {"design": {k: d[k] for k in ("schema", "rocket", "configurations", "source", "warnings", "counts", "unresolved_motors") if k in d}}
    ml, warns = ork_motor_configs(d, lib, pm)
    if ml is not None:
        from ..motors.module import MotorLibraryInputs
        changes["motor_library"] = MotorLibraryInputs.model_validate(ml).model_dump(mode="json")
    sc.session.set_many(changes)
    out = state(sc)
    out["import"] = {"warnings": d.get("warnings", []) + warns, "counts": d.get("counts"), "unresolved_motors": d.get("unresolved_motors"),
                     "configurations": len((ml or {}).get("configurations") or [])}
    return out


def motor_route(sc: Any, body: dict) -> dict:
    """CERT-07 path: a library motor into a mount of the rocket (the mount is named by the component id)."""
    from . import t10
    from ..design import model
    from ..motors.module import PROJECT_SOLID, MotorLibraryInputs
    r = _parse(MotorReq, body)
    d = _design(sc)
    comp = model.find(d, r.mount_id)
    if comp is None or comp.get("motor_mount") is None:
        raise RouteError("NOT_A_MOUNT", "that component holds no motor", "motors go in a motor mount",
                         "tick 'Motor mount' on an inner tube or body tube first", "mount_id", status=422)
    lib, pm = _library(sc)
    try:
        rec = lib.get(r.key, pm)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc, 404) from None
    ml = sc.session.inputs_of("motor_library") or {}
    ml.setdefault("motors", {})
    ml.setdefault("configurations", [])
    if not ml["configurations"]:
        ml["configurations"].append({"id": "default", "name": "Default", "stages": [{"name": "Stage 1", "mounts": []}]})
        ml["active"] = "default"
    cid = r.configuration or ml.get("active") or ml["configurations"][0]["id"]
    conf = next((c for c in ml["configurations"] if c["id"] == cid), None)
    if conf is None:
        raise RouteError("NO_CONFIGURATION", f"no configuration {cid[:40]!r}", field="configuration", status=404)
    mk = PROJECT_SOLID if rec.get("origin") == "project" else re.sub(r"[^A-Za-z0-9_.:-]", "_", r.key)[:80]
    if mk != PROJECT_SOLID:
        ml["motors"][mk] = t10._embed(rec)
    info = rec.get("delay_info") or {}
    delay = info["seconds"][len(info["seconds"]) // 2] if info.get("seconds") else ("plugged" if info.get("plugged") else None)
    from ..design.massprops import cluster_count
    count = cluster_count(comp) if comp["type"] == "inner_tube" else 1
    entry = {"motor": mk, "count": max(1, count), "ejection_delay": delay, "ignition_delay_s": 0.0, "name": r.mount_id}
    for s in conf["stages"]:
        for i, m in enumerate(s["mounts"]):
            if m.get("name") == r.mount_id or (not m.get("name") and len(s["mounts"]) == 1):
                s["mounts"][i] = entry
                break
        else:
            continue
        break
    else:
        conf["stages"][0]["mounts"].append(entry)
    used = {m["motor"] for c in ml["configurations"] for s in c["stages"] for m in s["mounts"]}
    ml["motors"] = {k: v for k, v in ml["motors"].items() if k in used}
    try:
        clean = MotorLibraryInputs.model_validate(ml).model_dump(mode="json")
    except ValidationError as exc:
        raise RouteError("BAD_CONFIGURATION", str(exc.errors()[0].get("msg")), field="configuration", status=422) from None
    sc.session.set_inputs("motor_library", inputs=clean)
    return state(sc)


def materials_route(sc: Any, body: dict) -> dict:
    from ..design import materials
    r = _parse(MaterialsReq, body)
    return {"materials": materials.search(r.text, r.kind)}


def presets_route(sc: Any, body: dict) -> dict:
    from ..design import presets
    r = _parse(PresetsReq, body)
    st = _st(sc)
    with st.lock:
        if getattr(st, "presets", None) is None:
            st.presets = presets.Presets()
    rows = st.presets.search(r.text, r.type, r.diameter_m)
    return {"presets": rows[:200], "count": len(rows)}


# ----------------------------------------------------------------------------- UX-RD8 fin import

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def _svg_points(text: str) -> list[list[float]]:
    """The first <path d>, <polygon> or <polyline> of an SVG as points (M, L, H, V, Z and lower case; curves refused)."""
    m = re.search(r"<(polygon|polyline)\b[^>]*\bpoints\s*=\s*[\"']([^\"']+)[\"']", text, re.I)
    if m:
        v = [float(x) for x in re.findall(_NUM, m.group(2))]
        return [[v[i], v[i + 1]] for i in range(0, len(v) - 1, 2)]
    m = re.search(r"<path\b[^>]*\bd\s*=\s*[\"']([^\"']+)[\"']", text, re.I)
    if not m:
        raise RouteError("NO_OUTLINE", "the SVG has no path, polygon or polyline", fix="export the fin outline as one path", field="text", status=422)
    toks = re.findall(r"[A-Za-z]|" + _NUM, m.group(1))
    pts: list[list[float]] = []
    x = y = 0.0
    cmd = "M"
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                continue
            if cmd not in "MLHVmlhv":
                raise RouteError("SVG_CURVE", f"the outline uses '{cmd}' (a curve)", "a fin outline is straight segments",
                                 "convert curves to line segments (flatten) before exporting", "text", status=422)
            continue
        if cmd in "MLml":
            dx, dy = float(toks[i]), float(toks[i + 1])
            i += 2
            x, y = (x + dx, y + dy) if cmd.islower() and pts else (dx, dy)
            if cmd in "Mm":
                cmd = "l" if cmd == "m" else "L"
        elif cmd in "Hh":
            v = float(t)
            i += 1
            x = x + v if cmd == "h" else v
        else:
            v = float(t)
            i += 1
            y = y + v if cmd == "v" else v
        pts.append([x, y])
    return pts


def fin_points(fmt: str, text: str, unit: str = "mm") -> list[list[float]]:
    """UX-RD8: freeform fin points (m, root on y = 0 from x = 0, outward +y) from CSV (x,y per line, optional header)
    or SVG (y down on the page: flipped). Repeated closing point removed."""
    f = LENGTH_UNITS[unit]
    if fmt == "csv":
        pts = []
        for line in text.splitlines():
            vals = re.findall(_NUM, line)
            if len(vals) >= 2 and not re.match(r"^\s*[A-Za-z]", line):
                pts.append([float(vals[0]), float(vals[1])])
    else:
        pts = [[p[0], -p[1]] for p in _svg_points(text)]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 3:
        raise RouteError("TOO_FEW_POINTS", f"{len(pts)} points found; a fin needs at least 3", fix="check the file has x, y pairs",
                         field="text", status=422)
    x0 = min(p[0] for p in pts)
    y0 = min(p[1] for p in pts)
    out = [[(p[0] - x0) * f, (p[1] - y0) * f] for p in pts]
    if not all(math.isfinite(v) for p in out for v in p):
        raise RouteError("BAD_VALUE", "the outline has a number that is not finite", field="text", status=422)
    return out


def fin_import_route(sc: Any, body: dict) -> dict:
    r = _parse(FinImportReq, body)
    pts = fin_points(r.format, r.text, r.unit)
    from ..design.fins import polygon
    try:
        pf = polygon(pts)
    except Exception as exc:  # noqa: BLE001
        raise RouteError("BAD_OUTLINE", f"the outline is not a simple polygon: {exc}", field="text", status=422) from None
    return {"points": pts, "root_chord_m": pf.root_chord, "span_m": pf.span, "area_m2": pf.area}


GET = {"/v1/design/state": state}
POST = {"/v1/design/new": new, "/v1/design/edit": do_edit, "/v1/design/live": live_route, "/v1/design/scene": scene_route,
        "/v1/design/palette": palette_route, "/v1/design/copy": copy_route, "/v1/design/import": import_route,
        "/v1/design/motor": motor_route, "/v1/design/materials": materials_route, "/v1/design/presets": presets_route,
        "/v1/design/fin_import": fin_import_route}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a /v1/design/ route; False when the path is not one."""
    if not path.startswith("/v1/design/"):
        return False
    sc = handler.sc
    if path in GET:
        if method != "GET":
            handler._err(405, "METHOD", f"use GET on {path}")
            return True
        handler._json(200, GET[path](sc))
        return True
    if path in POST:
        if method != "POST":
            handler._err(405, "METHOD", f"use POST on {path}")
            return True
        handler._json(200, POST[path](sc, handler._body()))
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
