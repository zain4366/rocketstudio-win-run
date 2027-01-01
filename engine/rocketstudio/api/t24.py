"""Sidecar side of T24's additions to the Rocket Designer (UI_SPEC 5.9; UX-RD4; DES-07, DES-08, DES-11, DES-13..16, STR-07; ADR-024). Numbers and
geometry come from rocketstudio.design; the page computes nothing but the picture on the screen.

Job kind
  design.vehicle  {target_m, options?, filters?, answers?}: motors with vehicles that reach an apogee (DES-11); its result holds proposals

Routes (SI; errors {code, message, why, fix, field}); every change of the project is one undo step
  POST /v1/design/scene3d          {have?: [mesh keys]}: the 3-D scene; a mesh the page holds is named, not sent again (UX-RD4)
  POST /v1/design/cluster          {id, cluster?, points?, scale?, rotation_rad?, radial_position_m?, radial_direction_rad?, coalesce?}: a motor
                                   cluster and its place; motor configurations follow the number of tubes (DES-07)
  POST /v1/design/cluster/places   {id}: where the tubes of an inner tube's cluster sit, and whether they touch or leave the body
  GET  /v1/design/build            budgets, margins, iterations, parts list, checklist and log, with what the project keeps for them
  POST /v1/design/build/set        {patch: {part: value | null}, coalesce?}: rocketstudio.design.build.PARTS
  POST /v1/design/build/record     {date, name?}: today's numbers as an iteration (DES-14)
  POST /v1/design/build/csv        {}: the parts list {filename, text} (DES-15)
  GET  /v1/design/aids             what the aids can work with: fin sets, defaults, the site's rail
  POST /v1/design/aids/fins        {target_cal, fin_id?, way?}: a preview with the edit commands that make it (DES-11)
  POST /v1/design/aids/layout      {motor_key, options?}: a vehicle around a motor, as a proposal
  POST /v1/design/aids/vehicle     as the job kind: 202 {job_id}
  POST /v1/design/aids/apply       {proposal}: the rocket and its motor
  GET  /v1/design/drawings         the drawings this rocket has (STR-07)
  POST /v1/design/drawings/preview {id}: {svg}
  POST /v1/design/export           {format, ids?, units?, nose_up?, paper?, kinds?, drawings?, parts_list?, save?}: {filename, text | base64, notes,
                                   report?}; with `save` the file goes into the exports folder and {path, bytes} stand in for its contents,
                                   because a mesh file can be larger than a request may be
  POST /v1/design/import           {name, base64}: RockSim and RASAero files; other names go on to T13's import (DES-13)"""

from __future__ import annotations

import base64
import binascii
import collections
import copy
import math
import re
import threading
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .t14 import _clean, _limits, _parse
from .ui_routes import RouteError, export_save

PROPOSALS_KEPT = 12
MESH_KEYS_MAX = 5000
FORMATS = ("obj", "stl", "stl_part", "stl_zip", "svg", "dxf", "pdf", "rkt", "cdx1", "ork")


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Scene3dReq(_M):
    have: list[str] = Field(default_factory=list, max_length=MESH_KEYS_MAX)


class ClusterReq(_M):
    id: str = Field(min_length=1, max_length=80)
    cluster: str | None = Field(None, max_length=20)
    points: list[list[float]] | None = Field(None, min_length=1, max_length=19)
    scale: float | None = Field(None, ge=0.1, le=20)
    rotation_rad: float | None = Field(None, ge=-100, le=100)
    radial_position_m: float | None = Field(None, ge=0, le=5)
    radial_direction_rad: float | None = Field(None, ge=-100, le=100)
    coalesce: str | None = Field(None, max_length=120)


class SetReq(_M):
    patch: dict[str, Any] = Field(min_length=1, max_length=20)
    coalesce: str | None = Field(None, max_length=120)


class RecordReq(_M):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    name: str = Field("", max_length=120)


class FinsReq(_M):
    target_cal: float
    fin_id: str | None = Field(None, max_length=80)
    way: Literal["span", "size"] = "span"


class LayoutReq(_M):
    motor_key: str = Field(min_length=1, max_length=200)
    options: dict[str, Any] = Field(default_factory=dict, max_length=20)


class VehicleReq(_M):
    target_m: float
    options: dict[str, Any] = Field(default_factory=dict, max_length=20)
    filters: dict[str, Any] = Field(default_factory=dict, max_length=20)
    answers: int = Field(3, ge=1, le=6)


class ApplyReq(_M):
    proposal: str = Field(min_length=1, max_length=80)


class PreviewReq(_M):
    id: str = Field(min_length=1, max_length=120)


class ExportReq(_M):
    format: Literal["obj", "stl", "stl_part", "stl_zip", "svg", "dxf", "pdf", "rkt", "cdx1", "ork"]
    ids: list[str] | None = Field(None, min_length=1, max_length=2000)                   # parts, for the mesh formats
    units: Literal["mm", "cm", "m", "in"] = "mm"
    nose_up: bool = False
    paper: Literal["A4", "Letter"] = "A4"
    kinds: list[str] | None = Field(None, min_length=1, max_length=10)
    drawings: list[str] | None = Field(None, min_length=1, max_length=500)
    parts_list: bool = False
    save: bool = False


class ImportReq(_M):
    name: str = Field("rocket.rkt", max_length=200)
    base64: str = Field(min_length=4)


# ----------------------------------------------------------------------------- per-session state

class _State:
    """The last proposals of the aids: a page applies one by its id, so a big design does not travel twice."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proposals: collections.OrderedDict[str, dict] = collections.OrderedDict()

    def keep(self, p: dict) -> str:
        pid = uuid.uuid4().hex
        with self.lock:
            self.proposals[pid] = p
            while len(self.proposals) > PROPOSALS_KEPT:
                self.proposals.popitem(last=False)
        return pid


def _st(sc: Any) -> _State:
    st = getattr(sc, "_t24", None)
    if st is None:
        with sc._lock:
            st = getattr(sc, "_t24", None)
            if st is None:
                st = sc._t24 = _State()
    return st


def _err(exc: Any, status: int = 422) -> RouteError:
    d = exc.as_dict()
    return RouteError(d["code"], d["message"], d.get("why", ""), d.get("fix", ""), d.get("field", ""), status=status)


def _launch(sc: Any) -> dict:
    """The site's rail and height; the live strip's launch (design.live.LAUNCH) when the project has no launch site."""
    from ..design.live import LAUNCH
    from ..flight import environment
    raw = sc.session.inputs_of("environment")
    if not raw:
        return dict(LAUNCH)
    try:
        e = environment.resolve(raw)
    except ValidationError:
        return dict(LAUNCH)
    return {"rail_length_m": e["rail"]["length_m"], "inclination_deg": e["rail"]["inclination_deg"], "heading_deg": e["rail"]["heading_deg"], "elevation_m": e["site"]["elevation_m"] or 0.0}


# ----------------------------------------------------------------------------- 3-D

def scene3d(sc: Any, body: dict) -> dict:
    from ..design import mounts
    from ..design import scene3d as s3
    from . import t13
    r = _parse(Scene3dReq, body)
    d = t13._design(sc)
    ml = t13._ml_values(sc)
    motors = mounts.link(d, ml)["motors"] if ml else {}
    out = s3.build(d, motors or None, set(r.have))
    out["revision"] = sc.session.status()["revision"]
    return _clean(out)


# ----------------------------------------------------------------------------- clusters

def cluster(sc: Any, body: dict) -> dict:
    """DES-07: the edits of one cluster; every motor configuration lights as many motors as the mount then has tubes."""
    from ..design import edit, massprops, model
    from . import t13
    r = _parse(ClusterReq, body)
    d = t13._design(sc)
    c = model.find(d, r.id)
    if c is None or c["type"] != "inner_tube":
        raise RouteError("NOT_AN_INNER_TUBE", "choose an inner tube", "motor clusters are made of inner tubes", "", "id", status=422)
    before = massprops.cluster_count(c)
    cmds = [{"op": "set", "ids": [r.id], "path": path, "value": v} for path, v in
            (("cluster", r.cluster), ("cluster_points", r.points), ("cluster_scale", r.scale), ("cluster_rotation_rad", r.rotation_rad), ("radial_position_m", r.radial_position_m),
             ("radial_direction_rad", r.radial_direction_rad)) if v is not None]
    if not cmds:
        raise RouteError("BAD_REQUEST", "nothing to change", field="cluster", status=422)
    try:
        new, _ = edit.apply_all(d, cmds)
    except edit.EditError as exc:
        raise _err(exc) from None
    changes = {"design": t13._stored(new)}
    n = massprops.cluster_count(model.find(new, r.id))
    ml = copy.deepcopy(sc.session.inputs_of("motor_library") or {})
    touched = 0
    if n != before:
        for conf in ml.get("configurations") or []:
            for s in conf.get("stages") or []:
                for m in s.get("mounts") or []:
                    if m.get("name") == r.id and int(m.get("count") or 1) != n:
                        m["count"] = n
                        touched += 1
        if touched:
            changes["motor_library"] = ml
    st = sc.session.set_many(changes, r.coalesce)
    return _clean({"revision": st["revision"], "undo": st["undo"], "redo": st["redo"], "design": t13._stored(new), "motors": n, "configurations_changed": touched})


def cluster_places(sc: Any, body: dict) -> dict:
    """The tubes' centres [y, z] from the middle of the cluster (seen from behind: right, up), the cluster's middle from the body's axis."""
    from ..design import massprops, model
    from . import t13
    r = _parse(PreviewReq, body)
    rocket = model.clone(t13._design(sc)["rocket"])
    massprops.resolve_auto(rocket)
    c, parent = next(((c, p) for c, p in model.walk(rocket) if c["id"] == r.id), (None, None))
    if c is None or c["type"] != "inner_tube":
        raise RouteError("NOT_AN_INNER_TUBE", "choose an inner tube", "motor clusters are made of inner tubes", "", "id", status=422)
    ro, ri = c["outer_radius_m"], massprops.inner_radius(parent) if parent["type"] in ("body_tube", "inner_tube", "tube_coupler", "nose_cone", "transition") else 0.0
    pts = massprops.cluster_offsets(c.get("cluster") or "single", ro, c["cluster_scale"], c["cluster_rotation_rad"], c.get("cluster_points"))
    mid = [c["radial_position_m"] * math.cos(c["radial_direction_rad"]), c["radial_position_m"] * math.sin(c["radial_direction_rad"])]
    near = min((math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1:]), default=math.inf)
    far = max(math.hypot(y + mid[0], z + mid[1]) for y, z in pts) + ro
    return _clean({"offsets": [list(p) for p in pts], "center": mid, "tube_radius_m": ro, "inner_radius_m": ri, "overlap": near < 2 * ro * (1 - 1e-6), "outside": ri > 0 and far > ri * (1 + 1e-6)})


# ----------------------------------------------------------------------------- budgets, parts, checklist, log

def _engine(sc: Any) -> dict | None:
    """LIQ-16 (T26): the solved liquid engine, for the mass budget."""
    r = sc.session.module("liquid").get("result") or {}
    return r.get("values") if r.get("status") == "solved" else None


def build_state(sc: Any) -> dict:
    from ..design import build as B
    from . import t13
    d = t13._design(sc)
    stored = sc.session.build()
    _, lim = _limits(sc)
    out = B.state(d, t13._ml_values(sc), stored, lim, _launch(sc), _engine(sc))
    out["revision"] = sc.session.status()["revision"]
    out["subsystem_of"] = B.assigned(d, stored)
    return _clean(out)


def build_set(sc: Any, body: dict) -> dict:
    from ..design import build as B
    from . import t13
    r = _parse(SetReq, body)
    d = t13._design(sc)
    try:
        new = B.merged(sc.session.build(), r.patch, d)
    except B.BuildError as exc:
        raise _err(exc) from None
    sc.session.set_build(new, r.coalesce)
    return build_state(sc)


def build_record(sc: Any, body: dict) -> dict:
    from ..design import build as B
    from . import t13
    r = _parse(RecordReq, body)
    d = t13._design(sc)
    old = sc.session.build()
    _, lim = _limits(sc)
    it = B.record(d, t13._ml_values(sc), old, lim, _launch(sc), r.date, r.name, _engine(sc))
    try:
        new = B.merged(old, {"iterations": [*(old.get("iterations") or []), it]}, d)
    except B.BuildError as exc:
        raise _err(exc) from None
    sc.session.set_build(new)
    return build_state(sc)


def build_csv(sc: Any, body: dict) -> dict:
    from ..design import build as B
    from . import t13
    d = t13._design(sc)
    pl = B.parts_list(d, t13._ml_values(sc), sc.session.build())
    return {"filename": f"{B.file_stem(d['rocket']['name'])} parts list.csv", "text": "\ufeff" + B.to_csv(pl)}


# ----------------------------------------------------------------------------- design aids

def aids_state(sc: Any) -> dict:
    from ..design import aids, model
    from . import t13
    d = t13._design(sc, required=False)
    _, lim = _limits(sc)
    o = aids.options(_aid_options(sc, {}), lim)
    called = model.labels(d["rocket"]) if d else {}
    fins = [{"id": c["id"], "name": called[c["id"]], "count": c["fin_count"], "locked": bool(c.get("locked"))} for c in aids.fin_sets(d)] if d else []
    return _clean({"has_design": d is not None, "fins": fins, "options": o, "diameters_m": sorted({t[0] / 1000 for t in (*aids.PAPER, *aids.GLASS)}), "limits": lim["stability"]})


def aid_fins(sc: Any, body: dict) -> dict:
    from ..design import aids
    from . import t13
    r = _parse(FinsReq, body)
    d = t13._design(sc)
    try:
        a = aids.fins(d, t13._ml_values(sc), r.target_cal, r.fin_id, r.way)
    except aids.AidError as exc:
        raise _err(exc) from None
    return _clean({k: a[k] for k in ("commands", "fin", "scale", "way", "before", "after", "motors", "target_cal")})


def _aid_options(sc: Any, given: dict) -> dict:
    """What the page gave, over the site's rail."""
    site = _launch(sc)
    o = {"elevation_m": site["elevation_m"], "inclination_deg": max(site["inclination_deg"], 60.0), "heading_deg": site["heading_deg"] % 360.0}
    if sc.session.inputs_of("environment"):
        o["rail_length_m"] = max(site["rail_length_m"], 0.3)
    return {**o, **given}


def _propose(sc: Any, x: dict) -> dict:
    return {"proposal": _st(sc).keep({k: x[k] for k in ("design", "mount_id", "motor_key")}), "summary": x["summary"]}


def aid_layout(sc: Any, body: dict) -> dict:
    from ..design import aids
    from ..motors.library import LibraryError
    from . import t13
    r = _parse(LayoutReq, body)
    lib, pm = t13._library(sc)
    _, lim = _limits(sc)
    try:
        x = aids.layout(lib.get(r.motor_key, pm), _aid_options(sc, r.options), lim)
    except LibraryError as exc:
        raise _err(exc, 404) from None
    except aids.AidError as exc:
        raise _err(exc) from None
    return _clean(_propose(sc, x))


def aid_vehicle(sc: Any, body: dict) -> dict:
    return {"job_id": sc.submit_job("design.vehicle", body), "kind": "design.vehicle"}


def job_kinds(sc: Any) -> dict:
    def check(params: dict) -> dict:
        from ..design import aids
        r = _parse(VehicleReq, params)
        _, lim = _limits(sc)
        try:
            aids.options(r.options, lim)
        except aids.AidError as exc:
            raise _err(exc) from None
        return {"target_m": r.target_m, "options": r.options, "filters": r.filters, "answers": r.answers}

    def run(ctx: Any, target_m: float, options: dict, filters: dict, answers: int) -> dict:
        from ..design import aids
        from ..motors import library
        from . import t13
        lib, pm = t13._library(sc)
        fav = lib.favourites()
        try:
            recs = [m for m in lib.records(pm) if library._match(m, filters, fav)]
        except (TypeError, ValueError):
            raise RouteError("BAD_FILTER", "the motor filter is not valid", field="filters", status=422) from None
        _, lim = _limits(sc)

        def stopped() -> bool:
            ctx.check_cancelled()
            return False
        try:
            a = aids.vehicle(recs, target_m, _aid_options(sc, options), lim, answers, ctx.progress, stopped)
        except aids.AidError as exc:
            raise _err(exc) from None
        return _clean({"answers": [_propose(sc, x) for x in a["answers"]], "tried": a["tried"], "motors": a["motors"], "target_m": target_m})
    return {"design.vehicle": (check, run)}


def aid_apply(sc: Any, body: dict) -> dict:
    """The proposed rocket with its motor in the mount, in place of the project's: one undo step brings the old one back."""
    from ..motors.library import LibraryError
    from ..motors import own
    from ..motors.module import MotorLibraryInputs
    from . import t10, t13
    r = _parse(ApplyReq, body)
    st = _st(sc)
    with st.lock:
        p = copy.deepcopy(st.proposals.get(r.proposal))
    if p is None:
        raise RouteError("NO_PROPOSAL", "that proposal is no longer kept", "only the latest are", "work it out again", "proposal", status=404)
    lib, pm = t13._library(sc)
    try:
        rec = lib.get(p["motor_key"], pm)
    except LibraryError as exc:
        raise _err(exc, 404) from None
    mk = own.key_of(rec, re.sub(r"[^A-Za-z0-9_.:-]", "_", p["motor_key"])[:80])
    info = rec.get("delay_info") or {}
    delay = info["seconds"][len(info["seconds"]) // 2] if info.get("seconds") else ("plugged" if info.get("plugged") else None)
    ml = {"motors": {} if mk in own.MODULE_OF else {mk: t10._embed(rec)}, "active": "default",
          "configurations": [{"id": "default", "name": "Default", "stages": [{"name": "Stage 1", "mounts": [{"motor": mk, "count": 1, "ejection_delay": delay, "ignition_delay_s": 0.0, "name": p["mount_id"]}]}]}]}
    sc.session.set_many({"design": t13._stored(p["design"]), "motor_library": MotorLibraryInputs.model_validate(ml).model_dump(mode="json")})
    return t13.state(sc)


# ----------------------------------------------------------------------------- drawings, exports, imports

def drawings_state(sc: Any) -> dict:
    from ..design import drawfiles, drawings, model
    from . import t13
    d = t13._design(sc)
    called = model.labels(d["rocket"])
    ds = drawings.build(d)
    return _clean({"drawings": [drawings.summary(x) for x in ds], "kinds": [{"id": k, "title": drawings.TITLES[k]} for k in drawings.KINDS if any(x["kind"] == k for x in ds)],
                   "papers": list(drawfiles.PAPERS), "parts": [{"id": p.id, "name": called.get(p.id, p.name), "type": p.type} for p in _mesh_parts(d)]})


def _mesh_parts(d: dict) -> list:
    from ..design import mesh
    return [p for p in mesh.parts(d, "view") if p.shells]


def drawing_preview(sc: Any, body: dict) -> dict:
    from ..design import drawfiles, drawings
    from . import t13
    r = _parse(PreviewReq, body)
    ds = drawings.build(t13._design(sc), ids=[r.id])
    if not ds:
        raise RouteError("NO_DRAWING", "this rocket has no such drawing", "the part may have changed", "choose another", "id", status=404)
    return {**drawings.summary(ds[0]), "svg": drawfiles.svg(ds[0], screen=True)}


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def export(sc: Any, body: dict) -> dict:
    """DES-13, STR-07: one file, returned or saved in the exports folder."""
    r = _parse(ExportReq, body)
    x = _file(sc, r)
    if r.save:
        x.update(export_save(sc.export_dir, x))
        x.pop("text", None)
        x.pop("base64", None)
    return x


def _file(sc: Any, r: ExportReq) -> dict:
    from ..design import build as B
    from ..design import drawfiles, drawings, interchange, meshfiles, mounts, ork_write, rasaero, rocksim
    from . import t13
    d = t13._design(sc)
    ml = t13._ml_values(sc)
    stem = B.file_stem(d["rocket"]["name"])
    f = r.format
    try:
        if f == "obj":
            x = meshfiles.obj(d, r.ids, r.units, r.nose_up)
            return {"filename": f"{stem}.obj", "text": x["text"], "notes": x["notes"], "triangles": x["triangles"], "objects": x["objects"]}
        if f == "stl":
            x = meshfiles.stl_rocket(d, r.ids)
            return _clean({"filename": f"{stem}.stl", "base64": _b64(x["data"]), "notes": x["notes"], "triangles": x["triangles"], "size_mm": x["size_mm"]})
        if f == "stl_part":
            if not r.ids or len(r.ids) != 1:
                raise RouteError("BAD_REQUEST", "choose one part", field="ids", status=422)
            x = meshfiles.stl_part(d, r.ids[0])
            return _clean({"filename": f"{stem} {B.file_stem(x['name'])}.stl", "base64": _b64(x["data"]), "notes": x["notes"], "triangles": x["triangles"], "size_mm": x["size_mm"], "count": x["count"]})
        if f == "stl_zip":
            x = meshfiles.stl_zip(d)
            return {"filename": f"{stem} parts.zip", "base64": _b64(x["data"]), "notes": x["notes"], "files": x["files"]}
        if f in ("rkt", "cdx1", "ork"):
            x = ork_write.write_project(d, ml) if f == "ork" else rocksim.write(d) if f == "rkt" else rasaero.write(d, (mounts.link(d, ml)["motors"] if ml else None) or None)
            return {"filename": f"{stem}.{'CDX1' if f == 'cdx1' else f}", "base64": _b64(x["data"]), "notes": [], "report": [{"text": ln["text"], "parts": ln["parts"]} for ln in x["report"]]}
        ds = drawings.build(d, tuple(r.kinds) if r.kinds else None, r.drawings)
        one = f" {B.file_stem(ds[0]['title'])}" if len(ds) == 1 else ""
        if f == "svg":
            if len(ds) != 1:
                raise RouteError("BAD_REQUEST", "choose one drawing for an SVG file", field="drawings", status=422)
            return {"filename": f"{stem}{one}.svg", "text": drawfiles.svg(ds[0]), "notes": ds[0]["notes"]}
        if f == "dxf":
            return {"filename": f"{stem}{one or ' drawings'}.dxf", "text": drawfiles.dxf(ds, stem), "notes": []}
        data = drawfiles.pdf(ds, r.paper, d["rocket"]["name"], B.parts_list(d, ml, sc.session.build()) if r.parts_list else None)
        return {"filename": f"{stem}{one or ' templates'} {r.paper}.pdf", "base64": _b64(data), "notes": []}
    except (interchange.ExchangeError, meshfiles.MeshFileError, drawings.DrawingError) as exc:
        raise _err(exc) from None


def import_file(sc: Any, body: dict) -> dict:
    from ..design import interchange, rasaero, rocksim
    from . import t13
    r = _parse(ImportReq, body)
    try:
        data = base64.b64decode(r.base64, validate=True)
    except (binascii.Error, ValueError):
        raise RouteError("BAD_FILE", f"{r.name[:60]}: not valid Base64", field="base64") from None
    try:
        d = (rocksim if r.name.lower().endswith(".rkt") else rasaero).read(data, r.name)
    except interchange.ExchangeError as exc:
        raise _err(exc) from None
    sc.session.set_many({"design": {k: d[k] for k in ("schema", "rocket", "configurations", "source", "warnings", "counts", "unresolved_motors") if k in d}})
    out = t13.state(sc)
    out["import"] = {"warnings": d["warnings"], "counts": d["counts"], "unresolved_motors": [], "configurations": 0}
    return out


# ----------------------------------------------------------------------------- dispatch

GET = {"/v1/design/build": build_state, "/v1/design/aids": aids_state, "/v1/design/drawings": drawings_state}
POST = {"/v1/design/scene3d": scene3d, "/v1/design/cluster": cluster, "/v1/design/cluster/places": cluster_places, "/v1/design/build/set": build_set, "/v1/design/build/record": build_record, "/v1/design/build/csv": build_csv,
        "/v1/design/aids/fins": aid_fins, "/v1/design/aids/layout": aid_layout, "/v1/design/aids/vehicle": aid_vehicle, "/v1/design/aids/apply": aid_apply,
        "/v1/design/drawings/preview": drawing_preview, "/v1/design/export": export}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer one of the routes above; False when the path is not one of them (then T13's design routes answer)."""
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
            handler._json(202 if path.endswith("/vehicle") else 200, POST[path](handler.sc, handler._body()))
        return True
    if path == "/v1/design/import" and method == "POST":
        body = handler._body()
        if str(body.get("name") or "").lower().endswith((".rkt", ".cdx1")):
            handler._json(200, import_file(handler.sc, body))
            return True
        from . import t13
        handler._json(200, t13.import_route(handler.sc, body))
        return True
    return False
