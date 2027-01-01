"""UX-RD1, UX-RD2, UX-RD8, UX-X4, UX-X6 (T13): design edits as commands over immutable snapshots.

`apply(design, cmd)` returns (new_design, info) and never changes `design`: the sidecar session keeps the
previous snapshot for undo (100 steps, PLAN 8.12) and a drag sends many commands with one coalesce key, which
the session folds into one undo step (ADR-013 decision 1). A refused command raises EditError with what, why and
how to fix it, and the design is unchanged.

Commands (dicts, "op" first):
  add        {type, parent?, index?, fields?, variant?}   new component; sized to fit its neighbours
  delete     {ids}                                        remove (and their children)
  move       {ids, parent, index?}                        to another parent (drag in the tree)
  reorder    {id, index} | {id, delta}                    within its parent
  duplicate  {ids}                                        copies with new ids, placed after each original
  paste      {items, parent?, index?}                     components copied earlier (new ids)
  set        {ids, path, value}                           one field ("length_m", "position.offset", "points",
                                                          "overrides.mass_kg", "name", ...); several ids = a
                                                          shared edit on a multi-selection
  hide       {ids, value}                                 eye icon (views only)
  lock       {ids, value}                                 lock icon (refuses edits until unlocked)
  quick      {fields}                                     DES-10 quick mode {enabled, mass_kg, diameter_m, cd}
  preset     {id, preset}                                 apply a parts-database preset's fields (CERT-06)

`palette(design, selected)` (UX-RD2) lists every button of the Add palette with where it would go, or why it is
disabled ("add a body tube first").
"""

from __future__ import annotations

import copy
import math
from typing import Any

from . import model
from .model import ASSEMBLY_TYPES, BODY_TYPES, FIN_TYPES, PACKED_TYPES, PARENTS, DesignError

UNDO_KINDS = ("add", "delete", "move", "reorder", "duplicate", "paste", "set", "hide", "lock", "quick", "preset")
MAX_COMPONENTS = 2000
QUICK_KEYS = ("enabled", "mass_kg", "diameter_m", "cd")


class EditError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


LABELS = {"nose_cone": "Nose cone", "body_tube": "Body tube", "transition": "Transition", "tail_cone": "Tail cone",
          "inner_tube": "Inner tube", "tube_coupler": "Coupler", "centering_ring": "Centering ring", "bulkhead": "Bulkhead",
          "engine_block": "Engine block", "mass_component": "Mass", "trapezoid_fins": "Trapezoidal fins",
          "elliptical_fins": "Elliptical fins", "freeform_fins": "Freeform fins", "tube_fins": "Tube fins", "parachute": "Parachute",
          "streamer": "Streamer", "shock_cord": "Shock cord", "launch_lug": "Launch lug", "rail_button": "Rail button",
          "add_on": "Add-on part",
          "pod_set": "Pod", "booster": "Booster", "stage": "Stage", "rocket": "Rocket"}

# UX-RD2 groups, in UI_SPEC order; "tail_cone" is a transition that narrows aft
PALETTE = (("Body", ("nose_cone", "body_tube", "transition", "tail_cone")),
           ("Internal", ("inner_tube", "tube_coupler", "centering_ring", "bulkhead", "engine_block", "mass_component")),
           ("Fins", ("trapezoid_fins", "elliptical_fins", "freeform_fins", "tube_fins")),
           ("Recovery", ("parachute", "streamer", "shock_cord")),
           ("Other", ("launch_lug", "rail_button", "add_on", "pod_set", "booster", "stage")))


# ----------------------------------------------------------------------------- tree helpers

def _index(rocket: dict) -> dict[str, tuple[dict, dict | None]]:
    return {c["id"]: (c, p) for c, p in model.walk(rocket)}


def _get(idx: dict, cid: Any, what: str = "component") -> tuple[dict, dict | None]:
    if not isinstance(cid, str) or cid not in idx:
        raise EditError("NOT_FOUND", f"no {what} with id {str(cid)[:40]!r}", "it may have been deleted", "select it again", "id")
    return idx[cid]


def _ids(cmd: dict) -> list[str]:
    ids = cmd.get("ids")
    if ids is None and cmd.get("id") is not None:
        ids = [cmd["id"]]
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise EditError("BAD_COMMAND", "the command needs 'ids' (a non-empty list of component ids)", field="ids")
    return list(dict.fromkeys(ids))


def _label(c: dict) -> str:
    return f"{LABELS.get(c['type'], c['type'])} '{c.get('name') or c['type']}'"


def _locked_in(c: dict) -> dict | None:
    for d, _ in model.walk(c):
        if d.get("locked"):
            return d
    return None


def _check_unlocked(c: dict, action: str, subtree: bool = False) -> None:
    hit = _locked_in(c) if subtree else (c if c.get("locked") else None)
    if hit is not None:
        raise EditError("LOCKED", f"{_label(hit)} is locked", f"locked parts cannot be {action}",
                        "unlock it first (lock icon in the tree)", "locked")


def _allowed_parents(t: str) -> tuple[str, ...]:
    return PARENTS.get(t, ("rocket",) if t == "stage" else ())


def _can_hold(parent: dict, t: str) -> bool:
    return parent["type"] in _allowed_parents(t)


def _where(t: str) -> str:
    names = [LABELS.get(p, p).lower() for p in _allowed_parents(t)]
    return "a " + (", ".join(names[:-1]) + " or " + names[-1] if len(names) > 1 else (names[0] if names else "nothing"))


def _new_ids(c: dict) -> dict:
    c = copy.deepcopy(c)
    for d, _ in model.walk(c):
        d["id"] = model.new_id()
    return c


def _count(rocket: dict) -> int:
    return sum(1 for _ in model.walk(rocket))


def _finish(design: dict, rocket: dict) -> dict:
    """Normalise the edited tree (checks every field) and keep the rest of the design."""
    if _count(rocket) > MAX_COMPONENTS:
        raise EditError("TOO_MANY", f"a rocket of more than {MAX_COMPONENTS} components", "the views and the live numbers are "
                        "sized for that", "split the design")
    try:
        r = model.normalize(rocket)
    except DesignError as exc:
        raise EditError(exc.code, exc.message, "the edit would make the design invalid", exc.fix or "undo it or change the value",
                        exc.as_dict()["field"]) from None
    out = {k: copy.deepcopy(v) for k, v in design.items() if k != "rocket"}
    out["rocket"] = r
    return out


# ----------------------------------------------------------------------------- sizing new parts

def _body_radius_near(stage: dict, index: int) -> float:
    """The outer radius a new body part at `index` of `stage` should match (the neighbour's, else 25 mm)."""
    from .massprops import aft_radius, fore_radius
    bodies = [c for c in stage["children"] if c["type"] in BODY_TYPES]
    before = [c for c in stage["children"][:index] if c["type"] in BODY_TYPES]
    if before:
        return aft_radius(before[-1]) or fore_radius(before[-1]) or 0.0125
    if bodies:
        return fore_radius(bodies[0]) or aft_radius(bodies[0]) or 0.0125
    return 0.0125


def _sized(t: str, variant: str | None, parent: dict, index: int, rocket: dict, r_given: float | None = None) -> dict:
    """Fields of a new component sized to its place (industry practice: a new part fits what it joins)."""
    f: dict[str, Any] = {}
    if t in BODY_TYPES:
        r = r_given if r_given else _body_radius_near(parent, index)
        if t == "nose_cone":
            f = {"aft_radius_m": r, "length_m": round(r * 5, 6), "aft_shoulder": {"radius": max(r - 0.0005, 0.0), "length": r * 2,
                                                                                     "thickness": 0.001, "capped": False}}
        elif t == "body_tube":
            f = {"outer_radius_m": r, "length_m": round(r * 12, 6), "thickness_m": max(round(r * 0.04, 6), 0.0005)}
        else:
            aft = r * (0.7 if variant == "tail_cone" else 1.0)
            fore = r
            if variant != "tail_cone":
                nxt = [c for c in parent["children"][index:] if c["type"] in BODY_TYPES]
                from .massprops import fore_radius
                aft = fore_radius(nxt[0]) if nxt else r * 0.8
            f = {"fore_radius_m": fore, "aft_radius_m": aft, "length_m": round(r * 2, 6), "shape": "conical"}
        return f
    from .massprops import inner_radius, outer_radius_at
    ro = outer_radius_at(parent) or 0.0125
    ri = inner_radius(parent) or ro * 0.95
    if t in ("trapezoid_fins", "elliptical_fins"):
        f = {"root_chord_m": round(ro * 4, 6), "span_m": round(ro * 2.4, 6), "thickness_m": max(round(ro * 0.08, 6), 0.0015)}
        if t == "trapezoid_fins":
            f.update(tip_chord_m=round(ro * 2, 6), sweep_m=round(ro * 2, 6))
    elif t == "freeform_fins":
        c, s = ro * 4, ro * 2.4
        f = {"points": [[0.0, 0.0], [c * 0.5, s], [c * 0.85, s], [c, 0.0]], "thickness_m": max(round(ro * 0.08, 6), 0.0015)}
    elif t == "tube_fins":
        f = {"outer_radius_m": round(ro * 0.5, 6), "length_m": round(ro * 3, 6)}
    elif t == "inner_tube":
        f = {"outer_radius_m": round(ri * 0.75, 6), "length_m": round(ro * 6, 6), "thickness_m": 0.0005,
             "motor_mount": copy.deepcopy(model.MOTOR_MOUNT)}
    elif t in ("tube_coupler", "centering_ring", "bulkhead", "engine_block"):
        f = {}
    elif t in ("parachute", "streamer", "shock_cord", "mass_component"):
        f = {"packed_length_m": round(ri * 2, 6), "packed_radius_m": round(ri * 0.9, 6)}
        if t == "parachute":
            f["diameter_m"] = round(ro * 30, 4)
    elif t == "launch_lug":
        f = {"outer_radius_m": round(max(ro * 0.12, 0.002), 6), "length_m": round(ro * 3, 6)}
    elif t == "add_on":                                   # a camera shroud in proportion to the tube
        h = round(max(ro * 0.3, 0.004), 6)
        f = {"height_m": h, "width_m": round(h * 1.5, 6), "length_m": round(h * 5, 6), "nose_length_m": round(h * 2, 6)}
    elif t in ("pod_set", "booster"):
        f = {}
    return f


def _default_name(t: str, variant: str | None, rocket: dict) -> str:
    base = LABELS.get(variant or t, t)
    n = sum(1 for c, _ in model.walk(rocket) if (c.get("name") or "").startswith(base))
    return base if n == 0 else f"{base} {n + 1}"


def _body_parent(idx: dict, rocket: dict, parent_id: str | None) -> tuple[dict, int]:
    """Where a body part goes: after the selected body part, at the end of the selected assembly, or at the end of
    the last stage."""
    if parent_id is None:
        stages = [c for c in rocket["children"] if c["type"] == "stage"]
        if not stages:
            raise EditError("NO_STAGE", "the rocket has no stage", "body parts sit in a stage", "add a stage first")
        return stages[-1], len(stages[-1]["children"])
    p, pp = _get(idx, parent_id, "parent")
    if p["type"] in BODY_TYPES and pp is not None:
        return pp, pp["children"].index(p) + 1
    if p["type"] == "rocket":
        stages = [c for c in p["children"] if c["type"] == "stage"]
        if not stages:
            raise EditError("NO_STAGE", "the rocket has no stage", "body parts sit in a stage", "add a stage first")
        return stages[-1], len(stages[-1]["children"])
    return p, len(p["children"])


# ----------------------------------------------------------------------------- commands

def _add(design: dict, cmd: dict) -> tuple[dict, dict]:
    t = cmd.get("type")
    variant = None
    if t == "tail_cone":
        t, variant = "transition", "tail_cone"
    if t not in model.FIELDS or t == "rocket":
        raise EditError("UNKNOWN_TYPE", f"unknown component type {str(t)[:40]!r}", field="type")
    rocket = copy.deepcopy(design["rocket"])
    idx = _index(rocket)
    if t == "stage":
        parent, index = rocket, len(rocket["children"])
    elif t in BODY_TYPES:
        parent, index = _body_parent(idx, rocket, cmd.get("parent"))
    else:
        if cmd.get("parent") is None:
            raise EditError("NO_PARENT", f"select where the {LABELS.get(t, t).lower()} goes", f"it sits in {_where(t)}",
                            "select a body tube first")
        parent, _ = _get(idx, cmd["parent"], "parent")
        index = len(parent["children"])
    if not _can_hold(parent, t):
        raise EditError("BAD_PARENT", f"a {LABELS.get(t, t).lower()} cannot go in {_label(parent)}", f"it sits in {_where(t)}",
                        f"select {_where(t)} first", "parent")
    _check_unlocked(parent, "changed")
    if isinstance(cmd.get("index"), int):
        index = max(0, min(int(cmd["index"]), len(parent["children"])))
    extra = cmd.get("fields") or {}
    if not isinstance(extra, dict):
        raise EditError("BAD_COMMAND", "'fields' must be an object", field="fields")
    rg = next((extra[k] for k in ("aft_radius_m", "outer_radius_m", "fore_radius_m") if isinstance(extra.get(k), (int, float))), None)
    fields = _sized(t, variant, parent, index, rocket, rg)
    fields.update(extra)
    fields.setdefault("name", _default_name(t, variant, rocket))
    comp = {"type": t, "children": [], **fields}
    comp["id"] = model.new_id()
    parent["children"].insert(index, comp)
    return _finish(design, rocket), {"id": comp["id"], "select": [comp["id"]]}


def _delete(design: dict, cmd: dict) -> tuple[dict, dict]:
    rocket = copy.deepcopy(design["rocket"])
    idx = _index(rocket)
    for cid in _ids(cmd):
        c, p = _get(idx, cid)
        if p is None:
            raise EditError("ROOT", "the rocket itself cannot be deleted", "every design has one rocket", "delete its parts instead")
        if c["type"] == "stage" and sum(1 for s in p["children"] if s["type"] == "stage") <= 1:
            raise EditError("LAST_STAGE", "the only stage cannot be deleted", "a rocket needs at least one stage",
                            "add another stage first, or delete the stage's parts")
        _check_unlocked(c, "deleted", subtree=True)
    for cid in _ids(cmd):
        idx = _index(rocket)
        if cid in idx:
            c, p = idx[cid]
            p["children"].remove(c)
    return _finish(design, rocket), {"select": []}


def _move(design: dict, cmd: dict) -> tuple[dict, dict]:
    rocket = copy.deepcopy(design["rocket"])
    idx = _index(rocket)
    target, _ = _get(idx, cmd.get("parent"), "parent")
    ids = _ids(cmd)
    for cid in ids:
        c, p = _get(idx, cid)
        if p is None:
            raise EditError("ROOT", "the rocket cannot be moved", field="ids")
        if any(d["id"] == target["id"] for d, _ in model.walk(c)):
            raise EditError("BAD_PARENT", f"{_label(c)} cannot go inside itself", "a part cannot contain itself", "drop it elsewhere", "parent")
        if not _can_hold(target, c["type"]):
            raise EditError("BAD_PARENT", f"{_label(c)} cannot go in {_label(target)}", f"a {LABELS.get(c['type'], c['type']).lower()} "
                            f"sits in {_where(c['type'])}", f"drop it on {_where(c['type'])}", "parent")
        _check_unlocked(c, "moved")
    _check_unlocked(target, "changed")
    index = cmd.get("index")
    moved = []
    for cid in ids:
        c, p = _index(rocket)[cid]
        if p is target and isinstance(index, int) and p["children"].index(c) < index:
            index -= 1
        p["children"].remove(c)
        moved.append(c)
    at = len(target["children"]) if not isinstance(index, int) else max(0, min(index, len(target["children"])))
    for k, c in enumerate(moved):
        target["children"].insert(at + k, c)
    return _finish(design, rocket), {"select": ids}


def _reorder(design: dict, cmd: dict) -> tuple[dict, dict]:
    rocket = copy.deepcopy(design["rocket"])
    idx = _index(rocket)
    c, p = _get(idx, cmd.get("id"))
    if p is None:
        raise EditError("ROOT", "the rocket has no siblings", field="id")
    _check_unlocked(c, "moved")
    sib = p["children"]
    i = sib.index(c)
    if isinstance(cmd.get("delta"), int):
        j = i + int(cmd["delta"])
    elif isinstance(cmd.get("index"), int):
        j = int(cmd["index"])
    else:
        raise EditError("BAD_COMMAND", "reorder needs 'index' or 'delta'", field="index")
    j = max(0, min(j, len(sib) - 1))
    sib.insert(j, sib.pop(i))
    return _finish(design, rocket), {"select": [c["id"]]}


def _duplicate(design: dict, cmd: dict) -> tuple[dict, dict]:
    rocket = copy.deepcopy(design["rocket"])
    new = []
    for cid in _ids(cmd):
        idx = _index(rocket)
        c, p = _get(idx, cid)
        if p is None:
            raise EditError("ROOT", "the rocket cannot be duplicated", "a design has one rocket", "duplicate a stage instead")
        _check_unlocked(p, "changed")
        d = _new_ids(c)
        d["name"] = f"{c.get('name') or c['type']} copy"
        d["locked"] = False
        p["children"].insert(p["children"].index(c) + 1, d)
        new.append(d["id"])
    return _finish(design, rocket), {"select": new}


def _paste(design: dict, cmd: dict) -> tuple[dict, dict]:
    items = cmd.get("items")
    if not isinstance(items, list) or not items or not all(isinstance(x, dict) for x in items):
        raise EditError("NOTHING_TO_PASTE", "nothing to paste", "copy a component first (Ctrl+C)", "", "items")
    rocket = copy.deepcopy(design["rocket"])
    idx = _index(rocket)
    new = []
    for it in items:
        t = it.get("type")
        if t not in model.FIELDS or t == "rocket":
            raise EditError("UNKNOWN_TYPE", f"cannot paste a {str(t)[:30]!r}", field="items")
        if t in BODY_TYPES:
            parent, index = _body_parent(idx, rocket, cmd.get("parent"))
        elif t == "stage":
            parent, index = rocket, len(rocket["children"])
        else:
            if cmd.get("parent") is None:
                raise EditError("NO_PARENT", f"select where to paste the {LABELS.get(t, t).lower()}", f"it sits in {_where(t)}",
                                f"select {_where(t)} first")
            parent, _ = _get(idx, cmd["parent"], "parent")
            index = len(parent["children"])
        if not _can_hold(parent, t):
            raise EditError("BAD_PARENT", f"a {LABELS.get(t, t).lower()} cannot be pasted into {_label(parent)}", f"it sits in {_where(t)}",
                            f"select {_where(t)} first", "parent")
        _check_unlocked(parent, "changed")
        if isinstance(cmd.get("index"), int):
            index = max(0, min(int(cmd["index"]), len(parent["children"])))
        try:
            norm = model.normalize(it, parent["type"])
        except DesignError as exc:
            raise EditError(exc.code, f"cannot paste: {exc.message}", fix=exc.fix, field="items") from None
        d = _new_ids(norm)
        d["locked"] = False
        parent["children"].insert(index, d)
        idx = _index(rocket)
        new.append(d["id"])
    return _finish(design, rocket), {"select": new}


def _pattern_points(c: dict) -> list[list[float]]:
    from .massprops import cluster_offsets
    return [[round(y, 9), round(z, 9)] for y, z in cluster_offsets(c.get("cluster") or "single", c["outer_radius_m"], c["cluster_scale"],
                                                                   c["cluster_rotation_rad"], c.get("cluster_points"))]


def _set_path(c: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    if not path or any(not p for p in parts) or parts[0] in ("id", "type", "children"):
        raise EditError("BAD_FIELD", f"field {path!r} cannot be set", "ids, types and children change through add, move and delete",
                        field="path")
    cur = c
    for p in parts[:-1]:
        nxt = cur.get(p) if isinstance(cur, dict) else None
        if nxt is None and p == "motor_mount":
            nxt = copy.deepcopy(model.MOTOR_MOUNT)
            cur[p] = nxt
        if not isinstance(nxt, dict):
            raise EditError("BAD_FIELD", f"{_label(c)} has no field {path!r}", field="path")
        cur = nxt
    key = parts[-1]
    optional = (len(parts) == 1 and (key in ("motor_mount", "airfoil", "preset") or (key == "cluster_points" and c["type"] == "inner_tube")
                                    or (key == "bevel_length_m" and c.get("cross_section") == "bevelled"))
                or len(parts) == 2 and parts[0] == "appearance" and key in ("color2", "texture", "texture_size_m", "sides", "decals"))
    if key not in cur and not optional:
        raise EditError("BAD_FIELD", f"{_label(c)} has no field {path!r}", field="path")
    if key == "cluster" and value == "custom" and c["type"] == "inner_tube" and c.get("cluster") != "custom":
        c["cluster_points"] = _pattern_points(c)            # a custom pattern starts as the one it replaces (DES-07)
        c["cluster_scale"], c["cluster_rotation_rad"] = 1.0, 0.0
    if key == "cluster_points" and c.get("cluster") != "custom":
        c["cluster"], c["cluster_scale"], c["cluster_rotation_rad"] = "custom", 1.0, 0.0
    cur[key] = copy.deepcopy(value)
    if len(parts) == 1 and f"{key}_auto" in c and key != "locked":
        c[f"{key}_auto"] = False                       # a typed value replaces "automatic" (OpenRocket's behaviour)


# T23 (FLT-05, DES-01): the choices of the events and places the page edits, and how long a delay may be. Only a typed value is held to
# them: a file may bring an event of another program, which the flight names in a warning and replaces.
CHOICES = {"separation.event": model.SEPARATION_EVENTS, "motor_mount.ignition_event": model.IGNITION_EVENTS, "radius_offset.method": model.RADIUS_METHODS}
DELAYS = {"separation.delay_s": 600.0, "motor_mount.ignition_delay_s": 600.0}


def _set(design: dict, cmd: dict) -> tuple[dict, dict]:
    path = cmd.get("path")
    if not isinstance(path, str):
        raise EditError("BAD_COMMAND", "set needs 'path'", field="path")
    v = cmd.get("value")
    if path in CHOICES and v not in CHOICES[path]:
        raise EditError("BAD_VALUE", f"{str(v)[:40]!r} is not a choice for {path}", fix=f"choose one of {', '.join(CHOICES[path])}", field=path)
    if path in DELAYS and not (isinstance(v, (int, float)) and not isinstance(v, bool) and 0.0 <= v <= DELAYS[path]):
        raise EditError("BAD_VALUE", f"{path} must be between 0 and {DELAYS[path]:g} s", fix="enter a delay in that range", field=path)
    if isinstance(cmd.get("value"), float) and not math.isfinite(cmd["value"]):
        raise EditError("BAD_VALUE", f"{path} must be a finite number", field=path)
    rocket = copy.deepcopy(design["rocket"])
    idx = _index(rocket)
    ids = _ids(cmd)
    for cid in ids:
        c, _ = _get(idx, cid)
        if path not in ("locked", "hidden", "name", "comment"):
            _check_unlocked(c, "edited")
        _set_path(c, path, cmd.get("value"))
    return _finish(design, rocket), {"select": ids}


def _flag(design: dict, cmd: dict, key: str) -> tuple[dict, dict]:
    v = cmd.get("value")
    if not isinstance(v, bool):
        raise EditError("BAD_VALUE", f"{key} needs value true or false", field="value")
    rocket = copy.deepcopy(design["rocket"])
    idx = _index(rocket)
    ids = _ids(cmd)
    for cid in ids:
        c, _ = _get(idx, cid)
        c[key] = v
    return _finish(design, rocket), {"select": ids}


def _quick(design: dict, cmd: dict) -> tuple[dict, dict]:
    from .inputs import QuickMode
    from pydantic import ValidationError
    f = cmd.get("fields")
    if not isinstance(f, dict) or any(k not in QUICK_KEYS for k in f):
        raise EditError("BAD_COMMAND", f"quick needs 'fields' with some of {', '.join(QUICK_KEYS)}", field="fields")
    cur = dict(design.get("quick") or {k: v.default for k, v in QuickMode.model_fields.items()})
    cur.update(f)
    try:
        qm = QuickMode.model_validate(cur)
        q = {k: getattr(qm, k) for k in QuickMode.model_fields}
    except ValidationError as exc:
        e = exc.errors()[0]
        raise EditError("BAD_VALUE", f"quick mode {'.'.join(map(str, e['loc']))}: {e['msg']}", fix="enter a value in range",
                        field=".".join(map(str, e["loc"]))) from None
    out = copy.deepcopy(design)
    out["quick"] = q
    return out, {}


def _preset(design: dict, cmd: dict) -> tuple[dict, dict]:
    from . import presets as pr
    p = cmd.get("preset")
    if not isinstance(p, dict) or not p.get("type"):
        raise EditError("BAD_COMMAND", "preset needs the preset record", field="preset")
    rocket = copy.deepcopy(design["rocket"])
    c, _ = _get(_index(rocket), cmd.get("id"))
    _check_unlocked(c, "edited")
    comp = pr.to_component(p)
    if comp["type"] != c["type"]:
        raise EditError("BAD_PRESET", f"a {comp['type']} preset cannot be applied to {_label(c)}", fix="pick a preset of the same kind",
                        field="preset")
    for k, v in comp.items():
        if k not in ("id", "type", "children", "name"):
            c[k] = copy.deepcopy(v)
    return _finish(design, rocket), {"select": [c["id"]]}


OPS = {"add": _add, "delete": _delete, "move": _move, "reorder": _reorder, "duplicate": _duplicate, "paste": _paste,
       "set": _set, "hide": lambda d, c: _flag(d, c, "hidden"), "lock": lambda d, c: _flag(d, c, "locked"),
       "quick": _quick, "preset": _preset}


def apply(design: dict, cmd: dict) -> tuple[dict, dict]:
    """UX-X4: (new design, info) for one command; `design` is never changed. Raises EditError when refused."""
    if not isinstance(cmd, dict) or cmd.get("op") not in OPS:
        raise EditError("BAD_COMMAND", f"unknown edit {str((cmd or {}).get('op') if isinstance(cmd, dict) else cmd)[:30]!r}",
                        fix="one of: " + ", ".join(OPS), field="op")
    if not isinstance(design, dict) or not isinstance(design.get("rocket"), dict):
        raise EditError("NO_ROCKET", "the project has no rocket yet", fix="start one from the new-project wizard")
    new, info = OPS[cmd["op"]](design, cmd)
    info["op"] = cmd["op"]
    return new, info


def apply_all(design: dict, cmds: list) -> tuple[dict, dict]:
    """Several commands as one edit (one undo step): all or nothing."""
    if not isinstance(cmds, list) or not cmds:
        raise EditError("BAD_COMMAND", "'commands' must be a non-empty list", field="commands")
    info: dict = {}
    for c in cmds:
        design, info = apply(design, c)
    return design, info


def copy_items(design: dict, ids: list[str]) -> list[dict]:
    """UX-X6: the components to put on the clipboard (their subtrees, as stored)."""
    idx = _index(design["rocket"])
    return [copy.deepcopy(_get(idx, i)[0]) for i in ids if i in idx and idx[i][1] is not None]


# ----------------------------------------------------------------------------- UX-RD2 palette

def _target_for(t: str, idx: dict, rocket: dict, sel: dict | None, sel_parent: dict | None) -> tuple[dict | None, str]:
    """The parent a new `t` would go into for this selection, or None and the reason it cannot be added."""
    real = "transition" if t == "tail_cone" else t
    stages = [c for c in rocket["children"] if c["type"] == "stage"]
    if real == "stage":
        return rocket, ""
    if real in BODY_TYPES:
        if not stages:
            return None, "add a stage first"
        if sel is None or sel["type"] == "rocket":
            return stages[-1], ""
        if sel["type"] in ASSEMBLY_TYPES:
            return sel, ""
        if sel["type"] in BODY_TYPES and sel_parent is not None:
            return sel_parent, ""
        return None, f"select a stage or a body part to add a {LABELS[t].lower()} next to it"
    has_body = any(c["type"] in ("body_tube", "nose_cone", "transition") for c, _ in model.walk(rocket))
    allowed = _allowed_parents(real)
    if not has_body:
        return None, "add a body tube first"
    if sel is None or sel["type"] == "rocket" or (sel["type"] == "stage" and "stage" not in allowed):
        return None, f"select {_where(real)} first"
    if sel["type"] in allowed:
        return sel, ""
    if sel_parent is not None and sel_parent["type"] in allowed and real not in FIN_TYPES and sel["type"] not in BODY_TYPES:
        return sel_parent, ""
    return None, f"a {LABELS[t].lower()} goes in {_where(real)}: select one"


def palette(design: dict | None, selected: str | None = None) -> list[dict]:
    """UX-RD2: every Add button with the parent it would use, or disabled with the reason."""
    out = []
    if not isinstance(design, dict) or not isinstance(design.get("rocket"), dict):
        for g, types in PALETTE:
            for t in types:
                out.append({"key": t, "type": "transition" if t == "tail_cone" else t, "label": LABELS[t], "group": g, "enabled": False,
                            "reason": "start a rocket first (New project)", "parent": None})
        return out
    rocket = design["rocket"]
    idx = _index(rocket)
    sel, sel_parent = idx.get(selected, (None, None)) if selected else (None, None)
    for g, types in PALETTE:
        for t in types:
            parent, why = _target_for(t, idx, rocket, sel, sel_parent)
            if parent is not None and _locked_in(parent) is parent:
                parent, why = None, f"{_label(parent)} is locked: unlock it first"
            out.append({"key": t, "type": "transition" if t == "tail_cone" else t, "label": LABELS[t], "group": g,
                        "enabled": parent is not None, "reason": "" if parent is not None else why,
                        "parent": parent["id"] if parent is not None else None})
    return out


def starter(kind: str = "simple") -> dict:
    """UX-NW1 / CERT-07: a starter rocket for the wizard (nose cone, body tube with a 38 mm motor mount, fins,
    parachute), 55 mm, sized as the Add palette sizes parts. kind "empty" gives a rocket with one empty stage."""
    st = {"id": model.new_id(), "type": "stage", "name": "Sustainer", "children": []}
    rocket = {"id": model.new_id(), "type": "rocket", "name": "New rocket", "children": [st]}
    d = {"schema": model.SCHEMA, "rocket": model.normalize(rocket), "configurations": [], "source": {"kind": "new"}}
    if kind == "empty":
        return d
    sid = d["rocket"]["children"][0]["id"]
    d, _ = apply(d, {"op": "add", "type": "nose_cone", "parent": sid, "fields": {"aft_radius_m": 0.0275, "length_m": 0.22,
                                                                                    "material": _mat("Cardboard, 0.689 g/cm3, bulk")}})
    d, i = apply(d, {"op": "add", "type": "body_tube", "parent": sid, "fields": {"outer_radius_m": 0.0275, "length_m": 0.95,
                                                                                    "thickness_m": 0.001, "material": _mat("Cardboard, 0.689 g/cm3, bulk")}})
    tube = i["id"]
    d, _ = apply(d, {"op": "add", "type": "inner_tube", "parent": tube, "fields": {"name": "Motor mount", "outer_radius_m": 0.0195,
                                                                                    "length_m": 0.25, "position": {"method": "bottom", "offset": 0.0},
                                                                                    "material": _mat("Cardboard, 0.689 g/cm3, bulk")}})
    d, _ = apply(d, {"op": "add", "type": "trapezoid_fins", "parent": tube, "fields": {"root_chord_m": 0.15, "tip_chord_m": 0.06,
                                                                                        "sweep_m": 0.09, "span_m": 0.095, "thickness_m": 0.003,
                                                                                        "material": _mat("Birch, bulk")}})
    d, _ = apply(d, {"op": "add", "type": "parachute", "parent": tube, "fields": {"position": {"method": "top", "offset": 0.03},
                                                                                   "material": _mat("Ripstop nylon")}})
    return d


def _mat(name: str) -> dict:
    from .materials import by_name
    return by_name(name)
