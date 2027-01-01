"""AER-01..03: the aerodynamic view of a design (SI, x from the nose tip, positive aft).

`build(design, active_stages)` turns a rocketstudio.design tree into the parts the aerodynamic methods
need, for one flight configuration:

* BodyPart: nose cones, transitions and body tubes (each with every instance: pods and boosters
  repeat their parts), with the outer profile integrals Barrowman and the drag build-up use: solid
  volume under the outer profile, planform area and its centroid, wetted area, fore and aft radius.
* FinSet: planar fins (trapezoidal, elliptical, freeform) with the strip integrals of Niskanen 2013
  section 3.2.2: mean aerodynamic chord length, its leading edge and span position (eqs. 3.30-3.32,
  chord from leading to trailing edge so jagged edges are bridged), midchord sweep averaged between
  consecutive chord midpoints, leading-edge angle, and the roll-damping sum of eq. 3.69.
* TubeFinSet: tube fins.
* Protuberance: launch lugs and rail buttons (parasitic drag, eq. 3.95-3.96).

Reference length and area follow the rocket's reference setting ("maximum": the largest body
diameter of the active parts; "nosecone": the first nose cone's base; "custom": the stored length),
as OpenRocket defines them in its file format.

The method references: Niskanen, S., OpenRocket technical documentation, version 13.05 (2013-05-10),
CC BY-SA ("Niskanen 2013"); Barrowman, J. S. and Barrowman, J. A., The theoretical prediction of the
center of pressure, NARAM-8 (1966).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..design import fins as finmod
from ..design import massprops as mp
from ..design.model import ASSEMBLY_TYPES, BODY_TYPES, clone, walk

STRIPS = 1000                # spanwise strips for the fin integrals (eqs. 3.30-3.32, 3.69)
SWEEP_CHORDS = 48            # chords from root to tip (inclusive) for the mean midchord sweep (p. 29)
FIN_TYPES = ("trapezoid_fins", "elliptical_fins", "freeform_fins")


@dataclass
class BodyPart:
    id: str
    name: str
    type: str
    stage: int
    instances: list               # [(x_front, y, z)]
    length: float
    r_fore: float
    r_aft: float
    volume: float                 # solid volume under the outer profile (one instance)
    planform_area: float          # integral of 2 r dx (one instance)
    planform_cx: float            # its centroid from the part's front
    wetted_area: float            # one instance
    shape: str = "cylinder"
    shape_param: float = 0.0
    roughness_m: float = 60e-6
    finish: str = "normal"
    cd_override: float | None = None
    radius_fn: object = None      # r(x_local) (numpy-aware)

    @property
    def count(self) -> int:
        return len(self.instances)


@dataclass
class FinSet:
    id: str
    name: str
    type: str
    stage: int
    parent_id: str
    fin_count: int                # fins per set
    instances: list               # [(x_root_le, y, z, angle)] every fin of every set instance
    sets: int                     # set instances (pods, booster copies)
    span: float
    area: float                   # one side of one fin (exposed, without jagged-edge fill)
    area_filled: float            # with jagged edges bridged (MAC integrals)
    root_chord: float
    mac_length: float
    mac_lead: float               # x of the MAC leading edge from the root leading edge
    mac_span: float               # y of the MAC from the root
    cos_gamma_c: float            # midchord sweep
    gamma_le: float               # mean leading-edge angle (rad)
    aspect_ratio: float
    body_radius: float
    thickness: float
    cross_section: str
    cant: float
    roll_sum: float               # integral of c(y) (rt + y)^2 dy (eq. 3.69)
    strips_y: np.ndarray = field(default_factory=lambda: np.zeros(0))
    strips_c: np.ndarray = field(default_factory=lambda: np.zeros(0))
    strips_xle: np.ndarray = field(default_factory=lambda: np.zeros(0))
    interference_count: int = 0
    roughness_m: float = 60e-6
    finish: str = "normal"
    cd_override: float | None = None
    bevel: float = 0.0            # T32a: length of a bevelled plate's sharpened edges

    @property
    def x_root(self) -> float:
        return self.instances[0][0] if self.instances else 0.0


@dataclass
class TubeFinSet:
    id: str
    name: str
    stage: int
    parent_id: str
    fin_count: int
    instances: list               # [(x_front, y, z, angle)] every tube
    length: float
    outer_radius: float
    inner_radius: float
    body_radius: float
    roughness_m: float = 60e-6
    finish: str = "normal"
    cd_override: float | None = None


@dataclass
class Protuberance:
    id: str
    name: str
    type: str                     # launch_lug | rail_button | add_on
    stage: int
    instances: list
    length: float
    outer_radius: float
    inner_radius: float
    frontal_area: float           # one instance, eq. 3.96 for lugs
    wetted_area: float
    roughness_m: float = 60e-6
    finish: str = "normal"
    cd_override: float | None = None
    base_height: float = 0.0      # rail buttons: base and flange heights (the waist between has the inner diameter)
    flange_height: float = 0.0
    addon: dict | None = None     # AER-13 (T22): kind, height, nose_length, base_fraction, angle_deg


@dataclass
class AeroModel:
    bodies: list
    fins: list
    tube_fins: list
    protuberances: list
    ref_length: float
    ref_area: float
    length: float                 # nose tip to the aft end of the last active body part
    x_front: float
    max_diameter: float
    fineness: float               # length / maximum diameter (Niskanen eq. 3.85 f_B)
    reference_type: str
    warnings: list
    roughness_table: dict
    design_name: str = ""

    def body_by_id(self) -> dict:
        return {b.id: b for b in self.bodies}


# ----------------------------------------------------------------------------- roughness

def roughness_data() -> dict:
    """The roughness table (Niskanen 2013 Table 3.2) and the finish names' heights, data/aero/roughness.json
    (the repository's data folder, or the frozen sidecar's bundle)."""
    import json
    import sys
    from pathlib import Path
    bases = [Path(getattr(sys, "_MEIPASS", ""))] if getattr(sys, "frozen", False) else []
    bases.append(Path(__file__).resolve().parents[3])
    for base in bases:
        p = base / "data" / "aero" / "roughness.json"
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    raise FileNotFoundError("data/aero/roughness.json not found")


_ROUGH: dict | None = None


def finish_height(finish: str) -> float:
    """AER-02: average roughness height (m) of a surface finish name (data/aero/roughness.json)."""
    global _ROUGH
    if _ROUGH is None:
        _ROUGH = {k: float(v["height_um"]) * 1e-6 for k, v in roughness_data()["finishes"].items()}
    return _ROUGH.get(str(finish).lower(), _ROUGH["normal"])


# ----------------------------------------------------------------------------- helpers

def _stage_of(rocket: dict) -> dict[str, int]:
    """Stage number (OpenRocket's count, mp.stage_numbers) of every component."""
    nums = mp.stage_numbers(rocket)
    out: dict[str, int] = {}

    def rec(c, cur):
        cur = nums.get(c["id"], cur)
        out[c["id"]] = cur
        for k in c["children"]:
            rec(k, cur)
    rec(rocket, 0)
    return out


def _profile_integrals(radius_fn, L: float, n: int = 2000):
    """Solid volume, planform area and its centroid, wetted area of r(x) over 0..L (frustum slices)."""
    if L <= 0:
        return 0.0, 0.0, 0.0, 0.0
    x = mp.shapes.grid(L, n)
    r = np.asarray(radius_fn(x), dtype=float)
    dx = np.diff(x)
    r1, r2 = r[:-1], r[1:]
    vol = float(np.sum(np.pi * dx * (r1 * r1 + r1 * r2 + r2 * r2) / 3.0))
    plan_d = (r1 + r2) * dx
    plan = float(np.sum(plan_d))
    # centroid of each trapezoid strip of the planform 2 r(x)
    den = np.where(r1 + r2 > 0, r1 + r2, 1.0)
    cx = x[:-1] + dx * (r1 + 2 * r2) / (3.0 * den)
    pcx = float(np.sum(plan_d * cx) / plan) if plan > 0 else L / 2.0
    wet = float(np.sum(np.pi * (r1 + r2) * np.sqrt((r2 - r1) ** 2 + dx ** 2)))
    return vol, plan, pcx, wet


def _chords(outline, span: float, n: int = STRIPS):
    """Strips of a fin planform (fin-local x along the root, y outward from the root): for each strip
    centre y, the leading-edge x and the chord from leading to trailing edge (Niskanen 2013 p. 27:
    jagged edges bridged) and the true chord (only the fin's own area).

    T13: vectorised over strips and edges (the loop took ~0.35 s per fin set, too slow for the live numbers of
    QA-04); same formula and the same order of operations per strip, so every value is bit-identical to the loop
    (engine/tests/unit/test_design_live_t13.py keeps the loop as the reference)."""
    p = np.asarray(outline, dtype=float)
    if span <= 0 or len(p) < 3:
        return np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0)
    ys = (np.arange(n) + 0.5) * span / n
    q = np.roll(p, -1, axis=0)
    x0, y0, x1, y1 = p[:, 0], p[:, 1], q[:, 0], q[:, 1]
    Y = ys[:, None]
    hit = ((y0 <= Y) & (Y < y1)) | ((y1 <= Y) & (Y < y0))
    with np.errstate(divide="ignore", invalid="ignore"):
        X = x0 + (Y - y0) * (x1 - x0) / (y1 - y0)
    X = np.where(hit, X, np.inf)
    X.sort(axis=1)
    k = hit.sum(axis=1)
    ok = k >= 2
    rows = np.arange(n)
    xle = np.where(ok, X[:, 0], 0.0)
    last = X[rows, np.maximum(k - 1, 0)]
    cfill = np.where(ok, last - X[:, 0], 0.0)
    ctrue = np.zeros(n)                      # pairs (entry, exit) summed left to right, as the loop did
    with np.errstate(invalid="ignore"):
        for j in range(0, X.shape[1] - 1, 2):
            use = ok & (j + 1 < k)
            if not use.any():
                break
            ctrue = np.where(use, ctrue + (X[:, j + 1] - X[:, j]), ctrue)
    ctrue[~ok] = 0.0
    return ys, xle, cfill, ctrue


def _chords_at(outline, ys):
    """Leading-edge x and chord (leading to trailing edge) of a planform at each y, ends included."""
    p = np.asarray(outline, dtype=float)
    q = np.roll(p, -1, axis=0)
    xle, ch = np.zeros(len(ys)), np.zeros(len(ys))
    for i, y in enumerate(ys):
        tol = 1e-12 * max(abs(float(p[:, 1].max())), 1e-9)
        xs = [x0 + (y - y0) * (x1 - x0) / (y1 - y0) for (x0, y0), (x1, y1) in zip(p, q)
              if abs(y1 - y0) > tol and (y0 <= y <= y1 or y1 <= y <= y0)]
        xs += [x for (x0, y0), (x1, y1) in zip(p, q) if abs(y1 - y0) <= tol and abs(y - y0) <= tol for x in (x0, x1)]
        if xs:
            xle[i] = min(xs)
            ch[i] = max(xs) - min(xs)
    return xle, ch


def fin_geometry(c: dict) -> dict:
    """AER-01: MAC, sweep and strip integrals of one planar fin (Niskanen 2013 eqs. 3.30-3.32, 3.69-3.71)."""
    pf = mp.fin_planform(c)
    span = float(pf.span)
    if c["type"] == "trapezoid_fins":
        cr, ct, sw = c["root_chord_m"], c["tip_chord_m"], c["sweep_m"]
        outline = [[0.0, 0.0], [sw, span], [sw + ct, span], [cr, 0.0]]
    elif c["type"] == "elliptical_fins":
        cr = c["root_chord_m"]
        th = np.linspace(0.0, math.pi, 721)
        outline = np.column_stack([cr / 2 - cr / 2 * np.cos(th), span * np.sin(th)]).tolist()
    else:
        outline = pf.outline
    if c["type"] in ("trapezoid_fins", "elliptical_fins"):
        # exact chords below; only the strip centres are needed (the same expression _chords uses, so the
        # values are bit-identical; T13 skips the polygon cut it threw away, ADR-013 decision 20)
        ys = (np.arange(STRIPS) + 0.5) * span / STRIPS if span > 0 else np.zeros(0)
    else:
        ys, xle, cfill, ctrue = _chords(outline, span)
    if c["type"] == "trapezoid_fins":           # exact chords (the polygon cut is exact too; keeps it clean)
        cr, ct, sw = c["root_chord_m"], c["tip_chord_m"], c["sweep_m"]
        xle = sw * ys / span
        cfill = ctrue = cr + (ct - cr) * ys / span
    elif c["type"] == "elliptical_fins":
        cr = c["root_chord_m"]
        half = cr / 2 * np.sqrt(np.clip(1 - (ys / span) ** 2, 0, 1))
        xle, cfill, ctrue = cr / 2 - half, 2 * half, 2 * half
    dy = span / len(ys) if len(ys) else 0.0
    a_fill = float(np.sum(cfill) * dy)
    a_true = float(np.sum(ctrue) * dy) if c["type"] == "freeform_fins" else float(pf.area)
    if a_fill <= 0:
        return {"span": span, "area": a_true, "area_filled": 0.0, "mac_length": 0.0, "mac_lead": 0.0, "mac_span": 0.0,
                "cos_gamma_c": 1.0, "gamma_le": 0.0, "root_chord": float(pf.root_chord), "ys": ys, "c": cfill, "xle": xle}
    mac_len = float(np.sum(cfill * cfill) * dy / a_fill)                    # eq. 3.30
    mac_span = float(np.sum(ys * cfill) * dy / a_fill)                      # eq. 3.31
    mac_lead = float(np.sum(xle * cfill) * dy / a_fill)                     # eq. 3.32
    # midchord sweep (p. 29): the angles between the midpoints of consecutive chords, averaged; the
    # average is taken of their cosines (the quantity eq. 3.40 uses) over SWEEP_CHORDS equal chords from
    # root to tip, which reproduces OpenRocket 24.12's values exactly (T12); exact for trapezoids
    if c["type"] == "trapezoid_fins":
        cr, ct, sw = c["root_chord_m"], c["tip_chord_m"], c["sweep_m"]
        cos_gc = math.cos(math.atan2(sw + ct / 2 - cr / 2, span))
        gamma_le = math.atan2(sw, span)
    elif c["type"] == "elliptical_fins":               # straight midchord; leading edge a quarter ellipse
        cos_gc = 1.0
        yk = np.linspace(0.0, span, SWEEP_CHORDS)
        xk = c["root_chord_m"] / 2 * (1 - np.sqrt(np.clip(1 - (yk / span) ** 2, 0, 1)))
        gamma_le = float(np.mean(np.arctan2(np.diff(xk), yk[1] - yk[0])))
    else:
        yk = np.linspace(0.0, span, SWEEP_CHORDS)
        xk, ck = _chords_at(outline, yk)
        mid = xk + ck / 2.0
        dyk = yk[1] - yk[0]
        cos_gc = float(np.mean(dyk / np.hypot(np.diff(mid), dyk)))
        gamma_le = float(np.mean(np.arctan2(np.diff(xk), dyk)))
    return {"span": span, "area": a_true, "area_filled": a_fill, "mac_length": mac_len, "mac_lead": mac_lead,
            "mac_span": mac_span, "cos_gamma_c": cos_gc, "gamma_le": gamma_le, "root_chord": float(pf.root_chord),
            "ys": ys, "c": cfill, "xle": xle}


def roll_sum(ys: np.ndarray, c: np.ndarray, rt: float) -> float:
    """AER-03: sum of c_i xi_i^2 d xi over the strips, xi = rt + y (Niskanen 2013 eq. 3.69)."""
    if len(ys) == 0:
        return 0.0
    dy = (ys[1] - ys[0]) if len(ys) > 1 else 0.0
    return float(np.sum(c * (rt + ys) ** 2) * dy)


def _reference(design: dict, bodies: list, active_ids: set) -> tuple[str, float]:
    ref = (design["rocket"].get("reference") or {})
    kind = str(ref.get("type") or "maximum").lower()
    if kind == "custom" and ref.get("length_m"):
        return kind, float(ref["length_m"])
    if kind == "nosecone":
        for b in bodies:
            if b.type == "nose_cone":
                return kind, 2.0 * max(b.r_fore, b.r_aft)
    d = 0.0
    for b in bodies:
        d = max(d, 2.0 * b.r_fore, 2.0 * b.r_aft)
    return "maximum" if kind != "custom" else kind, d


# ----------------------------------------------------------------------------- build

def build(design: dict, active_stages=None) -> AeroModel:
    """AER-01..03: the aerodynamic parts of `design` for the configuration flying `active_stages`
    (stage numbers as rocketstudio.design.massprops.stage_numbers; None: every stage)."""
    d = clone(design)
    rocket = d["rocket"]
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    stage = _stage_of(rocket)
    off = mp.inactive_ids(rocket, active_stages)
    warnings: list = []
    bodies: list = []
    fins: list = []
    tubes: list = []
    prot: list = []
    for c, parent in walk(rocket):
        if c["id"] in off or c["id"] not in places:
            continue
        pl = places[c["id"]]
        t = c["type"]
        rough = finish_height(c.get("finish", "normal"))
        cd_ov = (c.get("overrides") or {}).get("cd")
        if t in BODY_TYPES:
            L = c["length_m"]
            if t == "body_tube":
                r = c["outer_radius_m"]
                fn = (lambda rr: (lambda x: np.full_like(np.asarray(x, dtype=float), rr)))(r)
                vol, plan, pcx, wet = math.pi * r * r * L, 2 * r * L, L / 2.0, 2 * math.pi * r * L
                shape = "cylinder"
                k = 0.0
            else:
                prof = mp.profile(c)
                fn = prof.radius
                vol, plan, pcx, wet = _profile_integrals(prof.radius, L)
                shape, k = c["shape"], c["shape_param"]
            bodies.append(BodyPart(c["id"], c["name"], t, stage.get(c["id"], 0), [(x, y, z) for (x, y, z, _) in pl.instances],
                                   L, mp.fore_radius(c), mp.aft_radius(c), vol, plan, pcx, wet, shape, k, rough,
                                   str(c.get("finish", "normal")), cd_ov, fn))
        elif t in FIN_TYPES:
            g = fin_geometry(c)
            x_local = (pl.instances[0][0] - places[parent["id"]].instances[0][0]) if pl.instances and parent["id"] in places else 0.0
            rt = mp.outer_radius_at(parent, max(x_local + g["root_chord"] / 2.0, 0.0)) if parent else 0.0
            sets = max(len(places[parent["id"]].instances), 1) if parent and parent["id"] in places else 1
            ar = 2.0 * g["span"] ** 2 / g["area"] if g["area"] > 0 else 0.0
            fins.append(FinSet(c["id"], c["name"], t, stage.get(c["id"], 0), parent["id"] if parent else "", c["fin_count"],
                               list(pl.instances), sets, g["span"], g["area"], g["area_filled"], g["root_chord"], g["mac_length"],
                               g["mac_lead"], g["mac_span"], g["cos_gamma_c"], g["gamma_le"], ar, rt, c["thickness_m"],
                               c["cross_section"], c["cant_rad"], roll_sum(g["ys"], g["c"], rt), g["ys"], g["c"], g["xle"],
                               roughness_m=rough, finish=str(c.get("finish", "normal")), cd_override=cd_ov, bevel=finmod.bevel_of(c)))
        elif t == "tube_fins":
            x_local = (pl.instances[0][0] - places[parent["id"]].instances[0][0]) if pl.instances else 0.0
            rt = mp.outer_radius_at(parent, max(x_local, 0.0)) if parent else 0.0
            ro = c["outer_radius_m"]
            tubes.append(TubeFinSet(c["id"], c["name"], stage.get(c["id"], 0), parent["id"] if parent else "", c["fin_count"],
                                    list(pl.instances), c["length_m"], ro, max(ro - c["thickness_m"], 0.0), rt, rough,
                                    str(c.get("finish", "normal")), cd_ov))
        elif t in ("launch_lug", "rail_button"):
            if t == "launch_lug":
                L, ro = c["length_m"], c["outer_radius_m"]
                ri = max(ro - c["thickness_m"], 0.0)
                wet = 2 * math.pi * ro * L
            else:
                L = c["height_m"]
                ro = c["outer_diameter_m"] / 2.0
                ri = c.get("inner_diameter_m", 0.0) / 2.0
                wet = 2 * math.pi * ro * L
            frontal = math.pi * ro * ro - math.pi * ri * ri * max(1.0 - L / (2 * ro), 0.0) if ro > 0 else 0.0
            hb = hf = 0.0
            if t == "rail_button":
                frontal = 2 * ro * L                     # profile area of the outer diameter (drag.rail_button_parts)
                hb, hf = c.get("base_height_m", 0.0), c.get("flange_height_m", 0.0)
            prot.append(Protuberance(c["id"], c["name"], t, stage.get(c["id"], 0), list(pl.instances), L, ro, ri, frontal, wet,
                                     rough, str(c.get("finish", "normal")), cd_ov, hb, hf))
        elif t == "add_on":                                    # AER-13 (T22)
            from .addons import frontal_area
            kind = c["addon_kind"]
            f = frontal_area(kind, c["width_m"], c["height_m"], c["frontal_area_m2"])
            prot.append(Protuberance(c["id"], c["name"], t, stage.get(c["id"], 0), list(pl.instances), c["length_m"], 0.0, 0.0, f, 0.0,
                                     rough, str(c.get("finish", "normal")), cd_ov,
                                     addon={"kind": kind, "height": c["height_m"], "nose_length": c["nose_length_m"],
                                            "base_fraction": c["base_fraction"], "angle_deg": math.degrees(c["plate_angle_rad"])}))
    # fin-fin interference count (Niskanen 2013 eq. 3.54: parallel fins of sets on the same body that overlap axially)
    for f in fins:
        n = f.fin_count
        for g in fins:
            if g is f or g.parent_id != f.parent_id:
                continue
            a0, a1 = f.x_root, f.x_root + f.root_chord
            b0, b1 = g.x_root, g.x_root + g.root_chord
            if b1 > a0 + 1e-9 and b0 < a1 - 1e-9:
                n += g.fin_count
        f.interference_count = n
    active_ids = {b.id for b in bodies}
    rtype, ref_len = _reference(d, [b for b in bodies if b.stage is not None], active_ids)
    xs = [i[0] for b in bodies for i in b.instances]
    xe = [i[0] + b.length for b in bodies for i in b.instances]
    x0 = min(xs) if xs else 0.0
    length = (max(xe) - x0) if xe else 0.0
    dmax = max([2 * max(b.r_fore, b.r_aft) for b in bodies] or [0.0])
    if ref_len <= 0:
        warnings.append({"code": "NO_REFERENCE", "message": "no body diameter: the reference area is zero"})
    return AeroModel(bodies, fins, tubes, prot, ref_len, math.pi * ref_len ** 2 / 4.0, length, x0, dmax,
                     length / dmax if dmax > 0 else 0.0, rtype, warnings, roughness_data(), str(rocket.get("name", "")))
