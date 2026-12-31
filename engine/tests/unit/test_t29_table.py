"""T29 (AER-04, UX-AE2, CFD-04; ADR-032 decisions 12 to 14): the drag table from a sweep, in the aerodynamics and in the flight's curve."""

from __future__ import annotations

import copy

import numpy as np
import pytest

from rocketstudio.aero import drag as D
from rocketstudio.aero import flowfield as ff
from rocketstudio.aero import module as am
from rocketstudio.cfd_host import sweep as W
from rocketstudio.cfd_host.case import CaseError
from t29_helpers import B, example, model

NAME = "l1-generic-h"
MACHS = [0.5, 0.9, 1.2, 1.8]


def points(o, cds, verdicts=None):
    """Finished points of a sweep with made-up drag, all of it on the first part."""
    out = []
    for k, (m, cd) in enumerate(zip(MACHS, cds)):
        v = (verdicts or ["converged"] * 4)[k]
        parts = [{"id": p["id"], "name": p["name"], "cd": cd if n == 0 else 0.0, "step": bool(p.get("step"))} for n, p in enumerate(o.parts)]
        out.append({"mach": m, "drag": {"cd": cd, "cd_steps": 0.0, "parts": parts}, "balance": 0.0, "convergence": {"verdict": v, "words": v, "converged": v in ("converged", "floor"), "iterations": 900, "orders": 4.0}})
    return out


def values(cds=(0.01, 0.03, 0.1, 0.08), verdicts=None):
    m = model(NAME)
    o = B.outline(m)
    return m, o, {"sweep": W.table(o, points(o, cds, verdicts), m, 0.0), "body": {"outline": o.as_dict(), "outline_key": B.outline_key(o), "altitude_m": 0.0}, "mesh": {"cells": 6000}}


def test_the_whole_coefficient_is_the_build_up_with_the_bodys_part_exchanged():
    m, o, v = values()
    for r in v["sweep"]:
        up = D.build_up(m, r["mach"], D.isa(0.0))
        body = sum(q["pressure"] for q in up["rows"] if q["id"] in {p["id"] for p in o.parts})
        assert r["build_up_total"] == pytest.approx(up["cd"]) and r["build_up_body_pressure"] == pytest.approx(body)
        assert r["total"] == pytest.approx(up["cd"] - body + r["cd"])


def test_only_settled_points_are_for_the_flight():
    _, _, v = values(verdicts=["converged", "not_converged", "floor", "stopped"])
    t = W.for_flight(v)
    assert t["mach"] == [0.5, 1.2] and t["left_out_points"] == [0.9, 1.8] and t["parts"][0]["cd"] == [0.01, 0.1] and am.CfdTable.model_validate(t)
    for n, verdicts in (("no Mach number settled", ["stopped"] * 4), ("1 Mach number settled", ["converged", *["stopped"] * 3])):
        with pytest.raises(CaseError) as e:
            W.for_flight(values(verdicts=verdicts)[2])
        assert e.value.code == "TOO_FEW_POINTS" and e.value.message == n


def test_the_curve_holds_its_ends_and_is_linear_between():
    m, _, v = values()
    t = W.for_flight(v)
    c = ff.flight_curve(m, t, [0.1, 0.7, 1.2, 3.0])
    assert c["mach"] == sorted({0.1, 0.7, 1.2, 3.0, *MACHS}) and c["source"] == "cfd"
    at = dict(zip(c["mach"], c["body_pressure"]))
    assert at[0.1] == at[0.5] == pytest.approx(0.01) and at[3.0] == at[1.8] == pytest.approx(0.08) and at[0.7] == pytest.approx(0.02)
    air = D.isa(0.0)
    for x, off, on in zip(c["mach"], c["power_off"], c["power_on"]):
        up, burning = D.build_up_pair(m, x, None, {})
        assert off - on == pytest.approx(up["cd"] - burning["cd"], abs=1e-12)
    assert air.pressure_Pa > 0


def test_other_motors_change_only_the_base_of_a_burning_rocket():
    m, _, v = values()
    c = ff.flight_curve(m, W.for_flight(v), [0.5, 1.0], motor_areas={})
    mount = next(b.id for b in reversed(m.bodies) if b.type == "body_tube")
    d = ff.with_motor_areas(m, c, None, {mount: 5e-4})
    assert d["power_off"] == c["power_off"] and d["mach"] == c["mach"] and len(d["power_on"]) == len(c["power_on"])
    assert all(a <= b + 1e-12 for a, b in zip(d["power_on"], c["power_off"]))


def test_a_drag_the_user_entered_for_a_part_stays():
    m, o, v = values()
    t = W.for_flight(v)
    rows = D.build_up(m, 1.2, None)["rows"]
    free = ff.corrections(m, t, [1.2], [{"rows": rows}])[0]
    first = o.parts[0]["id"]
    kept = ff.corrections(m, t, [1.2], [{"rows": [{**r, "override": 0.2} if r["id"] == first else r for r in rows]}])[0]
    assert free != 0 and kept == pytest.approx(free - (0.1 - next(r["pressure"] for r in rows if r["id"] == first)))


def solved(flight_source: dict, table: dict | None):
    p = example(NAME)
    i = copy.deepcopy(p.modules["aero"].inputs or {})
    i["flight_source"] = flight_source
    if table:
        i["cfd"] = table
    return am.solve(am.AeroInputs.model_validate(i), {"design": p.results["design"].values}, {}, None)


def test_the_aerodynamics_give_the_flight_the_table_when_it_is_chosen():
    m, o, v = values()
    t = W.for_flight(v)
    plain, waiting, chosen = solved({"cd": "builtin", "cna": "builtin"}, None), solved({"cd": "builtin", "cna": "builtin"}, t), solved({"cd": "cfd", "cna": "builtin"}, t)
    assert waiting.values == plain.values                                                          # a table that is not chosen changes nothing
    c = chosen.values["flight_curves"]["cd"]
    assert c["source"] == "cfd" and chosen.values["flight_curves"].get("cna") is None
    assert np.interp(1.2, c["mach"], c["power_off"]) == pytest.approx(v["sweep"][2]["total"], rel=1e-9)
    text = json_text(chosen.warnings)
    assert "0.5 to 1.8" in text and "another outside" not in text
    assert "another outside" in json_text(solved({"cd": "cfd", "cna": "builtin"}, {**t, "outline_key": "0" * 16}).warnings)


def json_text(w) -> str:
    import json
    return json.dumps(w, default=str)


@pytest.mark.parametrize("bad", [{"cd": "cfd", "cna": "cfd"}, {"cd": "cfd", "cna": "builtin"}])
def test_a_source_without_a_table_is_refused(bad):
    with pytest.raises(Exception) as e:
        solved(bad, None)
    assert "cfd" in str(e.value).lower() or "table" in str(e.value).lower() or "flow" in str(e.value).lower()
