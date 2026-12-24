"""T13: design edits as commands (UX-RD1, RD2, UX-X4, UX-X6): every kind applies and undoes to the original; refusals
change nothing and say why; locked parts refuse; the palette says why a button is disabled; through the session a
drag is one undo step and 100 steps of every kind undo and redo to byte-identical project files (PLAN 8.12)."""

from __future__ import annotations

import copy
import json

import pytest

from rocketstudio.api.session import ProjectSession
from rocketstudio.design import edit, model
from t13_helpers import _ids, edit_steps, ml_inputs

KINDS = ("add", "delete", "move", "reorder", "duplicate", "paste", "set", "set_multi", "hide", "lock")


@pytest.fixture()
def d():
    return edit.starter()


def _cmd(d, kind):
    tube = _ids(d, "body_tube")[0]
    fins = _ids(d, "trapezoid_fins")[0]
    chute = _ids(d, "parachute")[0]
    mount = _ids(d, "inner_tube")[0]
    return {"add": {"op": "add", "type": "bulkhead", "parent": tube},
            "delete": {"op": "delete", "ids": [chute]},
            "move": {"op": "move", "ids": [chute], "parent": mount},
            "reorder": {"op": "reorder", "id": chute, "index": 0},
            "duplicate": {"op": "duplicate", "ids": [fins]},
            "paste": {"op": "paste", "items": edit.copy_items(d, [chute]), "parent": tube},
            "set": {"op": "set", "ids": [tube], "path": "length_m", "value": 0.8},
            "set_multi": {"op": "set", "ids": [tube, mount], "path": "thickness_m", "value": 0.0012},
            "hide": {"op": "hide", "ids": [fins], "value": True},
            "lock": {"op": "lock", "ids": [fins], "value": True}}[kind]


@pytest.mark.parametrize("kind", KINDS)
def test_UX_X4_every_kind_changes_and_undoes(d, kind):
    before = json.dumps(d)
    new, info = edit.apply(d, _cmd(d, kind))
    assert json.dumps(d) == before                      # the input snapshot is never changed
    assert new != d
    s = ProjectSession()
    s.set_inputs("design", inputs=d)
    a = s.document()
    s.set_inputs("design", inputs=new)
    assert s.document() != a
    s.undo()
    assert s.document() == a


def test_UX_RD1_move_into_itself_and_wrong_parent_refused_with_reason(d):
    tube, mount, fins = _ids(d, "body_tube")[0], _ids(d, "inner_tube")[0], _ids(d, "trapezoid_fins")[0]
    for cmd, code in (({"op": "move", "ids": [tube], "parent": mount}, "BAD_PARENT"),
                      ({"op": "move", "ids": [fins], "parent": d["rocket"]["id"]}, "BAD_PARENT"),
                      ({"op": "add", "type": "parachute"}, "NO_PARENT"),
                      ({"op": "delete", "ids": [d["rocket"]["id"]]}, "ROOT"),
                      ({"op": "delete", "ids": [_ids(d, "stage")[0]]}, "LAST_STAGE"),
                      ({"op": "set", "ids": [tube], "path": "length_m", "value": -1.0}, "NEGATIVE"),
                      ({"op": "set", "ids": [tube], "path": "children", "value": []}, "BAD_FIELD")):
        snap = json.dumps(d)
        with pytest.raises(edit.EditError) as ei:
            edit.apply(d, cmd)
        assert ei.value.code == code and ei.value.message
        assert ei.value.why or ei.value.fix
        assert json.dumps(d) == snap


def test_UX_RD1_locked_parts_refuse_edits_until_unlocked(d):
    fins = _ids(d, "trapezoid_fins")[0]
    d2, _ = edit.apply(d, {"op": "lock", "ids": [fins], "value": True})
    for cmd in ({"op": "set", "ids": [fins], "path": "span_m", "value": 0.1}, {"op": "delete", "ids": [fins]},
                {"op": "move", "ids": [fins], "parent": _ids(d2, "nose_cone")[0]},
                {"op": "delete", "ids": [_ids(d2, "body_tube")[0]]}):
        with pytest.raises(edit.EditError) as ei:
            edit.apply(d2, cmd)
        assert ei.value.code == "LOCKED" and "unlock" in ei.value.fix
    d3, _ = edit.apply(d2, {"op": "lock", "ids": [fins], "value": False})
    edit.apply(d3, {"op": "set", "ids": [fins], "path": "span_m", "value": 0.1})


def test_UX_X6_paste_gives_new_ids_and_keeps_fields(d):
    chute = _ids(d, "parachute")[0]
    items = edit.copy_items(d, [chute])
    new, info = edit.apply(d, {"op": "paste", "items": items, "parent": _ids(d, "body_tube")[0]})
    pasted = model.find(new, info["select"][0])
    assert pasted["id"] != chute and pasted["diameter_m"] == items[0]["diameter_m"]
    assert len(_ids(new, "parachute")) == 2


def test_UX_RD2_palette_disabled_buttons_say_why(d):
    empty = edit.starter("empty")
    checked = 0
    for design, sel in ((None, None), (empty, None), (d, None), (d, d["rocket"]["id"]), (d, _ids(d, "body_tube")[0]),
                        (d, _ids(d, "trapezoid_fins")[0]), (d, _ids(d, "parachute")[0])):
        for b in edit.palette(design, sel):
            checked += 1
            assert b["enabled"] or b["reason"], b
            assert not b["enabled"] or b["parent"]
    assert checked == 7 * 23                                     # 22 of T13 and T22's add-on (AER-13)
    pal = {b["key"]: b for b in edit.palette(empty, None)}
    assert not pal["parachute"]["enabled"] and pal["parachute"]["reason"] == "add a body tube first"
    assert pal["body_tube"]["enabled"] and pal["stage"]["enabled"]
    pal = {b["key"]: b for b in edit.palette(d, _ids(d, "body_tube")[0])}
    assert pal["trapezoid_fins"]["enabled"] and pal["parachute"]["parent"] == _ids(d, "body_tube")[0]


def test_UX_RD2_new_parts_fit_their_neighbours(d):
    tube = model.find(d, _ids(d, "body_tube")[0])
    new, info = edit.apply(d, {"op": "add", "type": "body_tube", "parent": tube["id"]})
    assert model.find(new, info["id"])["outer_radius_m"] == tube["outer_radius_m"]
    new, info = edit.apply(d, {"op": "add", "type": "tail_cone", "parent": tube["id"]})
    tc = model.find(new, info["id"])
    assert tc["type"] == "transition" and tc["fore_radius_m"] == tube["outer_radius_m"] and tc["aft_radius_m"] < tc["fore_radius_m"]


def test_DES_10_quick_mode_command_validates(d):
    new, _ = edit.apply(d, {"op": "quick", "fields": {"enabled": True, "mass_kg": 1.2}})
    assert new["quick"] == {"enabled": True, "mass_kg": 1.2, "diameter_m": 0.054, "cd": 0.5}
    with pytest.raises(edit.EditError):
        edit.apply(d, {"op": "quick", "fields": {"cd": -1}})
    with pytest.raises(edit.EditError):
        edit.apply(d, {"op": "quick", "fields": {"colour": 1}})


def test_UX_X4_a_drag_is_one_undo_step_and_other_edits_break_it(d):
    s = ProjectSession()
    s.set_inputs("design", inputs=d)
    fins = _ids(d, "trapezoid_fins")[0]
    cur = d
    n0 = s.status()["undo"]
    for j in range(40):
        cur, _ = edit.apply(cur, {"op": "set", "ids": [fins], "path": "span_m", "value": 0.08 + 0.001 * j})
        s.set_inputs("design", inputs=cur, coalesce="drag-a")
    assert s.status()["undo"] == n0 + 1
    s.set_inputs("design", inputs=cur, coalesce="drag-b")
    assert s.status()["undo"] == n0 + 2
    s.undo()
    s.set_inputs("design", inputs=cur, coalesce="drag-b")
    assert s.status()["undo"] == n0 + 2                       # an undo in between starts a new step


def run_steps(s: ProjectSession, d: dict, n: int = 100):
    """Apply n undo steps of every kind through the session; returns the kinds used."""
    gen = edit_steps(n)
    next(gen)
    kinds = []
    cur = d
    for _ in range(n):
        kind, cmds, key = gen.send(cur)
        for c in cmds:
            cur, _ = edit.apply(cur, c)
            s.set_inputs("design", inputs=cur, coalesce=key)
        kinds.append(kind)
    return kinds


def test_PLAN_8_12_100_steps_undo_and_redo_byte_identical(d, tmp_path):
    s = ProjectSession()
    s.set_inputs("design", inputs=d)
    s.set_inputs("motor_library", inputs=ml_inputs(d))
    s._undo.clear()
    a = s.document()
    kinds = run_steps(s, d, 100)
    assert set(kinds) >= {"add", "delete", "move", "reorder", "duplicate", "paste", "set", "set_multi", "hide", "lock", "quick", "drag"}
    assert s.status()["undo"] == 100
    b = s.document()
    assert b != a
    for _ in range(100):
        s.undo()
    assert s.document() == a
    for _ in range(100):
        s.redo()
    assert s.document() == b
