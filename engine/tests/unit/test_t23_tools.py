"""T23 pure functions: comparison, the event bar of a staged flight, the table's rows, the site library, the map file's order (FLT-11, 13, 14, 19, 20)."""

from __future__ import annotations

import json
import math

import pytest

from rocketstudio.flight import compare as C
from rocketstudio.flight import kml as K
from rocketstudio.flight import simtable, sites, timeline


def _curve(ident, dt=0.0, step=0.05, name="x"):
    t = [i * step for i in range(int(20 / step))]
    return {"id": ident, "name": name, "source": "run", "vars": {"altitude": {"t": [x + dt for x in t], "v": [400 * math.sin(math.pi * x / 20) ** 2 for x in t]}}}


def test_a_flight_does_not_differ_from_itself():
    a = _curve("a")
    d = C.overlay([a, dict(a, id="b")])["differences"][0]["vars"]["altitude"]
    assert d["max_abs"] == 0.0 and d["rms"] == 0.0


def test_a_shifted_clock_is_found_within_a_sample():
    a, b = _curve("a"), _curve("b", dt=-1.73, step=0.02)
    assert abs(C.align(a, b)["offset_s"] - 1.73) <= 0.02
    with pytest.raises(C.CompareError):
        C.overlay([a])


def test_a_log_far_from_the_flight_gives_no_difference():
    out = C.overlay([_curve("a"), _curve("b", dt=500.0)])
    assert out["differences"][0]["vars"] == {}


def test_pressure_pulses_are_not_the_apogee():
    t = [i * 0.05 for i in range(400)]
    v = [300 * math.sin(math.pi * x / 20) for x in t]
    v[220] = 9000.0
    c = C.curve_of_log("l", "log", {"height_m": {"t": t, "v": v}})
    assert C._key(c)["apogee_agl_m"] < 301


VALUES = {"events": [{"kind": "launch", "t_s": 0.0, "label": "Lift-off"}, {"kind": "ignition", "t_s": 0.0, "label": "A"}, {"kind": "rail_exit", "t_s": 0.2, "label": "Rail"},
                     {"kind": "burnout", "t_s": 1.0, "label": "A out"}, {"kind": "separation", "t_s": 1.5, "label": "Sep"}, {"kind": "ignition", "t_s": 1.5, "label": "B"},
                     {"kind": "burnout", "t_s": 2.5, "label": "B out"}, {"kind": "apogee", "t_s": 9.0, "label": "Top"}, {"kind": "drogue", "t_s": 9.5, "label": "Drogue"},
                     {"kind": "main", "t_s": 30.0, "label": "Main"}, {"kind": "landing", "t_s": 60.0, "label": "Down"}],
          "staging": {"burns": [{"t_ignition_s": 0.0, "t_burnout_s": 1.0, "name": "A"}, {"t_ignition_s": 1.5, "t_burnout_s": 2.5, "name": "B"}],
                      "parts": [{"name": "Lower stage", "t_separation_s": 1.5, "landing": {"t_s": 20.0, "x_m": 3.0, "y_m": 1.0}, "track": {"t_s": [1.5, 20.0], "x_m": [0, 3.0], "y_m": [0, 1.0], "z_agl_m": [80.0, 0.0]}}]},
          "environment": {"site": {"latitude_deg": 40.0, "longitude_deg": -100.0}, "elevation_m": 900.0},
          "series": {"t": [0.0, 9.0, 60.0], "vars": {"x_east": [0.0, 20.0, 150.0], "y_north": [0.0, 5.0, 30.0], "altitude": [0.0, 500.0, 0.0]}}}


def test_event_bar_of_a_staged_flight():
    b = timeline.build(VALUES)
    assert [e["kind"] for e in b["events"]] == ["ignition", "rail_exit", "burnout", "separation", "ignition", "burnout", "apogee", "deployment", "deployment", "landing"]
    assert [p["label"] for p in b["phases"]] == ["Burn: A", "Coast", "Burn: B", "Coast", "Falling, no canopy", "Under the drogue", "Under the main"]
    assert b["parts"][0]["t_landing_s"] == 20.0


def test_map_file():
    text = K.write(VALUES, "T\x07")
    lines = K.read_back(text)
    assert len(lines[1]) == 3 and lines[1][1][2] == 1400.0 and max(K.read_back_error(VALUES, text)) <= 1e-3
    assert text.index("<name>Flight</name>") < text.index("<styleUrl>") and "\x07" not in text
    with pytest.raises(K.KmlError) as e:
        K.write({**VALUES, "environment": {"site": {}, "elevation_m": 0.0}})
    assert e.value.code == "NO_SITE_POSITION"


def test_row_changes_merge_and_are_checked():
    assert simtable.merged({"a": {"b": 1, "c": 2}, "d": [1]}, {"a": {"b": 3}, "d": [2]}) == {"a": {"b": 3, "c": 2}, "d": [2]}
    rows = simtable.check_rows([{"id": "1", "changes": {"environment": {"rail": {"length_m": 2.0}}, "flight": {}}}], {})
    assert rows == [{"id": "1", "name": "Run 1", "changes": {"environment": {"rail": {"length_m": 2.0}}}}]
    for bad in ([{"id": "1"}, {"id": "1"}], [{"id": "1", "changes": {"environment": {"rail": {"length_m": -2}}}}], "x"):
        with pytest.raises(simtable.SimError):
            simtable.check_rows(bad, {})
    assert simtable.status_of(None, "h") == "not_run" and simtable.status_of({"hash": "x", "status": "solved"}, "h") == "outdated"
    assert simtable.status_of({"hash": "h", "status": "aborted"}, "h") == "aborted" and simtable.status_of({"hash": "h", "status": "solved"}, "h") == "up_to_date"


def test_old_projects_keep_their_bytes_and_undo_keeps_results():
    from rocketstudio.core.schema import ProjectSettings
    assert "simulations" not in ProjectSettings().model_dump(mode="json")
    from rocketstudio.api.session import ProjectSession
    s = ProjectSession()
    s.new("x")
    s.set_simulations(rows=[{"id": "a", "name": "A", "changes": {}}])
    assert s.put_simulation_run("a", {"hash": "h", "status": "aborted"}) and not s.put_simulation_run("z", {})
    s.set_simulations(rows=[{"id": "a", "name": "B", "changes": {}}])
    s.undo()
    assert s.simulations()["rows"][0]["name"] == "A" and s.simulations()["runs"]["a"]["hash"] == "h"
    s.undo()
    assert s.simulations() == {}


def test_a_damaged_site_library_is_said_and_left_alone(tmp_path):
    lib = sites.Library(tmp_path)
    s = lib.save({"name": " A   field ", "latitude_deg": 1, "longitude_deg": 2, "elevation_m": 3})
    assert s["name"] == "A field" and lib.all() == [s]
    lib.path.write_text("{", encoding="utf-8")
    with pytest.raises(sites.SiteError) as e:
        lib.all()
    assert e.value.code == "BAD_LIBRARY" and lib.path.read_text(encoding="utf-8") == "{"
    env = sites.onto({"site": {"ceiling_agl_m": 5.0, "gravity_m_s2": 9.8}}, s)
    assert "ceiling_agl_m" not in env["site"] and env["site"]["gravity_m_s2"] == 9.8 and json.dumps(env)
