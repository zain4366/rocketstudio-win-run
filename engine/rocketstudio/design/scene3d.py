"""UX-RD4, DES-08 (T24): what the 3-D view page draws: triangle meshes kept by content, and the parts that place them.

meshes  {key: {"v": base64 float32 [x, y, z, nx, ny, nz] per point, "i": base64 uint16 or uint32 triangles, "i32": bool,
        "l": base64 float32 [x, y, z] pairs of points (the lines of the wireframe), "box": [xmin, ymin, zmin, xmax, ymax, zmax]}}
        in the part's local frame (mesh.py), metres. The key is a hash of what shapes the mesh, so a colour, a note or a move sends nothing
        again: the page names the keys it holds and gets only the others.
parts   {id, type, name, kind, parent, depth, order, mesh: [keys], inst: [[x, y, z, angle]], profile | outline, thickness_m, notes}
        kind as the 2-D views (scene.KIND); depth counts the parts around it (the exploded view moves by it); order numbers the body parts
        from the nose; profile [[x, r]] is the outside of a round body (decals follow it), outline a fin's edge.
motors  the active configuration's motors, as parts with the id "motor:<mount>".

Colours, textures and decals are not here: they are in the design, which the page holds already."""

from __future__ import annotations

import base64
import collections
import hashlib
import json
import math
import threading
from typing import Any

import numpy as np

from . import massprops as mp
from . import mesh as M
from . import model
from .scene import KIND

VERSION = 1                                  # changes when the meshes of an unchanged part change (the page's store is keyed by it)
_SHAPE_KEYS = ("type", "length_m", "shape", "shape_param", "clipped", "flipped", "filled", "thickness_m", "aft_radius_m", "fore_radius_m", "outer_radius_m",
               "inner_radius_m", "aft_shoulder", "fore_shoulder", "root_chord_m", "tip_chord_m", "sweep_m", "span_m", "points", "cross_section", "bevel_length_m", "tab",
               "cant_rad", "outer_diameter_m", "inner_diameter_m", "height_m", "base_height_m", "flange_height_m", "addon_kind", "width_m",
               "nose_length_m", "base_fraction", "packed_length_m", "packed_radius_m")
_cache: "collections.OrderedDict[str, dict]" = collections.OrderedDict()
_lock = threading.Lock()
CACHE_MAX = 600


def _key(c: dict, parent: dict | None, x_in: float) -> str:
    shape = {k: c[k] for k in _SHAPE_KEYS if k in c}
    if c["type"] in (*M.FLAT_FINS, "tube_fins", "add_on"):
        shape["rb"] = mp.outer_radius_at(parent, max(x_in, 0.0)) if parent is not None else 0.0
    if c["type"] == "centering_ring":
        shape["holes"] = M.ring_holes(c, parent)
    if c["type"] in model.PACKED_TYPES and not c.get("packed_radius_m"):
        shape["ri"] = mp.inner_radius(parent) if parent is not None else 0.0
    if isinstance(c.get("airfoil"), dict) and c.get("cross_section") == "airfoil":
        shape["airfoil"] = [c["airfoil"].get("upper"), c["airfoil"].get("lower")]
    return hashlib.sha256(json.dumps([VERSION, shape], sort_keys=True).encode()).hexdigest()[:20]


def _b64(a: np.ndarray) -> str:
    return base64.b64encode(a.tobytes()).decode("ascii")


def _lines(m: M.Mesh) -> np.ndarray:
    """The wireframe: sharp edges, and on round parts eight lines along the part and a few rings."""
    out = [M.feature_lines(m)]
    f = m.f
    if len(f) > 200:
        e = np.unique(np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1), axis=0)
        a, b = m.v[e[:, 0]], m.v[e[:, 1]]
        ang_a, ang_b = np.arctan2(a[:, 2], a[:, 1]), np.arctan2(b[:, 2], b[:, 1])
        ra, rb = np.hypot(a[:, 1], a[:, 2]), np.hypot(b[:, 1], b[:, 2])
        step = np.pi / 4
        on = np.abs(ang_a / step - np.round(ang_a / step)) < 1e-6
        along = (np.abs(ang_a - ang_b) < 1e-6) & on & (ra > 1e-9) & (rb > 1e-9)
        out.append(m.v[e[along]])
        xs = np.unique(np.round(m.v[:, 0], 9))
        if len(xs) > 12:
            pick = xs[:: max(len(xs) // 6, 1)]
            ring = (np.abs(a[:, 0] - b[:, 0]) < 1e-9) & (np.abs(ra - rb) < 1e-9) & (ra > 1e-9) & np.isin(np.round(a[:, 0], 9), pick)
            out.append(m.v[e[ring]])
    return np.concatenate(out) if out else np.zeros((0, 2, 3))


def _payload(shells: list[M.Mesh]) -> dict[str, Any]:
    vs, ns, fs, ls, at = [], [], [], [], 0
    for s in shells:
        v, n, f = M.shade(s)
        vs.append(v)
        ns.append(n)
        fs.append(f + at)
        ls.append(_lines(s))
        at += len(v)
    v, n, f = np.concatenate(vs), np.concatenate(ns), np.concatenate(fs)
    wide = len(v) > 65535
    lo, hi = v.min(axis=0), v.max(axis=0)
    return {"v": _b64(np.column_stack([v, n]).astype("<f4")), "i": _b64(f.ravel().astype("<u4" if wide else "<u2")), "i32": wide,
            "l": _b64(np.concatenate(ls).reshape(-1, 3).astype("<f4")), "points": int(len(v)), "triangles": int(len(f)),
            "box": [float(x) for x in (*lo, *hi)]}


def _mesh(key: str, make) -> dict[str, Any] | None:
    with _lock:
        hit = _cache.get(key)
        if hit is not None:
            _cache.move_to_end(key)
            return hit
    shells = make()
    if not shells:
        return None
    p = _payload(shells)
    with _lock:
        _cache[key] = p
        while len(_cache) > CACHE_MAX:
            _cache.popitem(last=False)
    return p


def _profile(c: dict) -> list[list[float]] | None:
    if c["type"] in ("nose_cone", "transition"):
        x = M._axial(c, 24)
        r = np.asarray(mp.profile(c).radius(x), dtype=float)
        return [[float(a), float(b)] for a, b in zip(x, r)]
    if c["type"] in ("body_tube", "inner_tube", "tube_coupler", "launch_lug"):
        return [[0.0, c["outer_radius_m"]], [c["length_m"], c["outer_radius_m"]]]
    return None


def build(design: dict, motors: dict | None = None, have: Any = ()) -> dict[str, Any]:
    """The 3-D scene of `design` (normalized); `motors` as massprops takes them; `have` the mesh keys the page holds already."""
    held = {k for k in have if isinstance(k, str)}
    rocket = model.clone(design["rocket"])
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    meshes: dict[str, dict] = {}
    out: list[dict] = []
    order = 0
    depth = {rocket["id"]: 0}
    reach = 0.0

    def add(part: dict, key: str, make) -> None:
        nonlocal reach
        p = _mesh(key, make)
        if p is None:
            return
        part["mesh"] = [key]
        if key not in held:
            meshes[key] = p
        b = p["box"]
        r = math.hypot(max(abs(b[1]), abs(b[4])), max(abs(b[2]), abs(b[5])))
        reach = max([reach, *(math.hypot(i[1], i[2]) + r for i in part["inst"])])
        out.append(part)
    for c, parent in model.walk(rocket):
        t = c["type"]
        depth[c["id"]] = depth.get(parent["id"], 0) + (0 if parent is None or parent["type"] in ("rocket", *model.ASSEMBLY_TYPES) else 1) if parent else 0
        pl = places.get(c["id"])
        if pl is None or t not in KIND or not pl.instances:
            continue
        x_in = pl.instances[0][0] - pl.parent_x
        notes: list[str] = []

        def make(c=c, parent=parent, x_in=x_in, notes=notes):
            shells, why = M.shells_of(c, parent, x_in, "view")
            notes += why
            return shells
        part = {"id": c["id"], "type": t, "name": c["name"], "kind": KIND[t], "parent": parent["id"] if parent else None, "depth": depth[c["id"]],
                "inst": [[float(v) for v in i] for i in pl.instances], "length_m": float(pl.length)}
        if t in model.BODY_TYPES:
            part["order"] = order
            order += 1
        pr = _profile(c)
        if pr:
            part["profile"] = pr
        if t in M.FLAT_FINS:
            part["outline"] = M.fin_outline(c, 49, tab=False)
            part["thickness_m"] = float(c["thickness_m"])
            part["root_radius_m"] = mp.outer_radius_at(parent, max(x_in, 0.0)) if parent is not None else 0.0
            part["cant_rad"] = float(c.get("cant_rad", 0.0))
        add(part, _key(c, parent, x_in), make)
    for mid, m in (motors or {}).items():
        pl = places.get(mid)
        if pl is None:
            continue
        L, r = float(m["length_m"]), float(m.get("diameter_m") or 2 * pl.comp.get("outer_radius_m", 0.0)) / 2
        aft = pl.length + (pl.comp.get("motor_mount") or {}).get("overhang_m", 0.0)
        part = {"id": f"motor:{mid}", "type": "motor", "name": "Motor", "kind": "motor", "parent": mid, "depth": depth.get(mid, 0) + 1,
                "inst": [[float(x + aft - L), float(y), float(z), 0.0] for x, y, z, _ in pl.instances], "length_m": L}
        add(part, hashlib.sha256(f"{VERSION} motor {L!r} {r!r}".encode()).hexdigest()[:20],
            lambda L=L, r=r: [M.revolve([(0.0, 0.0), (0.0, r * 0.96), (L * 0.01, r), (L * 0.97, r), (L * 0.97, r * 0.55), (L, r * 0.6), (L, 0.0)], 48)])
    xs = [p["inst"][0][0] for p in out if "order" in p] + [i[0] + p["length_m"] for p in out if "order" in p for i in p["inst"]]
    return {"version": VERSION, "meshes": meshes, "parts": out, "length_m": max(xs) if xs else 0.0, "x_min_m": min(xs) if xs else 0.0, "reach_m": reach,
            "body_parts": order, "keys": sorted({k for p in out for k in p["mesh"]})}
