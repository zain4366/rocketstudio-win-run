"""DES-13, RPT-02 (T24): the rocket's meshes (mesh.py) as OBJ and STL files.

obj  the whole rocket or chosen parts, one object per component and one group per instance, in the rocket's own axes (x from the nose
     tip, positive aft) or nose up. Text, so a name stays with its part.
stl  binary, always millimetres (the format has no unit field; slicers read millimetres). Either one part the way it is printed (round
     parts upright on their aft end, fins flat, lugs and buttons on their foot), or the whole rocket nose up.

Shells of one part may touch or overlap (a rounded fin and its tab, a shoulder that sits inside the wall): slicers join them. A shoulder
that does not touch its cone is named in the notes, because it would print as two pieces."""

from __future__ import annotations

import io
import math
import re
import zipfile
from typing import Any, Iterable

import numpy as np

from . import mesh as M

UNITS = {"mm": 1000.0, "cm": 100.0, "m": 1.0, "in": 1.0 / 0.0254}
NOT_PRINTED = ("parachute", "streamer", "shock_cord", "mass_component")


class MeshFileError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix = code, message, why, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": ""}


def _nose_up(v: np.ndarray, length: float) -> np.ndarray:
    """A half turn away from the rocket's axes: z up from the aft end. No mirroring."""
    return np.column_stack([v[:, 1], -v[:, 2], length - v[:, 0]])


def slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", name or "").strip("-").lower()[:60]
    return s or "part"


def _comment(text: str) -> str:
    return "".join(ch if ch.isprintable() else " " for ch in text)[:200]


def notes_of(parts: Iterable[M.Part]) -> list[str]:
    out = [f"{p.name}: {n}" for p in parts for n in p.notes]
    for p in parts:
        if p.type in ("nose_cone", "transition") and len(p.shells) > 1:
            out.append(f"{p.name}: its shoulder does not touch its wall (it is narrower than the inside), so it would print as separate pieces; "
                       "a thicker wall or a filled part joins them")
    return out


def _chosen(design: dict, ids: list[str] | None) -> list[M.Part]:
    parts = [p for p in M.parts(design, "fine", ids=set(ids) if ids else None) if p.shells]
    if not parts:
        raise MeshFileError("NO_SHAPE", "there is nothing to write", "no chosen part has a solid shape" if ids else "the rocket has no part with a size",
                            "choose a body part, a fin set or an inner part" if ids else "add a body part first")
    return parts


def obj(design: dict, ids: list[str] | None = None, units: str = "mm", nose_up: bool = False) -> dict[str, Any]:
    """{text, objects, triangles, notes}: the parts where they sit in the rocket."""
    if units not in UNITS:
        raise MeshFileError("BAD_UNIT", f"unknown unit {str(units)[:10]!r}", fix=", ".join(UNITS))
    parts = _chosen(design, ids)
    k = UNITS[units]
    from . import massprops as mp
    from . import model
    rocket = model.clone(design["rocket"])
    mp.resolve_auto(rocket)
    length = mp.rocket_length({"rocket": rocket}, mp.place(rocket))
    out = io.StringIO()
    out.write(f"# {_comment(design['rocket'].get('name') or 'rocket')}\n# units: {units}; axes: "
              + ("z up from the aft end" if nose_up else "x from the nose tip, positive aft; z up") + "\n")
    at, tri = 1, 0
    for p in parts:
        out.write(f"o {_comment(p.name).replace(' ', '_')}\n")
        for i, inst in enumerate(p.instances):
            out.write(f"g {slug(p.name)}_{i + 1}\n")
            for s in p.shells:
                m = M.placed(s, inst)
                v = (_nose_up(m.v, length) if nose_up else m.v) * k
                out.write("".join(f"v {a:.6f} {b:.6f} {c:.6f}\n" for a, b, c in v.tolist()))
                out.write("".join(f"f {a} {b} {c}\n" for a, b, c in (m.f + at).tolist()))
                at += len(v)
                tri += len(m.f)
    return {"text": out.getvalue(), "objects": len(parts), "triangles": tri, "notes": notes_of(parts)}


def stl_bytes(triangles: np.ndarray, title: str = "") -> bytes:
    """A binary STL of (n, 3, 3) corner points in millimetres."""
    t = np.asarray(triangles, dtype="<f4")
    d = t.astype(float)
    n = np.cross(d[:, 1] - d[:, 0], d[:, 2] - d[:, 0])
    ln = np.linalg.norm(n, axis=1)
    keep = ln > 0
    rec = np.zeros(int(keep.sum()), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"] = n[keep] / ln[keep][:, None]
    rec["v"] = t[keep]
    head = ("binary STL, millimetres. " + _comment(title)).encode("ascii", "replace")[:80].ljust(80, b" ")
    return head + np.uint32(len(rec)).astype("<u4").tobytes() + rec.tobytes()


def _printed(p: M.Part) -> np.ndarray:
    """One instance of a part as it lies on the print bed: triangles in millimetres, z from 0."""
    v = [s.v for s in p.shells]
    if p.type in M.FLAT_FINS:
        turn = [x.copy() for x in v]
    elif p.type in ("rail_button", "add_on"):
        turn = [np.column_stack([x[:, 0], -x[:, 2], x[:, 1]]) for x in v]
    else:
        turn = [_nose_up(x, 0.0) for x in v]
    lo = np.min([x.min(axis=0) for x in turn], axis=0)
    hi = np.max([x.max(axis=0) for x in turn], axis=0)
    shift = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
    return np.concatenate([(x - shift)[s.f] for x, s in zip(turn, p.shells)]) * 1000.0


def stl_part(design: dict, cid: str) -> dict[str, Any]:
    """{data, name, triangles, size_mm, notes}: one part, once, ready to print."""
    p = _chosen(design, [cid])[0]
    t = _printed(p)
    size = (t.reshape(-1, 3).max(axis=0) - t.reshape(-1, 3).min(axis=0)).tolist()
    n = len(p.instances)
    notes = notes_of([p]) + ([f"{p.name}: the rocket has {n} of them; the file holds one"] if n > 1 else [])
    return {"data": stl_bytes(t, p.name), "name": p.name, "triangles": int(len(t)), "size_mm": size, "count": n, "notes": notes}


def stl_rocket(design: dict, ids: list[str] | None = None) -> dict[str, Any]:
    """The assembled rocket (or the chosen parts in their places), nose up, standing at z = 0."""
    parts = _chosen(design, ids)
    tris = np.concatenate([M.placed(s, i).v[s.f] for p in parts for i in p.instances for s in p.shells])
    x1 = float(tris[..., 0].max())
    v = _nose_up(tris.reshape(-1, 3), x1).reshape(-1, 3, 3) * 1000.0
    size = (v.reshape(-1, 3).max(axis=0) - v.reshape(-1, 3).min(axis=0)).tolist()
    return {"data": stl_bytes(v, design["rocket"].get("name") or ""), "triangles": int(len(v)), "size_mm": size, "notes": notes_of(parts)}


def stl_zip(design: dict) -> dict[str, Any]:
    """Every solid part as its own print-ready STL, in one zip."""
    parts = _chosen(design, None)
    buf, names, notes = io.BytesIO(), [], []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, p in enumerate(parts):
            n = len(p.instances)
            name = f"{i + 1:02d}-{slug(p.name)}" + (f"-x{n}" if n > 1 else "") + ".stl"
            info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))             # no clock in the file: the same rocket gives the same bytes
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, stl_bytes(_printed(p), p.name))
            names.append(name)
    notes += notes_of(parts)
    return {"data": buf.getvalue(), "files": names, "notes": notes}


def material_grams(design: dict, cid: str) -> float:
    """The mass of one printed instance with the part's own material (kg from the design's density): for the page's hint."""
    from . import massprops as mp
    from . import model
    c = model.find(design, cid)
    rho = mp._density((c or {}).get("material"))
    p = _chosen(design, [cid])[0]
    return float(sum(M.signed_volume(s) for s in p.shells) * rho * 1000.0) if math.isfinite(rho) else 0.0
