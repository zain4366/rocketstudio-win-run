"""CFD-09: a flow field as a VTK legacy file, which ParaView and VisIt open (ADR-031 decision 20).

Binary, big endian, "UNSTRUCTURED_GRID" of quadrilaterals in the x-r plane, one value per cell, SI units in the names. Format: The VTK User's Guide, 11th ed., "VTK File Formats", simple legacy format,
version 3.0. Doubles for the points, so that a small nozzle keeps its shape; 32-bit numbers for the fields, as they were worked out."""

from __future__ import annotations

import numpy as np

from . import post

QUAD = 9
CELL_FIELDS = ("pressure_Pa", "mach", "density_kg_m3", "temperature_K", "speed_m_s", "pressure_coefficient", "density_gradient")


def fields_of(flow: post.Flow) -> tuple[str, ...]:
    return (*CELL_FIELDS, *post.FIELDS_TURBULENT) if flow.case.turbulent else CELL_FIELDS


def _title(text: str) -> bytes:
    """Line 2 of the file: at most 256 characters with the line's end, plain ASCII."""
    return text.encode("ascii", "replace").replace(b"\n", b" ")[:250] + b"\n"


def dumps(flow: post.Flow, title: str) -> bytes:
    m, L = flow.case.mesh, flow.scale["length_m"]
    nj, ni = m.shape
    there = ~m.blank
    j, i = np.nonzero(there)
    quads = np.stack([j * (ni + 1) + i, j * (ni + 1) + i + 1, (j + 1) * (ni + 1) + i + 1, (j + 1) * (ni + 1) + i], axis=1)
    used, where = np.unique(quads, return_inverse=True)
    quads = where.reshape(quads.shape)
    points = np.stack([m.x.ravel()[used] * L, m.y.ravel()[used] * L, np.zeros(len(used))], axis=1)
    n = len(quads)
    out = [b"# vtk DataFile Version 3.0\n", _title(title), b"BINARY\nDATASET UNSTRUCTURED_GRID\n", f"POINTS {len(points)} double\n".encode(), points.astype(">f8").tobytes(),
           f"\nCELLS {n} {5 * n}\n".encode(), np.concatenate([np.full((n, 1), 4), quads], axis=1).astype(">i4").tobytes(), f"\nCELL_TYPES {n}\n".encode(), np.full(n, QUAD, dtype=">i4").tobytes(), f"\nCELL_DATA {n}\n".encode()]
    for k in fields_of(flow):
        out += [f"SCALARS {k} float 1\nLOOKUP_TABLE default\n".encode(), flow.field(k)[there].astype(">f4").tobytes(), b"\n"]
    v = np.stack([flow.field("axial_velocity_m_s")[there], flow.field("radial_velocity_m_s")[there], np.zeros(n)], axis=1)
    out += [f"VECTORS {post.VECTOR} float\n".encode(), v.astype(">f4").tobytes(), b"\n"]
    return b"".join(out)


def expected(flow: post.Flow) -> dict:
    """What a reader must find: cells, points, area of the cut, and for every field its smallest and largest value, mean, and a sum weighted with the cell's number (it shows a changed order)."""
    m, L = flow.case.mesh, flow.scale["length_m"]
    there = ~m.blank
    n = int(there.sum())
    corner = np.zeros((m.shape[0] + 1, m.shape[1] + 1), bool)
    for dj in (0, 1):
        for di in (0, 1):
            corner[dj:m.shape[0] + dj, di:m.shape[1] + di] |= there
    w = np.arange(1, n + 1) / n
    out = {"cells": n, "points": int(corner.sum()), "area_m2": float(flow.geo["area"].sum() * L * L), "fields": {}}

    def row(q):
        q = q.astype("f4").astype(float)
        return {"min": float(q.min()), "max": float(q.max()), "mean": float(q.mean()), "weighted": float((q * w).sum() / n)}
    for k in fields_of(flow):
        out["fields"][k] = row(flow.field(k)[there])
    u, v = flow.field("axial_velocity_m_s")[there].astype("f4").astype(float), flow.field("radial_velocity_m_s")[there].astype("f4").astype(float)
    size = np.hypot(u, v)
    out["fields"][post.VECTOR] = {"min": float(size.min()), "max": float(size.max()), "mean": float(size.mean()), "weighted": float((size * w).sum() / n)}
    return out


def title(values: dict, app: str) -> str:
    c, m = values["case"], values["mesh"]
    return f"{app} flow field: {c['name']}, {c['model_name']}, {m['cells']} cells, {values['convergence']['iterations']} iterations, {values['convergence']['words']}; {values['label']}"
