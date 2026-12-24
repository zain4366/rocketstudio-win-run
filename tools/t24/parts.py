"""The engine measurements of T24 (tools/run_T24.py engine; verify_T24 reads what they return from results/T24/engine.json).

The files are read back here with this module's own small readers (STL, OBJ, SVG, DXF, PDF paths), not with the engine's, and the sums are done
again by hand, so a mistake in a writer or a sum shows. The rockets are the shipped examples and the studies of designs.py."""

from __future__ import annotations

import copy
import csv
import io
import json
import math
import random
import re
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "engine" / "tests" / "unit", ROOT / "tools" / "t24"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import before  # noqa: E402
import designs  # noqa: E402

EXAMPLES, STUDIES = before.EXAMPLES, designs.NAMES
CASES = EXAMPLES + STUDIES
MM = 72.0 / 25.4                                  # points per millimetre


def _live(d: dict, ml, **k) -> dict:
    from rocketstudio.design import live, model
    return live.compute(model.clone(d), ml, **k)


def _rel(a: float, b: float) -> float:
    return abs(a / b - 1.0) if b else abs(a)


def _written(fmt: str, d: dict, ml):
    from rocketstudio.design import mounts, rasaero, rocksim
    mod = rocksim if fmt == "rkt" else rasaero
    return mod, mod.write(d) if fmt == "rkt" else mod.write(d, (mounts.link(d, ml)["motors"] if ml else None) or None)


# ----------------------------------------------------------------------------- RockSim and RASAero (R1 to R4)

def p_roundtrip() -> dict:
    """Each design written and read again: mass, CG, CP and margin of both. RASAero's file holds the loaded weight, so its design is compared as it
    lifts off; motors are not in either file, so RockSim's is compared without them."""
    rows = []
    for name in CASES:
        d, ml = designs.case(name)
        for fmt in ("rkt", "CDX1"):
            mod, x = _written(fmt, d, ml)
            a, b = _live(d, ml if fmt == "CDX1" else None), _live(mod.read(x["data"], f"{name}.{fmt}"), None)
            L = a["length_m"]
            rows.append({"case": name, "format": fmt, "bytes": len(x["data"]), "mass_kg": a["mass"]["launch_kg"], "mass_rel": b["mass"]["launch_kg"] / a["mass"]["launch_kg"] - 1,
                         "cg_of_length": (b["cg_x_m"] - a["cg_x_m"]) / L, "cp_of_length": (b["cp_x_m"] - a["cp_x_m"]) / L, "margin_cal": b["margin_cal"] - a["margin_cal"]})
    return {"rows": rows}


def p_fidelity() -> dict:
    """What changed between the design and the file read back, found here field by field, against the lines of the report. A field counts as named
    when a line of the report names the part and the field (or the whole part)."""
    from rocketstudio.design import interchange, model
    rows = []

    def silent(d: dict, x: dict, mod) -> list[str]:
        from rocketstudio.design import massprops
        a = model.clone(d["rocket"])
        massprops.resolve_auto(a)
        back = [c for c, _ in model.walk(mod.read(x["data"], "x")["rocket"])]
        named = {tuple(f) for ln in x["report"] for f in ln["fields"]}
        whole = {i for i, f in named if f == "*"}
        first: dict = {}
        for b, cid in zip(back, x["origin"]):
            if cid is not None:
                first.setdefault(cid, b)
        out = []
        for c, _ in model.walk(a):
            if c["id"] in whole:
                continue
            if c["id"] not in first:
                out.append(f"{c['name']}: gone")
                continue
            out += [f"{c['name']}: {f}" for f in interchange.differences(c, first[c["id"]]) if (c["id"], f) not in named]
        return out
    for name in CASES:
        d, ml = designs.case(name)
        for fmt in ("rkt", "CDX1"):
            mod, x = _written(fmt, d, ml)
            rows.append({"case": name, "format": fmt, "lines": len(x["report"]), "silent": silent(d, x, mod)})
    # a loss made on purpose: a tube in the file is shorter than in the design, and no line says so
    d, _ = designs.case("every-part")
    mod, x = _written("rkt", d, None)
    t = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "body_tube")
    hurt = {**x, "data": x["data"].replace(f"<Len>{interchange.fmt_num(t['length_m'] * 1000)}</Len>".encode(), b"<Len>123.</Len>", 1)}
    found = silent(d, hurt, mod)
    return {"rows": rows, "planted": {"changed": hurt["data"] != x["data"], "found": hurt["data"] != x["data"] and any("length_m" in f for f in found), "as": found[:3]}}


def _hostile(fmt: str) -> dict[str, bytes]:
    from rocketstudio.design import interchange
    d, ml = designs.case("elliptical-fins")
    good = _written(fmt, d, ml)[1]["data"]
    root = "RockSimDocument" if fmt == "rkt" else "RASAeroDocument"
    head, tail = f"<{root}>".encode(), f"</{root}>".encode()
    len_tag = b"Len" if fmt == "rkt" else b"Length"
    return {"doctype": b"<!DOCTYPE x>" + good.split(b"?>", 1)[-1], "entity": b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/hostname">]>' + head + b"&x;" + tail, "not_xml": bytes(range(256)) * 4,
            "wrong_root": b"<html><body/></html>", "empty": b"", "no_parts": head + tail, "too_deep": head + b"<a>" * 5000 + b"</a>" * 5000 + tail,
            "too_many": head + b"<a/>" * (2 * interchange.MAX_ELEMENTS + 10) + tail, "too_large": good + b" " * interchange.MAX_BYTES,
            "not_finite": re.sub(rb"<" + len_tag + rb">[^<]*</" + len_tag + rb">", b"<" + len_tag + b">nan</" + len_tag + b">", good)}


def p_hostile() -> dict:
    """Files made to do harm are refused with a code; damaged ones are read or refused, and nothing else ever leaves the reader. A damaged file that
    is read must still give a rocket whose numbers are numbers."""
    from rocketstudio.design import rasaero, rocksim
    from rocketstudio.design.interchange import ExchangeError
    rows, fuzz = [], {}
    for fmt, mod in (("rkt", rocksim), ("CDX1", rasaero)):
        for k, data in _hostile(fmt).items():
            r = {"format": fmt, "id": k, "refused": False, "code": None, "raised": None}
            try:
                mod.read(data, "x")
            except ExchangeError as e:
                r.update(refused=True, code=e.code)
            except Exception as e:  # noqa: BLE001 - what must not happen is written down
                r["raised"] = f"{type(e).__name__}: {str(e)[:120]}"
            rows.append(r)
        seeds = [_written(fmt, *designs.case(n))[1]["data"] for n in ("every-part", "pods", "l2-generic-j", "three-stage-model")]
        rnd, n, read, other, first = random.Random(24), 0, 0, 0, None
        for i in range(480):
            data = _damaged(seeds[i % len(seeds)], rnd, i % 6)
            n += 1
            try:
                back = mod.read(data, "x")
                read += 1
                if i % 4 == 0:                             # a rocket that was read must be one the app can work with
                    r = _live(back, None)
                    bad = [k for k in ("cg_x_m", "cp_x_m", "length_m") if r.get(k) is not None and not math.isfinite(r[k])]
                    if bad:
                        raise ValueError(f"{bad[0]} is no number")
            except ExchangeError:
                pass
            except Exception as e:  # noqa: BLE001
                other += 1
                first = first or f"file {i}: {type(e).__name__}: {str(e)[:160]}"
        fuzz[fmt] = {"files": n, "read": read, "other_exceptions": other, "first": first}
    return {"rows": rows, "fuzz": fuzz}


def _damaged(data: bytes, rnd: random.Random, how: int) -> bytes:
    b = bytearray(data)
    if how == 0:                                            # bytes changed
        for _ in range(rnd.randint(1, 12)):
            b[rnd.randrange(len(b))] = rnd.randrange(256)
    elif how == 1:                                          # cut short
        del b[rnd.randrange(len(b)):]
    elif how == 2:                                          # a piece repeated or left out
        i, j = sorted(rnd.randrange(len(b)) for _ in range(2))
        b = b[:i] + b[i:min(j, i + 4000)] * rnd.choice((0, 2, 3)) + b[min(j, i + 4000):]
    else:                                                   # still XML: numbers and words swapped for others, or whole elements taken out
        vals = (b"0", b"-1", b"1e308", b"-1e308", b"nan", b"inf", b"", b"999999999999", b"0.0000001", b"x", b"1,5", b"3", b"-0.0", b"7e-320")
        spots = [m for m in re.finditer(rb">([^<>\s][^<>]*)<", data)]
        s = data
        for m in sorted(rnd.sample(spots, min(len(spots), rnd.randint(1, 10))), key=lambda m: -m.start()):
            s = s[:m.start(1)] + rnd.choice(vals) + s[m.end(1):]
        if how == 5:
            els = list(re.finditer(rb"<(\w+)>[^<>]*</\1>", s))
            for m in sorted(rnd.sample(els, min(len(els), rnd.randint(1, 8))), key=lambda m: -m.start()):
                s = s[:m.start()] + s[m.end():]
        b = bytearray(s)
    return bytes(b)


# ----------------------------------------------------------------------------- meshes (M1, M2)

def _read_stl(data: bytes) -> np.ndarray:
    n = struct.unpack("<I", data[80:84])[0]
    if len(data) != 84 + 50 * n:
        raise ValueError(f"{len(data)} bytes for {n} triangles")
    return np.frombuffer(data[84:], dtype=[("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")])["v"].reshape(-1, 3, 3).astype(float)


def _read_obj(text: str) -> dict[str, np.ndarray]:
    """{object: its triangles}, faces fanned out."""
    v, out, cur = [], {}, None
    for ln in text.splitlines():
        p = ln.split()
        if not p:
            continue
        if p[0] == "v":
            v.append([float(x) for x in p[1:4]])
        elif p[0] == "o":
            cur = out.setdefault(" ".join(p[1:]) + f"#{len(out)}", [])
        elif p[0] == "f":
            i = [int(x.split("/")[0]) - 1 for x in p[1:]]
            cur += [(i[0], i[k], i[k + 1]) for k in range(1, len(i) - 1)]
    V = np.asarray(v)
    return {k: V[np.asarray(t)] for k, t in out.items() if t}


def _volume(t: np.ndarray) -> float:
    c = t.reshape(-1, 3).mean(0)
    a, b, d = (t[:, i] - c for i in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, d)).sum() / 6.0)


def _open_edges(t: np.ndarray, grid: float) -> int:
    """Edges of loose triangles that no neighbour walks the other way as often as they are walked; corners are joined on a grid."""
    q = np.round(t.reshape(-1, 3) / grid).astype(np.int64)
    idx = np.unique(q, axis=0, return_inverse=True)[1].reshape(-1, 3)
    f = idx[(idx[:, 0] != idx[:, 1]) & (idx[:, 1] != idx[:, 2]) & (idx[:, 2] != idx[:, 0])]
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    n = int(idx.max()) + 1
    k = np.minimum(e[:, 0], e[:, 1]) * n + np.maximum(e[:, 0], e[:, 1])
    u, where = np.unique(k, return_inverse=True)
    return int(np.abs(np.bincount(where, np.where(e[:, 0] < e[:, 1], 1, -1), len(u))).sum())


def p_meshes() -> dict:
    """Every part of every design: closed, its faces turned outward, the volume of its closed form; then the same from the STL and OBJ files read
    back. An STL of a part that is several shells (a nose cone with its shoulder) is joined shell by shell, so each stays closed."""
    from rocketstudio.design import massprops, mesh, meshfiles, model
    rows, seen = [], set()
    for name in CASES:
        d, _ = designs.case(name)
        solved = model.clone(d["rocket"])
        massprops.resolve_auto(solved)
        places = massprops.place(solved)
        by = {c["id"]: (c, p) for c, p in model.walk(solved)}
        made = [p for p in mesh.parts(d, "fine") if p.shells]
        objs = list(_read_obj(meshfiles.obj(d, units="mm")["text"]).values())
        for p, o in zip(made, objs):
            c, parent = by[p.id]
            pl = places[p.id]
            if p.notes:                                     # a part without a wall is given one, and says so: that wall is what it must hold
                c = {**c, "filled": True} if any("made solid" in n for n in p.notes) else {**c, "thickness_m": 0.0005 if "outer_radius_m" not in c else min(0.0005, 0.2 * c["outer_radius_m"])} if any("0.5 mm" in n for n in p.notes) else c
            want = mesh.analytic_volume(c, parent, pl.instances[0][0] - pl.parent_x if pl.instances else 0.0)
            faults = [mesh.edge_faults(m) for m in p.shells]
            stl = _read_stl(meshfiles.stl_part(d, p.id)["data"])
            grid = max(np.ptp(stl.reshape(-1, 3), axis=0).max(), 1.0) * 2e-6
            rows.append({"id": f"{name}/{p.name}", "type": p.type, "open_edges": sum(a for a, _ in faults), "wrong_edges": sum(b for _, b in faults), "triangles": int(sum(len(m.f) for m in p.shells)), "notes": p.notes,
                         "volume_m3": want, "volume_rel": sum(mesh.signed_volume(m) for m in p.shells) / want - 1, "stl_volume_rel": _volume(stl) * 1e-9 / want - 1,
                         "obj_volume_rel": _volume(o) * 1e-9 / (want * max(len(p.instances), 1)) - 1, "stl_open_edges": _open_edges(stl, grid)})
            seen.add(p.type)
        if len(objs) != len(made):
            raise RuntimeError(f"{name}: {len(objs)} objects in the OBJ file for {len(made)} parts")
    m = mesh.revolve([[0.0, 0.0], [0.1, 0.0], [0.1, 0.02], [0.0, 0.02]], 24)
    hole = mesh.Mesh(m.v, m.f[1:])
    planted = mesh.edge_faults(hole)[0] > 0 and _open_edges(hole.v[hole.f], 1e-6) > 0 and _open_edges(m.v[m.f], 1e-6) == 0
    return {"rows": rows, "types": sorted(seen), "planted": {"found": planted}}


def p_scene3d() -> dict:
    """The parts' boxes in the 3-D view against the side view's outlines (x along the rocket, y across): bodies and round parts by their length and
    radius at each place, flat fins by their mid-plane."""
    import base64
    from rocketstudio.design import scene, scene3d
    rows = []
    for name in CASES:
        d, ml = designs.case(name)
        a, side = scene3d.build(d), {i["id"]: i for i in scene.build(d)["side"]}
        worst, where, n = 0.0, "", 0
        for p in a["parts"]:
            it = side.get(p["id"])
            if it is None:
                continue
            v = np.concatenate([np.frombuffer(base64.b64decode(a["meshes"][k]["v"]), "<f4").reshape(-1, 6)[:, :3] for k in p["mesh"]]).astype(float)
            flat = bool(it["fins"])
            box3, box2 = [], []
            for x, y, z, phi in p["inst"]:
                if flat:                                    # the mid-plane of the fin, its outer half: the root lies inside the body
                    yy = v[:, 1] * math.cos(phi)
                    box3.append((x + v[:, 0].min(), x + v[:, 0].max(), y + (yy.max() if math.cos(phi) > 0 else yy.min())))
                elif p["type"] == "rail_button":
                    box3.append((x + v[:, 0].min(), x + v[:, 0].max(), None))
                else:
                    r = np.hypot(v[:, 1], v[:, 2]).max()
                    box3.append((x + v[:, 0].min(), x + v[:, 0].max(), y + r))
            for f in it["fins"]:
                o = np.asarray(f["outline"])
                box2.append((f["x0"] + o[:, 0].min(), f["x0"] + o[:, 0].max(), f["ly"] + (f["r"] + o[:, 1].max()) * math.cos(f["ang"])))
            shapes = it["shapes"]
            if shapes:                                      # every place of a part, its outlines (shoulders too) taken together
                lo, hi = min(q[0] for s in shapes for q in s["poly"]), max(q[0] for s in shapes for q in s["poly"])
                top = max(q[1] + i[0] for s in shapes for q in s["poly"] for i in s["inst"])
                box3 = [(min(b[0] for b in box3), max(b[1] for b in box3), None if box3[0][2] is None else max(b[2] for b in box3))]
                box2 = [(lo, hi, top)]
            if len(box2) != len(box3):
                raise RuntimeError(f"{name}/{p['name']}: {len(box3)} places in 3-D and {len(box2)} in 2-D")
            for q, r in zip(sorted(box3, key=str), sorted(box2, key=str)) if not flat else _paired(box3, box2):
                gap = max(abs(u - w) for u, w in zip(q, r) if u is not None and w is not None)
                n += 1
                if gap > worst:
                    worst, where = gap, p["name"]
        rows.append({"case": name, "places": n, "max_difference_m": worst, "where": where})
    return {"rows": rows}


def _paired(a: list, b: list) -> list:
    """Each box of a with the nearest one of b, each used once."""
    left, out = list(b), []
    for q in a:
        k = min(range(len(left)), key=lambda i: max(abs(u - w) for u, w in zip(q, left[i])))
        out.append((q, left.pop(k)))
    return out


# ----------------------------------------------------------------------------- drawings (F1, P1)

def _dxf_polylines(text: str) -> list[tuple[str, list[tuple[float, float]]]]:
    """(layer, points in the file's unit) of every POLYLINE with its VERTEX entities, read as pairs of lines."""
    ln = text.splitlines()
    out, kind, cur = [], "", None
    for code, v in ((int(ln[i]), ln[i + 1].strip()) for i in range(0, len(ln) - 1, 2)):
        if code == 0:
            kind = v
            if v == "POLYLINE":
                cur = ["", [], []]
            elif v != "VERTEX" and cur is not None:
                out.append((cur[0], list(zip(cur[1], cur[2]))))
                cur = None
        elif cur is not None and kind == "POLYLINE" and code == 8:
            cur[0] = v
        elif cur is not None and kind == "VERTEX" and code in (10, 20):
            cur[code // 10].append(float(v))
    return out


def _dxf_unit(text: str) -> float:
    m = re.search(r"\$INSUNITS\s*\n\s*70\s*\n\s*(\d+)", text)
    return {"4": 1e-3, "5": 1e-2, "6": 1.0, "1": 0.0254}[m.group(1)] if m else math.nan


def p_fin_files() -> dict:
    """The fin outlines the mass and the aerodynamics use, against the outlines in the SVG and DXF files. The SVG's page may lie anywhere, so its
    points are moved as a whole onto the outline's first point; nothing is scaled or turned."""
    from rocketstudio.design import drawfiles, drawings, massprops, mesh, model
    rows = []
    for name in CASES:
        d, _ = designs.case(name)
        solved = model.clone(d["rocket"])
        massprops.resolve_auto(solved)
        by = {c["id"]: c for c, _ in model.walk(solved)}
        for x in drawings.build(d, ("fin",)):
            c = by[x["parts"][0]["id"]]
            want = np.asarray(mesh.fin_outline(c))
            svg = drawfiles.svg(x)
            root = ET.fromstring(svg)
            box = [float(v) for v in root.get("viewBox").split()]
            true = root.get("width").endswith("mm") and root.get("height").endswith("mm") and abs(float(root.get("width")[:-2]) - box[2]) < 1e-9 and abs(float(root.get("height")[:-2]) - box[3]) < 1e-9
            cut = next(g for g in root.iter("{http://www.w3.org/2000/svg}g") if g.get("id") == "CUT")
            got = np.asarray([[float(v) for v in p.split(",")] for p in re.findall(r"-?[\d.]+(?:e-?\d+)?,-?[\d.]+(?:e-?\d+)?", cut[0].get("d"))]) * [1e-3, -1e-3]
            eq = len(got) == len(want)
            dev = float(np.abs((got - got[0]) - (want - want[0])).max()) if eq else math.nan
            rows.append({"id": f"{name}/{x['parts'][0]['name']}", "format": "svg", "points": len(want), "points_equal": eq, "max_deviation_m": dev, "true_size": bool(true)})
            text = drawfiles.dxf([x])
            pts = np.asarray(next(p for lay, p in _dxf_polylines(text) if lay == "CUT")) * _dxf_unit(text)
            eq = len(pts) == len(want)
            rows.append({"id": f"{name}/{x['parts'][0]['name']}", "format": "dxf", "points": len(want), "points_equal": eq, "max_deviation_m": float(np.abs((pts - pts[0]) - (want - want[0])).max()) if eq else math.nan})
    return {"rows": rows}


def _pdf_paths(page) -> tuple[list[dict], tuple | None]:
    """(stroked paths, the clip rectangle of the drawing) of a page: [{"pts": [[x, y], ...] in points, "width"}], every matrix applied."""
    from pypdf.generic import ContentStream
    m, stack, w, pts, out, clip, armed = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), [], 1.0, [], [], None, False

    def at(x, y):
        return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])
    for args, op in ContentStream(page.get_contents(), page.pdf).operations:
        a = [float(x) if isinstance(x, (int, float)) or hasattr(x, "as_numeric") else x for x in args]
        if op == b"q":
            stack.append((m, w))
        elif op == b"Q":
            m, w = stack.pop()
        elif op == b"cm":
            b = m
            m = (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])
        elif op == b"w":
            w = a[0]
        elif op == b"m":
            pts.append([at(a[0], a[1])])
        elif op == b"l":
            pts[-1].append(at(a[0], a[1]))
        elif op == b"c":
            pts[-1].append(at(a[4], a[5]))
        elif op == b"re":
            pts.append([at(a[0], a[1]), at(a[0] + a[2], a[1]), at(a[0] + a[2], a[1] + a[3]), at(a[0], a[1] + a[3])])
        elif op in (b"W", b"W*"):
            armed = True
        elif op in (b"S", b"s", b"B", b"b", b"B*"):
            out += [{"pts": p, "width": w} for p in pts]
            pts = []
        elif op in (b"n", b"f", b"f*"):
            if armed and pts:
                xs, ys = [q[0] for q in pts[-1]], [q[1] for q in pts[-1]]
                clip = (min(xs), min(ys), max(xs), max(ys))
            armed, pts = False, []
    return out, clip


def p_templates() -> dict:
    """The 1:1 PDF pages: the two bars on every page, the outline on the paper against the drawing's numbers (moved and turned as a whole, never
    scaled), and that every point of the drawing's lines lies inside the window of at least one page."""
    from pypdf import PdfReader
    from rocketstudio.design import drawfiles, drawings
    rows = []
    for name in ("every-part", "clustered", "freeform-fins", "l3-generic-m"):
        d, _ = designs.case(name)
        for x in drawings.build(d, ("fin", "nose", "wrap", "rings", "guide", "shroud")):
            lines = [(np.asarray(e[1]) if e[0] == "polyline" else np.asarray([[e[1], e[2]], [e[3], e[4]]])) * 1000 for e in x["entities"] if e[0] in ("polyline", "line")]
            circles = [(np.asarray([e[1], e[2]]) * 1000, e[3] * 1000) for e in x["entities"] if e[0] == "circle"]
            for paper in drawfiles.PAPERS:
                r = PdfReader(io.BytesIO(drawfiles.pdf([x], paper, "Test")))
                bars, bar_err, out_err, inside = 0, 0.0, 0.0, []
                for page in r.pages:
                    paths, clip = _pdf_paths(page)
                    # the bars: two level lines, 100 mm and 4 in, at the left margin near the foot
                    level = sorted((p["pts"] for p in paths if len(p["pts"]) == 2 and abs(p["pts"][0][1] - p["pts"][1][1]) < 1e-6 and p["pts"][0][1] < 18 * MM and abs(p["pts"][0][0] - drawfiles.MARGIN * MM) < 1e-3
                                    and abs(p["width"] - 0.25 * MM) < 1e-3), key=lambda q: q[1][0])
                    lens = [(q[1][0] - q[0][0]) / MM for q in level]
                    if len(lens) == 2:
                        bars += 1
                        bar_err = max(bar_err, abs(lens[0] - 100.0), abs(lens[1] - 101.6))
                    drawn = [np.asarray(p["pts"]) / MM for p in paths if len(p["pts"]) >= 2]
                    move = _fit(lines, circles, drawn)
                    if move is None:
                        out_err = math.nan
                        continue
                    R, t, err = move
                    out_err = max(out_err, err)
                    lo, hi = np.asarray(clip[:2]) / MM, np.asarray(clip[2:]) / MM
                    inside.append((R, t, lo, hi))
                pts = np.concatenate([_dense(q) for q in lines] + [c + rad * np.column_stack([np.cos(a), np.sin(a)]) for c, rad in circles for a in [np.linspace(0, 2 * math.pi, 181)]])
                ok = np.zeros(len(pts), bool)
                for R, t, lo, hi in inside:
                    q = pts @ R.T + t
                    ok |= ((q >= lo - 1e-3) & (q <= hi + 1e-3)).all(axis=1)              # a page is written to 1e-4 mm
                rows.append({"id": f"{name}/{x['title']}", "kind": x["kind"], "paper": paper, "pages": len(r.pages), "bars": bars, "bar_error_mm": bar_err, "outline_error_mm": out_err, "covered": bool(ok.all())})
    return {"rows": rows}


def _dense(q: np.ndarray, step: float = 1.0) -> np.ndarray:
    out = [q[:1]]
    for a, b in zip(q[:-1], q[1:]):
        n = max(int(math.dist(a, b) / step), 1)
        out.append(a + (b - a) * np.linspace(1 / n, 1, n)[:, None])
    return np.concatenate(out)


def _fit(lines, circles, drawn):
    """(rotation by 0 or 90 degrees, shift, largest error in mm) that lays the drawing's longest line on the page's path with as many points, then
    looks for every other line of the drawing among the page's paths. None when a line is missing."""
    big = max(lines, key=len) if lines else None
    key = big if big is not None else np.asarray([circles[0][0] + [circles[0][1], 0], circles[0][0] + [0, circles[0][1]]])
    for R in (np.eye(2), np.asarray([[0.0, -1.0], [1.0, 0.0]])):
        for q in drawn:
            if len(q) != len(key) and not (big is None and len(q) >= 4):
                continue
            t = q[0] - R @ key[0] if big is not None else (q.min(0) + q.max(0)) / 2 - R @ circles[0][0]
            worst = 0.0
            for ln in lines:
                w = ln @ R.T + t
                e = min((float(np.abs(p - w).max()) for p in drawn if len(p) == len(w)), default=math.inf)
                worst = max(worst, e)
            for c, rad in circles:
                w = R @ c + t
                e = min((max(abs(float(np.hypot(*(p - w).T).max()) - rad), abs(float(np.hypot(*(p - w).T).min()) - rad)) for p in drawn if len(p) >= 4), default=math.inf)
                worst = max(worst, e)
            if worst < 0.5:
                return R, t, worst
    return None


# ----------------------------------------------------------------------------- design aids and clusters (D1, C1)

def p_aids() -> dict:
    """What an aid promises, computed again for the design it proposes: the margin and the apogee of the live estimate, the motor against its tube,
    the project's limits on the rail."""
    from rocketstudio.design import aids, edit, massprops, model
    from t24_helpers import scaled_motors
    recs = scaled_motors()
    fins = []
    for name, target, way in (("elliptical-fins", 1.5, "span"), ("elliptical-fins", 2.0, "size"), ("overrides", 2.0, "span"), ("freeform-fins", 1.3, "span"), ("l2-generic-j", 2.2, "span"), ("l1-generic-h", 1.8, "size"),
                              ("three-stage-model", 1.2, "span")):
        d, ml = designs.case(name)
        a = aids.fins(d, ml, target, None, way)
        fins.append({"id": f"{name} {way}", "target_cal": target, "margin_cal": _live(edit.apply_all(d, a["commands"])[0], ml)["margin_cal"]})

    def checked(x: dict, rec: dict, o: dict) -> dict:
        d, mount = x["design"], model.find(x["design"], x["mount_id"])
        r = _live(d, aids.motor_values(rec, x["mount_id"]), launch={k: o[k] for k in ("rail_length_m", "inclination_deg", "heading_deg", "elevation_m")})
        return {"motor_fits": massprops.inner_radius(mount) * 2 >= rec["diameter_m"] and massprops.inner_radius(mount) * 2 <= rec["diameter_m"] + 0.004 and mount["length_m"] >= rec["length_m"] - 1e-9,
                "stable": 1.0 <= r["margin_cal"], "rail_exit_ok": r["apogee"]["rail_exit_speed_m_s"] >= 15.0, "margin_cal": r["margin_cal"], "apogee_m": r["apogee"]["apogee_m"],
                "rail_exit_m_s": r["apogee"]["rail_exit_speed_m_s"], "said_apogee_m": x["summary"]["apogee_m"]}
    layout = []
    for i, opt in ((5, {}), (2, {"rail_length_m": 1.8}), (11, {"payload_kg": 0.5, "margin_cal": 2.0}), (17, {"rail_length_m": 2.4, "recovery": "dual"}), (8, {"fin_count": 4, "material": "glass"})):
        x = aids.layout(recs[i], opt)
        layout.append({"id": f"{recs[i]['designation']} {json.dumps(opt)}", **checked(x, recs[i], aids.options(opt))})
    vehicle, by = [], {r["key"]: r for r in recs}
    for target, opt in ((250.0, {}), (600.0, {}), (1500.0, {"payload_kg": 0.3}), (3000.0, {"rail_length_m": 2.5})):
        for x in aids.vehicle(recs, target, opt, answers=2)["answers"]:
            vehicle.append({"id": f"{target:g} m with {by[x['motor_key']]['designation']}", "target_m": target, **checked(x, by[x["motor_key"]], aids.options(opt))})
    try:
        aids.vehicle(recs[:3], 9000.0)
        impossible = {"refused": False}
    except aids.AidError as e:
        impossible = {"refused": True, "code": e.code, "message": f"{e.message}; {e.why}; {e.fix}"}
    return {"fins": fins, "layout": layout, "vehicle": vehicle, "impossible": impossible}


def p_clusters() -> dict:
    """A cluster against the same tubes put in one by one (radial position and direction of each), with a motor in each."""
    from rocketstudio.design import massprops, model, mounts
    base, _ = designs.case("clustered")
    motor = {"launch_mass_kg": 0.05, "launch_cg_m": 0.035, "burnout_mass_kg": 0.02, "burnout_cg_m": 0.035, "length_m": 0.07, "diameter_m": 0.024}
    rows = []
    for cid, extra, feats in (("Mount of three", {"cluster_scale": 1.0, "cluster_rotation_rad": 0.0}, []), ("Mount of three", {"cluster_scale": 1.35}, ["scaled"]), ("Mount of three", {"cluster_rotation_rad": 0.7}, ["rotated"]),
                              ("Mount of five", {}, ["custom", "scaled", "rotated"]), ("Mount of five", {"radial_position_m": 0.006, "radial_direction_rad": 1.1}, ["custom", "scaled", "rotated", "radial"]),
                              ("Mount of three", {"cluster": "5-ring", "cluster_scale": 1.02, "radial_position_m": 0.004, "radial_direction_rad": 4.0}, ["scaled", "rotated", "radial"])):
        d = model.clone(base)
        c, parent = next((c, p) for c, p in model.walk(d["rocket"]) if c["name"] == cid)
        c.update(extra)
        d = model.normalize_design(d)
        c, parent = next((c, p) for c, p in model.walk(d["rocket"]) if c["name"] == cid)
        # the pattern by hand: its points, stretched, turned, moved to the cluster's own place
        pts = _pattern(c)
        s, a = c["cluster_scale"], c["cluster_rotation_rad"]
        cy, cz = c["radial_position_m"] * math.cos(c["radial_direction_rad"]), c["radial_position_m"] * math.sin(c["radial_direction_rad"])
        where = [(cy + s * (y * math.cos(a) - z * math.sin(a)), cz + s * (y * math.sin(a) + z * math.cos(a))) for y, z in pts]
        e = model.clone(d)
        q = next(p for x, p in model.walk(e["rocket"]) if x["name"] == cid)
        old = next(x for x in q["children"] if x["name"] == cid)
        q["children"] = [x for x in q["children"] if x["name"] != cid]
        for i, (y, z) in enumerate(where):
            t = copy.deepcopy(old)
            t.update(id=f"by-hand-{i}", name=f"tube {i}", cluster="single", cluster_scale=1.0, cluster_rotation_rad=0.0, radial_position_m=math.hypot(y, z), radial_direction_rad=math.atan2(z, y))
            t.pop("cluster_points", None)
            q["children"].append(t)
        # rings follow the tubes they hold: weigh both designs with the rings taken out
        for x in (d, e):
            for _, p in list(model.walk(x["rocket"])):
                if p is not None:
                    p["children"] = [k for k in p["children"] if k["type"] != "centering_ring"]
        A = massprops.compute(model.clone(d), {c["id"]: motor})
        B = massprops.compute(model.clone(e), {f"by-hand-{i}": motor for i in range(len(where))})
        la, lb = A["launch"], B["launch"]
        ia, ib = np.asarray(la["inertia_kgm2"]), np.asarray(lb["inertia_kgm2"])
        scale = float(np.abs(ib).max())
        rows.append({"id": f"{cid} {json.dumps(extra)}", "features": feats, "tubes": len(where), "mass_rel": la["mass_kg"] / lb["mass_kg"] - 1, "cg_rel": float(np.abs(np.asarray(la["cg_m"]) - np.asarray(lb["cg_m"])).max()) / A["length_m"],
                     "inertia_rel": float(np.abs(ia - ib).max()) / scale, "motors_rel": A["motors"][0]["count"] * A["motors"][0]["mass_each_kg"] / sum(m["count"] * m["mass_each_kg"] for m in B["motors"]) - 1})
    return {"rows": rows}


def _pattern(c: dict) -> list[tuple[float, float]]:
    """The points of a pattern, from its picture: a ring of touching tubes with the first one up, or the design's own points."""
    r = c["outer_radius_m"]
    if c["cluster"] == "custom":
        return [tuple(p) for p in c["cluster_points"]]
    if c["cluster"] == "3-ring":
        R, n, start = 2 * r / math.sqrt(3), 3, math.pi / 2
    elif c["cluster"] == "5-ring":
        R, n, start = r / math.sin(math.pi / 5), 5, math.pi / 2
    else:
        raise KeyError(c["cluster"])
    return [(R * math.cos(start + 2 * math.pi * k / n), R * math.sin(start + 2 * math.pi * k / n)) for k in range(n)]


# ----------------------------------------------------------------------------- budgets, parts list, checklist (B1, B2)

def p_budgets() -> dict:
    """The mass of the subsystems against the live mass, the impulse against the motors' thrust curves, the margins against the live numbers at the
    same launch site; an iteration recorded before an edit against the same iteration after it."""
    from rocketstudio.design import build as B
    from rocketstudio.design import edit, live, model, mounts
    rows = []
    site = {"rail_length_m": 1.8, "inclination_deg": 86.0, "heading_deg": 30.0, "elevation_m": 350.0}
    for name in EXAMPLES:
        d, ml = designs.case(name)
        b = B.mass_budget(d, ml)
        r = _live(d, ml, launch=site)
        imp = B.impulse_budget(d, ml)
        thrust = mounts.link(d, ml)["thrust"] if ml else []
        by_hand = sum((t1 - t0) * (f0 + f1) / 2 for (t0, f0), (t1, f1) in zip(thrust, thrust[1:]))
        burns = imp["rows"]
        single = len(burns) <= 1
        m = {x["id"]: x["value"] for x in B.margins(d, ml, None, None, site)["rows"]}
        ap = r.get("apogee") or {}
        pairs = [(m["stability"], r["margin_cal"]), (m["apogee"], ap.get("apogee_m")), (m["rail_exit"], ap.get("rail_exit_speed_m_s")), (m["max_mach"], ap.get("max_mach"))]
        want = by_hand if single else sum(x["impulse_Ns"] for x in burns)
        rows.append({"case": name, "mass_kg": b["mass_kg"], "mass_rel": sum(p["mass_kg"] for x in b["rows"] for p in x["parts"]) / r["mass"]["launch_kg"] - 1, "impulse_Ns": imp["impulse_Ns"], "burns": len(burns),
                     "impulse_rel": _rel(imp["impulse_Ns"], want) if want else 0.0, "margins_rel": max(_rel(x, y) if y else (0.0 if x is None else 1.0) for x, y in pairs),
                     "unassigned_parts": sum(1 for x in b["rows"] for p in x["parts"] if x["id"] not in {i for i, _ in B.SUBSYSTEMS})})
    d, ml = designs.case("l1-generic-h")
    first = B.record(d, ml, None, None, None, "2026-12-24", "before")
    kept = B.merged(None, {"iterations": [first]}, d)
    tube = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "body_tube")
    longer = edit.apply(d, {"op": "set", "ids": [tube["id"]], "path": "length_m", "value": tube["length_m"] * 1.3})[0]
    again = B.merged(kept, {"currency": "EUR"}, longer)
    second = B.record(longer, ml, again, None, None, "2026-12-25", "after")
    return {"rows": rows, "iterations": {"kept": bool(again["iterations"][0]["numbers"] == first["numbers"] and second["numbers"]["mass_kg"] > first["numbers"]["mass_kg"] and live.compute(model.clone(d), ml)["mass"]["launch_kg"] == first["numbers"]["mass_kg"]),
                                         "before": first["numbers"]["mass_kg"], "after": second["numbers"]["mass_kg"]}}


def p_bom() -> dict:
    """Costs and masses of the parts list added up here from the design; the CSV read back with Python's csv; the checklist's progress counted."""
    from rocketstudio.design import build as B
    from rocketstudio.design import model
    rnd, rows = random.Random(15), []
    for name in EXAMPLES + ("every-part",):
        d, ml = designs.case(name)
        comps = [(c, p) for c, p in model.walk(d["rocket"]) if c["type"] not in ("rocket", "stage", "booster", "pod_set")]
        stage_of = {}
        for s in d["rocket"]["children"]:
            for c, _ in model.walk(s):
                stage_of[c["id"]] = s["id"]
        price = {c["id"]: round(rnd.uniform(0.5, 40.0), 2) for c, _ in comps if rnd.random() < 0.8}
        extra = [{"id": "glue", "name": "Epoxy", "quantity": 2, "unit_cost": 7.35, "stage": d["rocket"]["children"][0]["id"]}, {"id": "paint", "name": "Paint", "quantity": 1.5, "unit_cost": 9.0}]
        pl = B.parts_list(d, ml, B.check({"currency": "EUR", "buy": {k: {"unit_cost": v} for k, v in price.items()}, "extra": extra}))
        from rocketstudio.design import massprops
        solved = model.clone(d["rocket"])
        massprops.resolve_auto(solved)
        n = {i: max(len(p.instances), 1) for i, p in massprops.place(solved).items()}
        sums: dict = {}
        for c, _ in comps:
            if c["id"] in price:
                sums[stage_of[c["id"]]] = sums.get(stage_of[c["id"]], 0.0) + price[c["id"]] * _pieces(c, n[c["id"]])
        sums[extra[0]["stage"]] = sums.get(extra[0]["stage"], 0.0) + 14.7
        sums[""] = 13.5
        got = {s["id"]: s["cost"] or 0.0 for s in pl["stages"]}
        back = list(csv.reader(io.StringIO(B.to_csv(pl).lstrip("\ufeff"))))
        body = back[1:1 + len(pl["rows"])]
        num = lambda s: None if s == "" else float(s)  # noqa: E731
        equal = len(back[0]) == len(body[0]) and all(num(a[4]) == r["quantity"] and num(a[6]) == r["mass_kg"] and num(a[10]) == r["unit_cost"] and num(a[11]) == r["cost"] for a, r in zip(body, pl["rows"]))
        ids = {r["id"] for r in pl["rows"]}
        rows.append({"case": name, "rows": len(pl["rows"]), "total_rel": pl["total"]["cost"] / sum(sums.values()) - 1, "stages_rel": max(_rel(got.get(k, 0.0), v) for k, v in sums.items()),
                     "mass_rel": pl["total"]["mass_kg"] / _live(d, ml)["mass"]["launch_kg"] - 1, "csv_equal": bool(equal), "every_part_listed": {c["id"] for c, _ in comps} <= ids})
    d, _ = designs.case("every-part")
    s = B.steps(d)
    done = [x["id"] for x in s["rows"][::3]]
    t = B.steps(d, B.check({"checklist": {"done": done, "own": [{"id": "a", "text": "mine", "done": True}, {"id": "b", "text": "later", "done": False}], "hidden": [s["rows"][1]["id"]]}}))
    counts = t["done"] == len(done) + 1 == sum(1 for x in t["rows"] if x["done"]) and t["total"] == s["total"] + 1 == len(t["rows"])
    return {"rows": rows, "checklist": {"counts": counts, "done": t["done"], "total": t["total"]}}


def _pieces(c: dict, places: int) -> int:
    """How many pieces of a part there are: a fin set's fins at every place the set has; everything else one at each place (a place per tube of a cluster,
    per ring, per button)."""
    return places


# ----------------------------------------------------------------------------- results that stay, numbers that did not change (N1, Z1)

class _Sidecar:
    """The app's own server in this process, with a user folder that is thrown away; `engines`: with the worker processes that solve a project."""

    def __init__(self, engines: bool = False):
        self.engines = engines

    def __enter__(self):
        import os

        from rocketstudio.api import server
        from t6_helpers import start
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.old = os.environ.get("ROCKETSTUDIO_USER_DATA")
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(Path(self.tmp.name) / "user")
        logs = Path(self.tmp.name) / "engines"
        logs.mkdir()
        engines = server.build_engines(logs, ("thermo",)) if self.engines else None
        if engines is not None:
            engines.start_all()
            if not engines.engines["thermo"].wait_ready(120.0):
                raise RuntimeError("the engine that solves the design did not start")
        self.httpd, self.sc, _ = start(Path(self.tmp.name), engines)
        self.port = self.httpd.server_port
        return self

    def __exit__(self, *_):
        import os

        from t6_helpers import stop
        stop(self.httpd)
        if self.old is None:
            os.environ.pop("ROCKETSTUDIO_USER_DATA", None)
        else:
            os.environ["ROCKETSTUDIO_USER_DATA"] = self.old
        self.tmp.cleanup()

    def ask(self, method: str, path: str, body=None):
        from t6_helpers import req
        return req(self.port, method, path, body)

    def ok(self, method: str, path: str, body=None):
        st, out = self.ask(method, path, body)
        if st not in (200, 202):
            raise RuntimeError(f"{method} {path}: {st} {json.dumps(out)[:300]}")
        return out

    def job(self, path: str, body: dict):
        from t7_helpers import wait_job
        return wait_job(self.port, self.ok("POST", path, body)["job_id"])


def p_stale() -> dict:
    """The L1 example with its design solved: each kind of edit on it, and whether the result is still current afterwards."""
    from rocketstudio.design import model
    rows = []
    with _Sidecar(engines=True) as s:
        s.ok("POST", "/v1/examples/open", {"id": "l1-generic-h"})
        if s.job("/v1/project/solve", {"module": "design"})["state"] != "done":
            raise RuntimeError("the design was not solved")
        d = s.ok("GET", "/v1/design/state")["design"]
        tube, fin = (next(c["id"] for c, _ in model.walk(d["rocket"]) if c["type"] in t) for t in (("body_tube",), ("trapezoid_fins", "freeform_fins", "elliptical_fins")))

        def current() -> bool:
            return s.sc.session.status()["modules"]["design"]["status"] == "solved"

        def edit(cmd):
            return lambda: s.ok("POST", "/v1/design/edit", {"command": cmd})

        def put(path, v, cid=tube):
            return edit({"op": "set", "ids": [cid], "path": path, "value": v})

        def build(patch):
            return lambda: s.ok("POST", "/v1/design/build/set", {"patch": patch})
        if not current():
            raise RuntimeError("the example's design is not solved")
        first = s.ok("GET", "/v1/design/build")["checklist"]["rows"][0]["id"]
        for kind, do in (("colour", put("appearance.color", "#336699")), ("texture", put("appearance.texture", "carbon")),
                         ("decal", put("appearance.decals", [{"kind": "text", "text": "RS", "color": "#ffffff", "at": 0.5, "out": 0.5, "size_m": 0.03, "side": "both"}], fin)), ("note", put("comment", "sand it")),
                         ("hide", edit({"op": "hide", "ids": [tube], "value": True})), ("lock", edit({"op": "lock", "ids": [fin], "value": True})), ("log", build({"log": [{"id": "a", "date": "2026-12-24", "text": "Cut."}]})),
                         ("budget", build({"targets": {"mass_kg": 2.0, "apogee_m": 500.0}})), ("cost", build({"buy": {tube: {"unit_cost": 5.0}}, "currency": "EUR"})),
                         ("checklist", build({"checklist": {"done": [first], "own": [], "hidden": []}})), ("iteration", lambda: s.ok("POST", "/v1/design/build/record", {"date": "2026-12-24", "name": "x"})),
                         ("length", put("length_m", 0.777))):
            do()
            rows.append({"edit": kind, "stays": current()})
    return {"rows": rows}


def p_unchanged() -> dict:
    """The examples' mass, live numbers, 2-D scene and stale hash, bit for bit, against the code T24 started from."""
    doc = json.loads(before.FILE.read_text(encoding="utf-8"))
    old = doc["cases"] if doc["system"] == before.system() else before.of_commit(doc["commit"])
    rows = [{"case": n, "what": k, "before": old[n].get(k), "now": v} for n in EXAMPLES for k, v in before.hashes(n).items()]
    return {"before_commit": doc["commit"], "system": before.system(), "same_system": doc["system"] == before.system(), "rows": rows}


# ----------------------------------------------------------------------------- the routes the page uses (A1)

def p_api() -> dict:
    """Every route once, as the page asks for it, on the L2 example; each answer checked for what it is there for."""
    import base64
    from rocketstudio.design import model
    out: dict = {}
    with _Sidecar() as s:
        ok, ask = s.ok, s.ask
        ok("POST", "/v1/examples/open", {"id": "l2-generic-j"})
        design = lambda: ok("GET", "/v1/design/state")["design"]  # noqa: E731
        live = lambda: ok("POST", "/v1/design/live", {})  # noqa: E731
        start = design()
        a = ok("POST", "/v1/design/scene3d", {})
        out["mesh"] = bool(a["meshes"]) and any(p["type"] == "motor" for p in a["parts"]) and len(a["parts"]) >= 5
        b = ok("POST", "/v1/design/scene3d", {"have": list(a["meshes"])})
        out["mesh_unchanged_kept"] = b["meshes"] == {} and [p["mesh"] for p in b["parts"]] == [p["mesh"] for p in a["parts"]]
        f = ok("POST", "/v1/design/aids/fins", {"target_cal": 2.1})
        ok("POST", "/v1/design/edit", {"commands": f["commands"]})
        out["aids_fins"] = abs(live()["margin_cal"] - 2.1) <= 0.01
        ok("POST", "/v1/project/undo", {})
        out["undo_restores"] = design() == start
        p = ok("POST", "/v1/design/aids/layout", {"motor_key": "generic:generic-h", "options": {}})
        n0 = s.sc.session.status()["undo"]
        ok("POST", "/v1/design/aids/apply", {"proposal": p["proposal"]})
        now = live()
        # the summary flies from the project's launch site, the live estimate from the strip's own: the mass and the margin are the same in both
        out["aids_layout"] = design() != start and abs(now["mass"]["launch_kg"] / p["summary"]["launch_mass_kg"] - 1) < 1e-9 and abs(now["margin_cal"] - p["summary"]["margin_cal"]) < 1e-9
        out["apply_one_undo"] = s.sc.session.status()["undo"] == n0 + 1
        ok("POST", "/v1/project/undo", {})
        out["apply_one_undo"] = out["apply_one_undo"] and design() == start
        j = s.job("/v1/design/aids/vehicle", {"target_m": 900.0, "answers": 2})
        out["aids_vehicle"] = j["state"] == "done" and bool(j["result"]["answers"]) and all(abs(x["summary"]["apogee_m"] / 900.0 - 1) <= 0.01 for x in j["result"]["answers"])
        g = ok("GET", "/v1/design/build")
        tube = next(c["id"] for c, _ in model.walk(start["rocket"]) if c["type"] == "body_tube")
        out["budget"] = abs(g["mass"]["mass_kg"] / live()["mass"]["launch_kg"] - 1) < 1e-9 and len(g["margins"]["rows"]) >= 7 and bool(g["impulse"]["rows"])
        g = ok("POST", "/v1/design/build/record", {"date": "2026-12-24", "name": "one"})
        out["iterations"] = len(g["build"]["iterations"]) == 1 and abs(g["build"]["iterations"][0]["numbers"]["mass_kg"] / g["mass"]["mass_kg"] - 1) < 1e-9
        g = ok("POST", "/v1/design/build/set", {"patch": {"buy": {tube: {"unit_cost": 4.25, "supplier": "Shop"}}, "currency": "EUR", "log": [{"id": "l", "date": "2026-12-24", "text": "Tubes came."}]}})
        out["bom"] = abs(g["parts"]["total"]["cost"] - 4.25) < 1e-9
        out["log"] = g["build"]["log"][0]["text"] == "Tubes came."
        c = ok("POST", "/v1/design/build/csv", {})
        out["bom_csv"] = c["filename"].endswith(".csv") and any("Shop" in r for r in csv.reader(io.StringIO(c["text"])))
        first = g["checklist"]["rows"][0]["id"]
        g = ok("POST", "/v1/design/build/set", {"patch": {"checklist": {"done": [first], "own": [], "hidden": []}}})
        out["checklist"] = g["checklist"]["done"] == 1
        w = ok("GET", "/v1/design/drawings")
        fin = next(x["id"] for x in w["drawings"] if x["kind"] == "fin")
        out["drawings"] = {"fin", "nose", "wrap", "guide", "side"} <= {x["kind"] for x in w["drawings"]} and "<svg" in ok("POST", "/v1/design/drawings/preview", {"id": fin})["svg"]

        def export(**k) -> bytes:
            x = ok("POST", "/v1/design/export", k)
            return base64.b64decode(x["base64"]) if "base64" in x else x["text"].encode()
        rkt, cdx = export(format="rkt"), export(format="cdx1")
        out["export_rkt"], out["export_cdx1"] = b"<RockSimDocument>" in rkt, b"<RASAeroDocument>" in cdx
        out["export_obj"] = len(_read_obj(export(format="obj").decode())) >= 5
        out["export_stl"] = len(_read_stl(export(format="stl"))) > 100
        out["export_svg"] = ET.fromstring(export(format="svg", drawings=[fin])).tag.endswith("svg")
        out["export_dxf"] = len(_dxf_polylines(export(format="dxf").decode())) >= 3
        out["export_pdf"] = export(format="pdf", paper="A4", parts_list=True)[:5] == b"%PDF-"
        length = live()["length_m"]
        kept = design()
        for k, name, data in (("import_rkt", "x.rkt", rkt), ("import_cdx1", "x.CDX1", cdx)):
            r = ok("POST", "/v1/design/import", {"name": name, "base64": base64.b64encode(data).decode()})
            out[k] = bool(r["has_design"]) and abs(live()["length_m"] / length - 1) < 1e-6 and design() != kept
            ok("POST", "/v1/project/undo", {})
            out[k] = out[k] and design() == kept
        st, e = ask("POST", "/v1/design/import", {"name": "bad.rkt", "base64": base64.b64encode(b"<!DOCTYPE x><x/>").decode()})
        out["bad_file_refused"] = st == 422 and bool(e.get("code")) and design() == kept
    return out


PARTS = [("roundtrip", p_roundtrip), ("fidelity", p_fidelity), ("hostile", p_hostile), ("meshes", p_meshes), ("scene3d", p_scene3d), ("fin_files", p_fin_files), ("templates", p_templates), ("aids", p_aids),
         ("clusters", p_clusters), ("budgets", p_budgets), ("bom", p_bom), ("stale", p_stale), ("unchanged", p_unchanged), ("api", p_api)]
