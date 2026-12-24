"""T24: 3-D meshes and mesh files (UX-RD4, DES-13): closed, oriented, of the right volume; the 3-D page's scene sends a mesh once."""

from __future__ import annotations

import base64
import io
import struct
import zipfile

import numpy as np
import pytest

from t24_helpers import designs
from rocketstudio.design import edit, massprops, mesh, meshfiles, model, scene, scene3d


@pytest.mark.parametrize("name", ["every-part", "pods", "clustered", "freeform-fins"])
def test_every_part_is_a_closed_surface_of_its_analytic_volume(name):
    d, _ = designs.case(name)
    n = 0
    solved = model.clone(d["rocket"])
    massprops.resolve_auto(solved)
    by = {c["id"]: (c, p) for c, p in model.walk(solved)}
    for p in mesh.parts(d, "fine"):
        if not p.shells:
            continue
        for m in p.shells:
            assert mesh.edge_faults(m) == (0, 0), p.name
        c, parent = by[p.id]
        want = mesh.analytic_volume(c, parent, 0.0)
        if p.type != "add_on":                                                    # an add-on's volume depends on where it sits: run_T24 measures it
            assert abs(sum(mesh.signed_volume(m) for m in p.shells) / want - 1) < 5e-3, (p.name, want)
            n += 1
    assert n >= 3


def test_a_hole_in_a_mesh_is_found():
    m = mesh.revolve([[0.0, 0.0], [0.1, 0.0], [0.1, 0.02], [0.0, 0.02]], 24)
    assert mesh.edge_faults(m) == (0, 0)
    assert mesh.edge_faults(mesh.Mesh(m.v, m.f[1:]))[0] == 3
    f = m.f.copy()
    f[0] = f[0][::-1]
    assert mesh.edge_faults(mesh.Mesh(m.v, f))[1] > 0


def test_the_scene_sends_a_mesh_once_and_colours_change_no_mesh():
    d, _ = designs.case("every-part")
    a = scene3d.build(d)
    assert a["meshes"] and {k for p in a["parts"] for k in p["mesh"]} == set(a["meshes"])
    b = scene3d.build(d, None, set(a["meshes"]))
    assert not b["meshes"] and [p["mesh"] for p in b["parts"]] == [p["mesh"] for p in a["parts"]]
    t = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "body_tube")
    painted = edit.apply(d, {"op": "set", "ids": [t["id"]], "path": "appearance.color", "value": "#ff8800"})[0]
    assert not scene3d.build(painted, None, set(a["meshes"]))["meshes"]
    longer = edit.apply(d, {"op": "set", "ids": [t["id"]], "path": "length_m", "value": t["length_m"] + 0.01})[0]
    assert len(scene3d.build(longer, None, set(a["meshes"]))["meshes"]) >= 1


def test_the_3d_scene_and_the_2d_view_place_parts_alike():
    d, _ = designs.case("pods")
    a = scene3d.build(d)
    side = {i["id"]: i for i in scene.build(d)["side"]}
    for p in a["parts"]:
        if p["kind"] != "body":
            continue
        box = np.array([a["meshes"][k]["box"] for k in p["mesh"]])
        x0 = min(i[0] for i in p["inst"]) + box[:, 0].min()
        assert x0 == pytest.approx(min(q[0] for s in side[p["id"]]["shapes"] for q in s["poly"]), abs=1e-4)


def _stl(data: bytes) -> np.ndarray:
    n = struct.unpack("<I", data[80:84])[0]
    assert len(data) == 84 + 50 * n
    r = np.frombuffer(data[84:], dtype=[("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")])
    return r["v"].reshape(-1, 3, 3).astype(float)


def test_stl_files_are_in_millimetres_and_hold_the_part():
    d, _ = designs.case("every-part")
    t = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "body_tube")
    x = meshfiles.stl_part(d, t["id"])
    v = _stl(x["data"])
    size = np.sort(v.reshape(-1, 3).max(0) - v.reshape(-1, 3).min(0))
    assert size[-1] == pytest.approx(max(t["length_m"], 2 * t["outer_radius_m"]) * 1000, rel=1e-3)
    assert x["data"][:5] != b"solid"                                              # a binary file must not start as a text one
    z = zipfile.ZipFile(io.BytesIO(meshfiles.stl_zip(d)["data"]))
    assert len(z.namelist()) >= 10 and len(set(z.namelist())) == len(z.namelist())


def test_fins_without_a_thickness_are_made_and_the_file_says_so():
    d, _ = designs.case("elliptical-fins")
    f = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "elliptical_fins")
    d = edit.apply(d, {"op": "set", "ids": [f["id"]], "path": "thickness_m", "value": 0.0})[0]
    p = next(p for p in mesh.parts(d, "fine") if p.id == f["id"])
    assert np.ptp(p.shells[0].v[:, 2]) == pytest.approx(0.0005) and any("no thickness" in n for n in p.notes)
    assert any(f["name"] in n and "no thickness" in n for n in meshfiles.obj(d)["notes"])


def test_obj_file_has_one_object_per_part_and_no_line_a_name_could_break():
    d, _ = designs.case("clustered")
    t = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "body_tube")
    d = edit.apply(d, {"op": "set", "ids": [t["id"]], "path": "name", "value": "tube\nv 0 0 0"})[0]
    x = meshfiles.obj(d)
    lines = x["text"].splitlines()
    assert sum(ln.startswith("o ") for ln in lines) == x["objects"]
    nv = sum(ln.startswith("v ") for ln in lines)
    top = max(int(tok.split("/")[0]) for ln in lines if ln.startswith("f ") for tok in ln.split()[1:])
    assert top == nv


def test_payload_arrays_match_their_boxes():
    d, _ = designs.case("elliptical-fins")
    for m in scene3d.build(d)["meshes"].values():
        v = np.frombuffer(base64.b64decode(m["v"]), "<f4").reshape(-1, 6)
        i = np.frombuffer(base64.b64decode(m["i"]), "<u4" if m["i32"] else "<u2")
        assert i.max() < len(v) and len(i) % 3 == 0
        assert np.allclose(np.linalg.norm(v[:, 3:], axis=1), 1, atol=1e-3)
        assert np.allclose(np.r_[v[:, :3].min(0), v[:, :3].max(0)], m["box"], atol=1e-6)
