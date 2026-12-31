"""T27: the nozzle as a solid, the STL and the STEP file (nozzle/solid.py, io/step_min.py; NOZ-05, NOZ-06). FreeCAD's own reading of the files: tools/run_T27.py freecad."""

from __future__ import annotations

import math
import re
import struct
from collections import Counter

import numpy as np
import pytest
from rocketstudio.io import step_min
from rocketstudio.nozzle import contour, module, solid

KINDS = {"conical": {"half_angle_rad": math.radians(15.0)}, "bell": {}, "tic": {"gamma": 1.25}, "moc": {"gamma": 1.25}}


def values(kind, **more):
    return module.contour_values(contour.build({"type": kind, "throat_diameter_m": 0.02, "exit_diameter_m": 0.06, **KINDS[kind], **more}))


def stl(raw):
    n = struct.unpack("<I", raw[80:84])[0]
    assert len(raw) == 84 + 50 * n
    return np.frombuffer(raw, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84)["v"].astype(float)


def edge_uses(t):
    k = np.unique(t.reshape(-1, 3), axis=0, return_inverse=True)[1].reshape(-1, 3)
    c = Counter()
    for a, b in ((0, 1), (1, 2), (2, 0)):
        c.update(map(tuple, np.sort(k[:, (a, b)], axis=1).tolist()))
    return set(c.values())


@pytest.mark.parametrize("kind", list(KINDS))
@pytest.mark.parametrize("what", ["gas", "wall"])
def test_stl_is_closed_and_has_the_sizes(kind, what):
    v, opt = values(kind), {"what": what, "wall": 0.003 if what == "wall" else None}
    raw = solid.to_stl(v, **opt)
    t = stl(raw)
    assert edge_uses(t) == {2} and b" mm" in raw[:80] and not raw[:5] == b"solid"
    d, p = solid.dimensions(v, **opt), t.reshape(-1, 3)
    assert np.ptp(p[:, 0]) == pytest.approx(1e3 * d["length_m"], rel=1e-5) and 2 * np.max(np.hypot(p[:, 1], p[:, 2])) == pytest.approx(1e3 * d["largest_diameter_m"], rel=1e-3)
    vol = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6
    assert vol > 0 and vol * 1e-9 == pytest.approx(solid.volume(solid.mesh(v, **opt)), rel=1e-5)


def test_volume_of_a_cone_with_its_arcs():
    """Frustum, two throat arcs and the straight convergent, by closed forms: pi times the integral of r squared."""
    rt, re, half, up, down, conv = 0.01, 0.03, math.radians(15.0), 1.5 * 0.01, 0.382 * 0.01, math.radians(45.0)
    v = values("conical", upstream_radius_ratio=1.5, downstream_radius_ratio=0.382, convergent_half_angle_rad=conv, inlet_diameter_m=0.05)

    def arc(radius, angle):                                               # r = rt + R - R cos(a), dx = R cos(a) da
        c, n = rt + radius, 20000
        a = (np.arange(n) + 0.5) * angle / n
        return float(np.sum((c - radius * np.cos(a)) ** 2 * radius * np.cos(a)) * angle / n)

    def frustum(r1, r2, angle):
        return (r2 ** 3 - r1 ** 3) / (3 * math.tan(angle))
    ru, rd = rt + up * (1 - math.cos(conv)), rt + down * (1 - math.cos(half))
    exact = math.pi * (arc(up, conv) + frustum(ru, 0.025, conv) + arc(down, half) + frustum(rd, re, half))
    assert solid.volume(solid.mesh(v)) == pytest.approx(exact, rel=1e-3)
    # the chamber adds a plain cylinder
    assert solid.volume(solid.mesh(v, chamber=0.1)) - solid.volume(solid.mesh(v)) == pytest.approx(math.pi * 0.025 ** 2 * 0.1, rel=1e-3)


@pytest.mark.parametrize("kind", list(KINDS))
def test_the_wall_has_one_thickness(kind):
    v = values(kind)
    inner, outer = solid.loop(v)[1:-1], solid.loop(v, what="wall", wall=0.004)
    far = outer[: len(outer) - len(inner)]
    middle = far[(far[:, 0] > inner[0, 0] + 0.008) & (far[:, 0] < inner[-1, 0] - 0.008)]
    # distance from the outside to the inner line, measured to its segments
    a, b = inner[:-1], inner[1:]
    ab = b - a
    s = np.clip(np.einsum("nij,ij->ni", middle[:, None, :] - a[None], ab) / np.einsum("ij,ij->i", ab, ab), 0, 1)
    gap = np.min(np.linalg.norm(middle[:, None, :] - (a[None] + s[..., None] * ab[None]), axis=2), axis=1)
    assert np.all(np.abs(gap - 0.004) < 0.004 * 0.01), (gap.min(), gap.max())


@pytest.mark.parametrize(("opt", "code"), [({"what": "wall"}, "WALL_NEEDED"), ({"what": "wall", "wall": 0.0}, "WALL_NEEDED"), ({"what": "wall", "wall": float("nan")}, "WALL_NEEDED"), ({"what": "block"}, "BAD_SOLID"), ({"chamber": -0.1}, "BAD_VALUE")])
def test_solids_that_cannot_be(opt, code):
    with pytest.raises(solid.SolidError) as e:
        solid.to_step(values("conical"), **opt)
    assert e.value.as_dict()["code"] == code and e.value.as_dict()["message"]


@pytest.mark.parametrize("kind", list(KINDS))
@pytest.mark.parametrize("opt", [{}, {"what": "wall", "wall": 0.003}, {"chamber": 0.05}])
def test_step_file_holds_together(kind, opt):
    text = solid.to_step(values(kind), **opt)
    assert text.startswith("ISO-10303-21;\nHEADER;") and text.rstrip().endswith("END-ISO-10303-21;") and "AUTOMOTIVE_DESIGN" in text and "SI_UNIT(.MILLI.,.METRE.)" in text
    lines = re.findall(r"^#(\d+) = (.*);$", text, re.M)
    ids = [int(a) for a, _ in lines]
    assert len(ids) > 30
    assert len(ids) == len(set(ids)) and {int(x) for _, body in lines for x in re.findall(r"#(\d+)", re.sub(r"'[^']*'", "", body))} <= set(ids)          # every reference is there
    assert text.count("MANIFOLD_SOLID_BREP") == 1 and text.count("CLOSED_SHELL") == 1 and all(ord(c) < 128 for c in text)
    # each edge carries two faces, once each way
    edges = re.findall(r"ORIENTED_EDGE\('',\*,\*,#(\d+),(\.[TF]\.)\)", text)
    assert edges and set(Counter(e for e, _ in edges).values()) == {2} and set(Counter(edges).values()) == {1}
    assert solid.to_step(values(kind), **opt) == text                                                                                                   # no date, no machine: the same file each time


def test_step_writer_refuses_what_is_no_profile():
    with pytest.raises(step_min.StepError):
        step_min.revolved([], name="nothing")
    with pytest.raises(step_min.StepError):
        step_min.revolved([("line", (0.0, 0.01), (0.1, -0.01)), ("line", (0.1, -0.01), (0.0, 0.01))], name="below the axis")
