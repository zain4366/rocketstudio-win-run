"""T13: the 2-D side and back views to scale (DES-08, UX-RD3): every outline agrees with the model (verify_T13 V1 runs
the same comparison in tools/run_T13.py); fins carry the data the rotation dial needs; hidden parts are flagged; the
motor is drawn where the mount puts it."""

from __future__ import annotations

import copy
import math

import pytest

from rocketstudio.design import edit, massprops, model, mounts, scene
from t13_helpers import big, ml_inputs, two_stage


def compare(design: dict) -> tuple[int, float]:
    """(dimensions compared, worst difference in m) between the scene and the model."""
    d = copy.deepcopy(design)
    massprops.resolve_auto(d["rocket"])
    places = massprops.place(d["rocket"])
    s = scene.build(design)
    side = {it["id"]: it for it in s["side"]}
    back = {it["id"]: it for it in s["back"]}
    n, worst = 0, 0.0

    def chk(a, b):
        nonlocal n, worst
        n += 1
        worst = max(worst, abs(float(a) - float(b)))

    chk(s["length_m"], massprops.rocket_length(d, places))
    for c, parent in model.walk(d["rocket"]):
        if c["id"] not in side:
            continue
        it, pl = side[c["id"]], places[c["id"]]
        x0 = pl.instances[0][0]
        t = c["type"]
        if t in model.BODY_TYPES:
            poly = it["shapes"][0]["poly"]
            chk(min(p[0] for p in poly), x0)
            chk(max(p[0] for p in poly), x0 + c["length_m"])
            r_end = massprops.aft_radius(c)
            chk(max(abs(p[1]) for p in poly if abs(p[0] - (x0 + c["length_m"])) < 1e-12), r_end)
            chk(back[c["id"]]["circles"][0][2], max(abs(p[1]) for p in poly))
        elif t in ("trapezoid_fins", "elliptical_fins", "freeform_fins"):
            pf = massprops.fin_planform(c)
            assert len(it["fins"]) == len(pl.instances) == c["fin_count"] * (len(pl.instances) // c["fin_count"])
            f = it["fins"][0]
            chk(f["x0"], x0)
            chk(max(p[1] for p in f["outline"]), pf.span)
            root = [p[0] for p in f["outline"] if abs(p[1]) <= 1e-12 * pf.span]     # an ellipse ends at y ~ 1e-18
            chk(max(root) - min(root), pf.root_chord)
            chk(f["r"], massprops.outer_radius_at(parent, max(x0 - pl.parent_x, 0.0)))
            angs = sorted(round(g["ang"], 12) for g in it["fins"][: c["fin_count"]])
            chk(angs[1] - angs[0], 2 * math.pi / c["fin_count"])
            if t == "trapezoid_fins":
                tip = [p for p in f["outline"] if abs(p[1] - c["span_m"]) < 1e-15]
                chk(min(p[0] for p in tip), c["sweep_m"])
                chk(max(p[0] for p in tip) - min(p[0] for p in tip), c["tip_chord_m"])
            chk(back[c["id"]]["fins"][0]["span"], pf.span)
        elif t in ("inner_tube", "tube_coupler", "centering_ring", "bulkhead", "engine_block"):
            poly = it["shapes"][0]["poly"]
            chk(min(p[0] for p in poly), x0)
            chk(max(p[0] for p in poly) - min(p[0] for p in poly), c["length_m"])
            chk(max(p[1] for p in poly), c["outer_radius_m"])
    return n, worst


@pytest.mark.parametrize("make", [edit.starter, two_stage, big])
def test_DES_08_views_to_scale(make):
    n, worst = compare(make())
    assert n > 10 and worst <= 1e-9, (n, worst)


def test_DES_08_scene_items_and_rotation_data():
    d = big()
    s = scene.build(d)
    assert s["components"] >= 200 and len(s["side"]) >= 200 and len(s["back"]) >= 200
    for it in s["side"]:
        assert it["x1"] >= it["x0"] and (it["shapes"] or it["fins"])
        for f in it["fins"]:
            assert set(f) == {"x0", "r", "ang", "ly", "lz", "outline"}


def test_UX_RD1_hidden_parts_are_flagged_not_dropped():
    d = edit.starter()
    fins = next(c["id"] for c, _ in model.walk(d["rocket"]) if c["type"] == "trapezoid_fins")
    d2, _ = edit.apply(d, {"op": "hide", "ids": [fins], "value": True})
    s = scene.build(d2)
    assert next(it for it in s["side"] if it["id"] == fins)["hidden"] is True


def test_DES_08_motor_drawn_at_the_mount():
    d = edit.starter()
    link = mounts.link(d, mounts.solved_configurations(ml_inputs(d)))
    s = scene.build(d, link["motors"])
    mot = next(it for it in s["side"] if it["kind"] == "motor")
    mount = next(it for it in s["side"] if it["type"] == "inner_tube")
    assert abs(mot["x1"] - mount["x1"]) < 1e-12
    assert abs((mot["x1"] - mot["x0"]) - link["motors"][next(iter(link["motors"]))]["length_m"]) < 1e-12
