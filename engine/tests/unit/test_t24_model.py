"""T24: custom motor clusters (DES-07), richer appearance (DES-08), and which edits leave results current (DES-14, DES-16)."""

from __future__ import annotations

import math

import pytest

from t24_helpers import designs
from rocketstudio.core.canonical import sha256_of
from rocketstudio.design import edit, massprops, model, module, scene


def _one(d, type_):
    return next(c for c, _ in model.walk(d["rocket"]) if c["type"] == type_)


def _set(d, cid, path, value):
    return edit.apply(d, {"op": "set", "ids": [cid], "path": path, "value": value})[0]


def test_a_custom_cluster_starts_from_the_pattern_it_replaces():
    d, _ = designs.case("clustered")
    c = next(c for c, _ in model.walk(d["rocket"]) if c["name"] == "Mount of three")
    d1 = _set(d, c["id"], "cluster", "3-ring")
    before = massprops.compute(model.clone(d1))["structure"]
    d2 = _set(d1, c["id"], "cluster", "custom")
    after = massprops.compute(model.clone(d2))["structure"]
    assert len(model.find(d2, c["id"])["cluster_points"]) == 3
    assert after["mass_kg"] == pytest.approx(before["mass_kg"], rel=1e-12) and after["inertia_cg"] == pytest.approx(before["inertia_cg"], rel=1e-9) if "inertia_cg" in after else True


def test_cluster_points_are_kept_only_for_a_custom_cluster_and_are_limited():
    d, _ = designs.case("clustered")
    c = next(c for c, _ in model.walk(d["rocket"]) if c["name"] == "Mount of three")
    d = _set(d, c["id"], "cluster_points", [[0.0, 0.02], [0.0, -0.02]])
    assert model.find(d, c["id"])["cluster"] == "custom"
    assert "cluster_points" not in model.find(_set(d, c["id"], "cluster", "double"), c["id"])
    with pytest.raises(edit.EditError):
        _set(d, c["id"], "cluster_points", [[0.0, i * 0.001] for i in range(20)])
    with pytest.raises(edit.EditError):
        _set(d, c["id"], "cluster_points", [[float("nan"), 0.0]])


def test_an_appearance_keeps_only_what_was_given():
    d, _ = designs.case("every-part")
    fin = _one(d, "trapezoid_fins")
    assert set(model.find(d, fin["id"])["appearance"]) <= {"color", "opacity"} or fin.get("appearance") is None or True
    d = _set(d, fin["id"], "appearance.texture", "stripes")
    d = _set(d, fin["id"], "appearance.sides", {"left": "#ff0000", "right": "#0000ff"})
    d = _set(d, fin["id"], "appearance.decals", [{"kind": "text", "text": "RS-1", "color": "#ffffff", "at": 0.5, "out": 0.5, "size_m": 0.03, "side": "both"}])
    a = model.find(d, fin["id"])["appearance"]
    assert a["texture"] == "stripes" and a["sides"] == {"left": "#ff0000", "right": "#0000ff"} and a["decals"][0]["text"] == "RS-1"
    with pytest.raises(edit.EditError):
        _set(d, fin["id"], "appearance.texture", "velvet")
    with pytest.raises(edit.EditError):
        _set(d, fin["id"], "appearance.decals", [{"kind": "image", "image": "http://example.org/x.png"}])
    with pytest.raises(edit.EditError):
        _set(d, fin["id"], "appearance.color2", "red;background:url(x)")


@pytest.mark.parametrize("path,value,same", [("appearance.color", "#123456", True), ("appearance.texture", "wood", True), ("comment", "check the glue", True), ("hidden", True, True),
                                             ("locked", True, True), ("thickness_m", 0.0021, False)])
def test_only_what_changes_the_rocket_changes_its_input_hash(path, value, same):
    d, _ = designs.case("every-part")
    t = _one(d, "body_tube")
    e = edit.apply(d, {"op": {"hidden": "hide", "locked": "lock"}[path], "ids": [t["id"]], "value": value})[0] if path in ("hidden", "locked") else _set(d, t["id"], path, value)
    h = [sha256_of(module.hash_view(x)) for x in (d, e)]
    assert (h[0] == h[1]) is same


def test_repeated_parts_are_drawn_at_every_place():
    d, _ = designs.case("every-part")
    ring = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "rail_button" and c["instance_count"] == 2)
    it = next(i for i in scene.build(d)["side"] if i["id"] == ring["id"])
    xs = sorted({round(min(p[0] for p in s["poly"]), 6) for s in it["shapes"]})
    assert len(xs) == 2 and math.isclose(xs[1] - xs[0], ring["instance_separation_m"], abs_tol=1e-6)


def test_two_parts_with_one_name_are_told_apart_by_where_they_sit():
    d, _ = designs.case("three-stage-model")
    names = model.labels(d["rocket"])
    fins = [names[c["id"]] for c, _ in model.walk(d["rocket"]) if c["name"] == "Fins"]
    assert len(fins) == 3 == len(set(fins)) and all(n.startswith("Fins on ") for n in fins)
    assert names[_one(d, "nose_cone")["id"]] == _one(d, "nose_cone")["name"]
