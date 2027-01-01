"""SOL-03 for the Burnback page (T8 carry-over): the solver stores the burning fronts it computed;
the view never runs fast marching again."""

import math

import numpy as np
import pytest

from rocketstudio.solid import burnback, checks, fmm, view


def solve(name, **settings):
    return checks.solve(checks.demo_motors()[name], settings).values


def test_contours_are_stored_for_every_segment_with_a_port():
    v = solve("BATES x3")
    c = v["geometry"]["contours"]
    assert c["levels"] == 32 and len(c["sets"]) == 1                      # three equal segments share one set
    assert [s["contour_set"] for s in v["geometry"]["segments"]] == [0, 0, 0]
    s = c["sets"][0]
    assert s["method"] == "closed form" and len(s["web_m"]) == len(s["fronts"]) == 33
    assert s["web_m"][0] == 0.0 and s["web_m"][-1] == pytest.approx(0.0265)
    assert s["outer_radius_m"] == 0.0375
    for w, front in zip(s["web_m"], s["fronts"]):
        assert front == [{"c": [0.0, 0.0, pytest.approx(0.011 + w, abs=1e-12)]}]
    assert solve("End burner")["geometry"]["contours"]["sets"] == [] and solve("End burner")["geometry"]["segments"][0]["contour_set"] is None


def test_map_fronts_follow_the_analytic_front_within_a_cell():
    seg = dict(checks.SHAPE_EXAMPLES["bates"])
    cs = burnback.cross_section(burnback.grains.validate(seg), force_map=True, contour_levels=16)
    h = seg["outer_diameter_m"] / (burnback.MAP_DEFAULT - 1)
    worst = 0.0
    for w, lines in zip(cs.contour_webs, cs.contours):
        if w >= cs.web - h:
            continue
        pts = np.array([p for ln in lines for p in ln])
        worst = max(worst, float(np.max(np.abs(np.hypot(pts[:, 0], pts[:, 1]) - (0.011 + w)))) / h)
    assert 0.0 < worst <= 0.75, worst


@pytest.mark.parametrize("name", ["Finocyl", "Moon", "Star"])
def test_map_shapes_store_polylines_and_the_view_makes_no_fast_marching_call(name):
    v = solve(name)
    s = v["geometry"]["contours"]["sets"][0]
    assert s["method"] == "fast-marching map" and s["map_size"] == 512 and len(s["fronts"]) == 33
    first = s["fronts"][0]
    assert first and all("p" in ln and len(ln["p"]) >= 6 and len(ln["p"]) % 2 == 0 for ln in first)
    R = s["outer_radius_m"]
    for front in s["fronts"]:
        for ln in front:
            xy = np.array(ln["p"]).reshape(-1, 2)
            assert float(np.hypot(xy[:, 0], xy[:, 1]).max()) <= R * 1.001
    before = fmm.CALLS
    b = view.burnback(v)
    assert fmm.CALLS == before and b["fmm_calls"] == 0
    assert len(b["sets"][0]["levels"]) == 33
    t = [lv["t_s"] for lv in b["sets"][0]["levels"]]
    assert t[0] == 0.0 and all(b_ >= a_ for a_, b_ in zip(t, t[1:])) and t[-1] <= v["nominal"]["burn_time_s"] + 1e-9
    assert len(b["plots"]["web_m"]) == len(b["plots"]["kn"]) == len(b["plots"]["burning_area_m2"])
    assert b["badge"] == "ESTIMATE" and len(b["thermo_source"]) > 8


def test_stored_contours_do_not_change_the_ballistics():
    a, b = solve("Finocyl"), solve("Finocyl", contour_levels=8)
    assert len(b["geometry"]["contours"]["sets"][0]["fronts"]) == 9
    assert a["nominal"]["total_impulse_Ns"] == b["nominal"]["total_impulse_Ns"] and a["nominal"]["pc_max_Pa"] == b["nominal"]["pc_max_Pa"]
    with pytest.raises(Exception) as e:
        solve("Finocyl", contour_levels=3)
    assert getattr(e.value, "code", "") == "BAD_SETTING"


def test_fronts_cancel_between_levels():
    class Stop(Exception):
        pass
    n = {"calls": 0}

    def cancel():
        n["calls"] += 1
        if n["calls"] > 40:
            raise Stop()
    burnback.clear_cache()
    with pytest.raises(Stop):
        burnback.cross_section(burnback.grains.validate(dict(checks.SHAPE_EXAMPLES["finocyl"])), contour_levels=64, cancel=cancel)


def test_review_view_names_the_source_and_marks_unverified_items():
    motor = dict(checks.demo_motors()["BATES x3"])
    motor["propellant"] = checks.demo_propellant(viscosity=8.0e-5)
    motor["case"] = {"inner_diameter_m": 0.0762, "wall_thickness_m": 0.003, "material": "6061-T6", "yield_strength_Pa": 2.75e8,
                     "ultimate_strength_Pa": 3.1e8, "retention": {"type": "bolts", "count": 8, "bolt_diameter_m": 0.006,
                                                                    "bolt_minor_diameter_m": 0.0048, "bolt_shear_strength_Pa": 4.0e8,
                                                                    "edge_distance_m": 0.012}}
    out = checks.solve(motor)
    r = view.review(out.values, motor, [c.model_dump(mode="json") for c in out.credibility], out.warnings, "solved")
    assert r["badge"] == "ESTIMATE" and r["thermo_source"] == out.values["source"]
    assert r["class"]["designation"] == out.values["nominal"]["class"]["designation"]
    kp = {k["id"]: k for k in r["kpis"]}
    assert set(kp) >= {"total_impulse", "burn_time", "pc_max", "isp", "average_thrust"} and kp["pc_max"]["value"] == out.values["nominal"]["pc_max_Pa"]
    assert {u["item"] for u in r["unverified"]} == {"erosive screening", "retention screening"}      # T32a: the burn-rate tables were compared with their source
    v1 = dict(out.values, burn_rate=dict(out.values["burn_rate"], ranges=[dict(x, verified=i > 0) for i, x in enumerate(out.values["burn_rate"]["ranges"])]))
    un = {u["item"]: u for u in view.review(v1, motor, [c.model_dump(mode="json") for c in out.credibility], out.warnings, "solved")["unverified"]}
    assert set(un) == {"burn-rate ranges", "erosive screening", "retention screening"}
    for u in un.values():
        assert u["verified"] is False and u["shown_as_verified"] is False and len(u["note"]) > 20 and u["credibility"]["badge"] == "ESTIMATE"
    ev = {e["id"]: e for e in r["events"]}
    assert set(ev) >= {"ignition_end", "web_burnout", "peak_pressure"} and ev["peak_pressure"]["t_s"] == out.values["nominal"]["peak_pressure_instant"]["t_s"]
    assert len(r["curves"]["t_s"]) == len(r["curves"]["thrust_amb_N"]) == len(r["curves"]["pc_Pa"])
    assert r["targets"] is None and r["peak"]["kn"] > 0
    # a verified burn-rate record is not listed
    v2 = dict(out.values, burn_rate=dict(out.values["burn_rate"], ranges=[dict(x, verified=True) for x in out.values["burn_rate"]["ranges"]]))
    assert "burn-rate ranges" not in {u["item"] for u in view.review(v2, motor, [], [], "solved")["unverified"]}


@pytest.mark.parametrize("shape", sorted(checks.SHAPE_EXAMPLES))
def test_cross_section_preview_needs_no_fast_marching(shape):
    before = fmm.CALLS
    p = view.cross_section(dict(checks.SHAPE_EXAMPLES[shape]))
    assert fmm.CALLS == before
    assert p["outer_radius_m"] == 0.0375 and p["shape"] == shape
    if shape == "end_burner":
        assert p["outline"] == [] and "end face" in p["note"]
    else:
        assert p["outline"] and all(("c" in ln) or (len(ln["p"]) >= 6) for ln in p["outline"])
    assert set(p["inhibited"]) == {"forward", "aft", "port"}


def test_cross_section_preview_reports_a_bad_dimension():
    p = view.cross_section({"shape": "bates", "outer_diameter_m": 0.05, "length_m": 0.1, "core_diameter_m": 0.08})
    assert p["error"]["field"] == "core_diameter_m" and p["outline"] == []


def test_section_view_lists_case_segments_and_nozzle_to_scale():
    motor = checks.demo_motors()["BATES x3"]
    s = view.section(motor)
    kinds = [p["kind"] for p in s["parts"]]
    assert kinds.count("segment") == 3 and "nozzle" in kinds
    seg = next(p for p in s["parts"] if p["kind"] == "segment")
    assert seg["x0_m"] == 0.0 and seg["x1_m"] == pytest.approx(0.1) and seg["dimensions"]["Outer diameter"]["value"] == 0.075
    assert s["length_m"] > 0.3 and s["radius_m"] >= 0.0375
    assert math.isclose(next(p for p in s["parts"] if p["kind"] == "nozzle")["dimensions"]["Throat diameter"]["value"], 0.014)
