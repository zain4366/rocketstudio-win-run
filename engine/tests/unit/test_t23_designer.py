"""DES-01, FLT-05 (T23): pods, boosters and stages through the designer's commands, the choices they accept, and a stage's separation read from
an .ork file for every motor configuration and for one of them."""

from __future__ import annotations

import copy

import pytest

from rocketstudio.design import edit, model, ork, scene

ORK = """<?xml version='1.0' encoding='utf-8'?>
<openrocket version="1.10" creator="test writer"><rocket><name>Two</name><id>r1</id>
  <motorconfiguration configid="c1" default="true"/><motorconfiguration configid="c2"/>
  <subcomponents>
    <stage><name>Top</name><id>s1</id><subcomponents><bodytube><name>Upper</name><id>b1</id><length>0.3</length><thickness>0.0005</thickness>
      <radius>0.0125</radius></bodytube></subcomponents></stage>
    <stage><name>Low</name><id>s2</id>
      <separationevent>burnout</separationevent><separationaltitude>200.0</separationaltitude><separationdelay>0.5</separationdelay>
      {more}
      <subcomponents><bodytube><name>Lower</name><id>b2</id><length>0.2</length><thickness>0.0005</thickness><radius>0.0125</radius></bodytube></subcomponents>
    </stage>
  </subcomponents></rocket></openrocket>"""


def _do(d, **cmd):
    out, info = edit.apply(d, cmd)
    return out, (info.get("select") or [None])[0]


def test_pods_and_boosters_are_built_from_the_palette():
    d = edit.starter()
    tube = next(c for c in d["rocket"]["children"][0]["children"] if c["type"] == "body_tube")
    for kind in ("pod_set", "booster"):
        assert next(b for b in edit.palette(d, tube["id"]) if b["key"] == kind)["enabled"]
        d, cid = _do(d, op="add", type=kind, parent=tube["id"])
        for part in ("nose_cone", "body_tube"):
            b = next(b for b in edit.palette(d, cid) if b["key"] == part)
            assert b["enabled"] and b["parent"] == cid
            d, _ = _do(d, op="add", type=part, parent=b["parent"])
        d, _ = _do(d, op="set", ids=[cid], path="instance_count", value=3)
        d, _ = _do(d, op="set", ids=[cid], path="radius_offset.method", value="absolute")
        d, _ = _do(d, op="set", ids=[cid], path="radius_offset.value_m", value=0.06)
        c = model.find(d, cid)
        assert [x["type"] for x in c["children"]] == ["nose_cone", "body_tube"] and c["instance_count"] == 3
    d, sid = _do(d, op="add", type="stage")
    d, _ = _do(d, op="set", ids=[sid], path="separation.event", value="burnout")
    assert model.find(d, sid)["separation"] == {"event": "burnout", "delay_s": 0.0}


def test_the_drawing_reaches_out_to_the_pods_beside_the_body():
    d = edit.starter()
    alone = scene.build(d)
    tube = next(c for c in d["rocket"]["children"][0]["children"] if c["type"] == "body_tube")
    d, cid = _do(d, op="add", type="pod_set", parent=tube["id"])
    d, bid = _do(d, op="add", type="body_tube", parent=cid)
    d, _ = _do(d, op="set", ids=[cid], path="radius_offset.method", value="absolute")
    d, _ = _do(d, op="set", ids=[cid], path="radius_offset.value_m", value=0.30)
    s, r = scene.build(d), model.find(d, bid)["outer_radius_m"]
    side = next(it for it in s["side"] if it["id"] == bid)
    far = max((y * y + z * z) ** 0.5 for sh in side["shapes"] for y, z in sh["inst"])
    assert far > 0.29 and s["span_radius_m"] == pytest.approx(far + r, abs=1e-12) and s["span_radius_m"] > alone["span_radius_m"]


def test_a_selected_stage_takes_a_booster_or_a_pod_and_nothing_that_goes_in_a_tube():
    d = edit.starter()
    st = d["rocket"]["children"][0]
    pal = {b["key"]: b for b in edit.palette(d, st["id"])}
    for kind in ("pod_set", "booster"):
        assert pal[kind]["enabled"] and pal[kind]["parent"] == st["id"]
        out, cid = _do(d, op="add", type=kind, parent=st["id"])
        assert model.find(out, cid)["type"] == kind and any(c["id"] == cid for c in out["rocket"]["children"][0]["children"])
    for kind in ("inner_tube", "trapezoid_fins", "parachute", "rail_button"):
        assert not pal[kind]["enabled"] and "select a" in pal[kind]["reason"]
    assert not any(b["enabled"] for b in edit.palette(d, d["rocket"]["id"]) if b["key"] in ("pod_set", "booster"))


@pytest.mark.parametrize("path,good,bad", [("separation.event", "ejection", "banana"), ("separation.delay_s", 1.5, -2.0), ("separation.delay_s", 0, "soon"),
                                           ("radius_offset.method", "relative", "near"), ("separation.delay_s", 600.0, 601.0)])
def test_only_choices_the_flight_knows_are_taken(path, good, bad):
    d = edit.starter()
    tube = next(c for c in d["rocket"]["children"][0]["children"] if c["type"] == "body_tube")
    d, cid = _do(d, op="add", type="booster", parent=tube["id"])
    d, _ = _do(d, op="set", ids=[cid], path=path, value=good)
    before = copy.deepcopy(d)
    with pytest.raises(edit.EditError) as e:
        edit.apply(d, {"op": "set", "ids": [cid], "path": path, "value": bad})
    assert e.value.code == "BAD_VALUE" and d == before


def test_a_motor_mount_takes_the_ignition_events():
    d = edit.starter()
    mount = next(c for c, _ in model.walk(d["rocket"]) if c.get("motor_mount"))
    for ev in model.IGNITION_EVENTS:
        d, _ = _do(d, op="set", ids=[mount["id"]], path="motor_mount.ignition_event", value=ev)
    with pytest.raises(edit.EditError):
        edit.apply(d, {"op": "set", "ids": [mount["id"]], "path": "motor_mount.ignition_event", "value": "sometime"})


def test_separation_from_an_ork_file():
    from rocketstudio.flight import staging
    same = '<separationconfiguration configid="c1"><separationevent>burnout</separationevent><separationdelay>0.5</separationdelay></separationconfiguration>'
    other = '<separationconfiguration configid="c2"><separationevent>upperignition</separationevent><separationdelay>0.0</separationdelay></separationconfiguration>'
    low = model.find(ork.import_ork(ORK.format(more=same).encode(), "a.ork"), "s2")
    assert low["separation"] == {"event": "burnout", "delay_s": 0.5}                         # one that says the same is not kept
    d = ork.import_ork(ORK.format(more=same + other).encode(), "a.ork")
    assert model.find(d, "s2")["separation"]["by_config"] == {"c2": {"event": "upperignition", "delay_s": 0.0}}
    assert model.normalize_design(d)["rocket"] == d["rocket"]
    for cfg, ev in ((None, "burnout"), ("c1", "burnout"), ("c2", "upperignition")):
        assert staging._owners(d["rocket"], cfg)[1]["s2"].separation["event"] == ev
    d, _ = _do(d, op="set", ids=["s2"], path="separation.by_config", value={})
    assert staging._owners(d["rocket"], "c2")[1]["s2"].separation["event"] == "burnout"
    assert ork.status("stage", "separationevent")[0] == "used" and ork.status("stage", "separationaltitude")[0] == "ignored"
