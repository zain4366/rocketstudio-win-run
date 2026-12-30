"""T28: what a finished flow says (CFD-06, CFD-07, CFD-09, CFD-10) and the VTK file."""

from __future__ import annotations

import math
import struct

import numpy as np
import pytest

from rocketstudio.cfd_host import vtk as V
from t28_helpers import GAS, M_, RT, finished, flow_of, post


def test_the_stored_field_comes_back_bit_for_bit():
    f = flow_of()
    there = ~f.case.mesh.blank
    again = post.decode(post.encode(f.W, there), there)
    assert np.array_equal(again[there].astype("f4"), f.W[there].astype("f4"))
    with pytest.raises(ValueError):
        post.decode({**post.encode(f.W, there), "cells": 5}, there)


def test_the_fields_fit_together():
    f = flow_of(domain="nozzle_plume", iterations=300)
    q = {k: f.field(k) for k in post.FIELDS}
    there = ~f.case.mesh.blank
    assert all(np.isnan(a[~there]).all() and np.isfinite(a[there]).all() for a in q.values())
    r = f.gas.r_specific
    assert np.allclose(q["pressure_Pa"][there], (q["density_kg_m3"] * r * q["temperature_K"])[there], rtol=1e-12)
    assert np.allclose(q["mach"][there], (q["speed_m_s"] / np.sqrt(1.2 * r * q["temperature_K"]))[there], rtol=1e-9)
    assert np.allclose(np.hypot(q["axial_velocity_m_s"], q["radial_velocity_m_s"])[there], q["speed_m_s"][there])
    with pytest.raises(KeyError):
        f.field("vorticity")


def test_a_probe_reads_the_cell_it_is_in():
    f = flow_of(domain="nozzle_plume", iterations=300)
    g, L = f.geo, f.scale["length_m"]
    for j, i in ((0, 0), (3, 20), (f.case.mesh.shape[0] - 1, f.case.mesh.shape[1] - 1)):
        x, r = g["cx"][j, i] * L, g["cy"][j, i] * L
        p = f.probe(float(x), float(r))
        assert p["cell"] == [j, i] and p["values"]["mach"] == f.field("mach")[j, i] and f.probe(float(x), float(-r))["cell"] == [j, i]
    assert f.probe(-1.0, 0.0) is None and f.probe(0.0, 1.5 * RT) is None


def test_a_line_leaves_out_what_is_outside_the_gas():
    f = flow_of(domain="nozzle_plume", iterations=300)
    x = 0.5 * f.case.mesh.x[0, f.case.mesh.i_exit] * f.scale["length_m"]
    out = f.line((x, 0.0), (x, 5 * RT), 101)
    p = out["fields"]["pressure_Pa"]
    assert p[0] > 0 and p[-1] is None and out["distance_m"][-1] == pytest.approx(5 * RT) and set(out["fields"]) == set(post.FIELDS)


def test_streamlines_start_where_equal_flow_starts():
    f = flow_of()
    lines = f.streamlines(4)
    r0 = f.case.mesh.y[-1, 0] * f.scale["length_m"]
    assert len(lines) == 4 and [ln[0][1] / r0 for ln in lines] == pytest.approx([0.125, 0.375, 0.625, 0.875], abs=0.03)
    assert all(b[0] > a[0] for ln in lines for a, b in zip(ln, ln[1:]))


def test_the_forces_of_the_parts_add_up_to_the_thrust():
    for kw in ({}, {"model": "laminar"}):
        v = finished(**kw)
        rows = {r["id"]: r["axial_N"] for r in v["forces"]["rows"]}
        parts = sum(q for k, q in rows.items() if k != "total")
        assert parts == pytest.approx(rows["total"], rel=1e-9) and rows["total"] == pytest.approx(v["exit"]["thrust_N"], rel=0.02)
        assert ("friction" in rows) == (kw.get("model") == "laminar") and rows["ambient"] == pytest.approx(-101325 * math.pi * (2 * RT) ** 2, rel=1e-4)
    assert rows["friction"] < 0


def test_the_numbers_of_the_exit_belong_together():
    v = finished()
    x, one = v["exit"], v["one_dimensional"]
    assert x["isp_vac_s"] == pytest.approx(x["thrust_vac_N"] / x["mdot_kg_s"] / 9.80665) and x["thrust_N"] == pytest.approx(x["thrust_vac_N"] - 101325 * math.pi * (2 * RT) ** 2, rel=1e-4)
    assert one["mdot_kg_s"] == pytest.approx(5e6 * math.pi * RT ** 2 / GAS.cstar_m_s, rel=1e-6) and x["mdot_kg_s"] == pytest.approx(one["mdot_kg_s"], rel=0.02)
    assert x["mach"] == pytest.approx(one["mach"], rel=0.05) and one["divergence_factor"] == 0.99


def test_before_the_gas_reaches_the_exit_there_is_no_specific_impulse():
    from rocketstudio.cfd_host import case as C
    from t28_helpers import simple
    c = C.nozzle_case(simple(), GAS, cells=2000, domain="nozzle", t_end_s=1e-6)
    W = M_.primitive(c.U0, c.gamma)
    x = post.Flow(c, W, GAS).exit()
    assert x["isp_s"] is None and x["isp_vac_s"] is None and x["mach"] == pytest.approx(0, abs=1e-9) and abs(x["thrust_N"]) < 1.0 and math.isfinite(x["velocity_m_s"])


def test_screening_names_the_place_and_the_criteria():
    rows = {r["where"]: r for r in finished()["screening"]}
    assert {"throat", "exit"} <= rows.keys() and rows["throat"]["label"] == "Throat" and rows["exit"]["criteria"] and all(r["badge"] == "ESTIMATE" for r in rows.values())
    assert rows["exit"]["pressure_over_ambient"] == pytest.approx(rows["exit"]["pressure_Pa"] / 101325.0) and not rows["exit"]["separates"]


def _read(raw: bytes) -> dict:
    """The file by the words in it (VTK File Formats, simple legacy format, version 3.0)."""
    out, at = {"fields": {}}, 0

    def line():
        nonlocal at
        end = raw.index(b"\n", at)
        s, at = raw[at:end].decode("ascii"), end + 1
        return s
    assert line() == "# vtk DataFile Version 3.0" and len(line()) <= 255 and line() == "BINARY" and line() == "DATASET UNSTRUCTURED_GRID"

    def block(kind, n):
        nonlocal at
        a = np.frombuffer(raw, kind, n, at)
        at += a.nbytes
        return a
    n = int(line().split()[1])
    out["points"] = block(">f8", 3 * n).reshape(n, 3)
    line()
    _, n, size = line().split()
    out["cells"] = block(">i4", int(size)).reshape(int(n), 5)
    line()
    k = int(line().split()[1])
    out["types"] = block(">i4", k)
    line()
    assert line() == f"CELL_DATA {k}"
    while at < len(raw):
        w = line().split()
        if w[0] == "SCALARS":
            assert line() == "LOOKUP_TABLE default"
            out["fields"][w[1]] = block(">f4", k)
        else:
            assert w[0] == "VECTORS"
            out["fields"][w[1]] = block(">f4", 3 * k).reshape(k, 3)
        line()
    return out


def test_the_vtk_file_holds_the_mesh_and_every_field():
    f = flow_of(domain="nozzle_plume", iterations=300)
    d, want = _read(V.dumps(f, "flow")), V.expected(f)
    assert len(d["cells"]) == want["cells"] == f.case.mesh.cells and len(d["points"]) == want["points"] and (d["cells"][:, 0] == 4).all() and (d["types"] == 9).all()
    p = d["points"][d["cells"][:, 1:]]
    q = np.roll(p, -1, axis=1)
    area = 0.5 * (p[..., 0] * q[..., 1] - q[..., 0] * p[..., 1]).sum(axis=1)
    assert (area > 0).all() and area.sum() == pytest.approx(want["area_m2"], rel=1e-9)
    assert set(d["fields"]) == {*V.CELL_FIELDS, post.VECTOR}
    for k in V.CELL_FIELDS:
        assert float(d["fields"][k].min()) == want["fields"][k]["min"] and np.array_equal(d["fields"][k].astype("f4"), f.field(k)[~f.case.mesh.blank].astype("f4"))


def test_a_long_or_foreign_title_keeps_the_file_readable():
    f = flow_of()
    raw = V.dumps(f, "Düse\n" * 200)
    second = raw.split(b"\n")[1]
    assert len(second) <= 255 and second.isascii() and raw.split(b"\n")[2] == b"BINARY"
    assert struct.pack(">i", 4) in raw
