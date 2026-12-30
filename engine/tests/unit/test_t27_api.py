"""T27 over HTTP: the Liquid Engine page, the nozzle on a liquid engine, contours by characteristics, the 3-D scene, STEP and STL."""

from __future__ import annotations

import base64
import struct
from pathlib import Path

import pytest

from t6_helpers import req, start, stop
from t7_helpers import DownEngines, wait_job


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    monkeypatch.setenv("ROCKETSTUDIO_EXPORT_DIR", str(tmp_path / "out"))
    httpd, sc, _ = start(tmp_path, engines=DownEngines())
    ok(httpd.server_port, "POST", "/v1/project/new", {"name": "t27"})
    yield httpd.server_port
    stop(httpd)


def ok(port, method, path, body=None):
    st, out = req(port, method, path, body)
    assert st in (200, 202), (path, st, out)
    return out


def bad(port, path, body, status, code):
    st, out = req(port, "POST", path, body)
    assert st == status and out["code"] == code and out["message"], (st, out)
    return out


def run(port, module):
    out = wait_job(port, ok(port, "POST", "/v1/project/solve", {"module": module})["job_id"], timeout=120.0)["result"]["outcomes"]
    assert out[-1]["status"] == "solved", out[-1]
    return out


def put(port, module, inputs):
    ok(port, "POST", "/v1/project/inputs", {"module": module, "inputs": inputs})


def engine(port, preset="pressure_fed", **more):
    d = ok(port, "GET", f"/v1/liquid/defaults?preset={preset}")["inputs"]
    for k, v in more.items():
        d[k] = {**(d.get(k) or {}), **v}
    ok(port, "POST", "/v1/liquid/inputs", {"inputs": d})
    return d


def alone(port, **contour):
    d = ok(port, "GET", "/v1/nozzle/defaults")["standalone"]
    d["contour"].update(contour)
    put(port, "nozzle", d)
    return d


def test_the_page_before_with_and_after_a_result(up):
    p = ok(up, "GET", "/v1/liquid/page")
    assert p["status"] == "absent" and p["results"] is None
    d = engine(up)
    assert ok(up, "GET", "/v1/liquid/page")["results"] is None
    run(up, "liquid")
    p = ok(up, "GET", "/v1/liquid/page")
    v = ok(up, "GET", "/v1/liquid/view")["values"]
    r = p["results"]
    assert {k["id"]: k["value"] for k in r["kpis"]}["thrust_vac"] == v["engine"]["thrust_vac_N"] and r["solve"]["state"] == "converged" and not r["solve"]["stale"]
    ok(up, "POST", "/v1/liquid/inputs", {"inputs": {**d, "operating": {**d["operating"], "pc_Pa": 2.4e6}}})
    p = ok(up, "GET", "/v1/liquid/page")
    assert p["status"] == "stale" and p["results"]["solve"]["stale"] and p["why"]
    assert req(up, "POST", "/v1/liquid/page", {})[0] == 405 and req(up, "GET", "/v1/nozzle/scene")[0] == 405


def test_an_engine_that_cannot_be_solved_says_why(up):
    engine(up, "expander", operating={"pc_Pa": 1.5e7})
    out = wait_job(up, ok(up, "POST", "/v1/project/solve", {"module": "liquid"})["job_id"], timeout=120.0)
    p = ok(up, "GET", "/v1/liquid/page")
    assert p["results"] is None and p["error"]["code"] == "NO_BALANCE" and p["error"]["fix"], out


def test_operating_point_of_the_propellants_page(up):
    bad(up, "/v1/liquid/point", {}, 409, "NO_POINT")
    t = {"propellants": {"fuel": [{"name": "RP-1"}], "oxidizer": [{"name": "LOX"}]}, "of": 2.3, "pc_Pa": 3.1e6, "pe_Pa": 7.0e4}
    put(up, "thermo", t)
    p = ok(up, "POST", "/v1/liquid/point", {})
    assert p["propellant"] == {"oxidizer": "LOX", "fuel": "RP-1", "model": "shifting"} and p["operating"] == {"pc_Pa": 3.1e6, "of": 2.3, "pe_Pa": 7.0e4, "ambient_p_Pa": 101325.0}
    assert ok(up, "GET", "/v1/liquid/page")["status"] == "absent"                             # it only answers; the page writes
    put(up, "thermo", {**t, "propellants": {"fuel": [{"name": "HTPB"}], "oxidizer": [{"name": "LOX"}]}})
    e = bad(up, "/v1/liquid/point", {}, 409, "NOT_A_LIQUID")
    assert e["field"] == "propellant.fuel" and "RP-1" in e["fix"]
    put(up, "thermo", {**t, "pc_Pa": 9.0e7})
    assert bad(up, "/v1/liquid/point", {}, 422, "BAD_INPUTS")["field"] == "operating.pc_Pa"


def test_cycles_side_by_side_and_dead_time(up):
    engine(up, "gas_generator")
    c = ok(up, "POST", "/v1/liquid/compare", {})
    assert len(c["rows"]) == 5 and c["rows"][0]["title"] and any(r["ok"] for r in c["rows"]) and all(r["why"] for r in c["rows"] if not r["ok"])
    bad(up, "/v1/liquid/dead-time", {"dead_time_s": 1e-3}, 409, "NOT_SOLVED")
    engine(up)
    run(up, "liquid")
    a, b = (ok(up, "POST", "/v1/liquid/dead-time", {"dead_time_s": t})["chugging"] for t in (1e-4, 5e-3))
    assert a["stable"] is True and b["stable"] is False and b["verdict"] == "swings grow"
    assert ok(up, "GET", "/v1/liquid/page")["results"]["stability"]["chugging"]["stable"] is None      # nothing stored


def test_nozzle_of_the_liquid_engine(up):
    d = ok(up, "GET", "/v1/nozzle/defaults")
    assert d["has_engine"] is False and d["with_engine"]["engine"]["source"] == "liquid"
    engine(up, chamber={"nozzle": "conical"})
    d = ok(up, "GET", "/v1/nozzle/defaults")
    assert d["has_engine"] and d["with_engine"]["contour"]["type"] == "conical"
    engine(up)
    n = ok(up, "GET", "/v1/nozzle/defaults")["with_engine"]
    assert n["contour"]["type"] == "bell" and abs(n["contour"]["convergent_half_angle_rad"] - 0.5235987755982988) < 1e-12
    put(up, "nozzle", n)
    bad(up, "/v1/nozzle/preview", {}, 409, "ENGINE_NOT_SOLVED")
    run(up, "nozzle")                                                                        # solves the engine first
    v = ok(up, "GET", "/v1/nozzle/view")
    ch = ok(up, "GET", "/v1/liquid/view")["values"]["chamber"]
    assert v["geometry_owner"] == {"module": "liquid"} and v["shared_geometry"]["throat_diameter_m"] == ch["throat_diameter_m"] and v["geometry"]["throat_diameter_m"] == ch["throat_diameter_m"]
    assert v["engine_note"] is None and v["has_engine"] and v["engine_status"] == "solved" and v["chamber"]["length_m"] == ch["cylinder_length_m"]
    bad(up, "/v1/nozzle/geometry", {"throat_diameter_m": 0.03}, 409, "SET_BY_ENGINE")
    p = ok(up, "POST", "/v1/nozzle/preview", {})
    assert abs(p["geometry"]["length_m"] / ch["nozzle_length_m"] - 1) < 1e-9 and p["warnings"] is not None
    n["contour"]["type"] = "tic"
    put(up, "nozzle", n)
    run(up, "nozzle")
    v = ok(up, "GET", "/v1/nozzle/view")
    assert v["geometry"]["type"] == "tic" and "truncated ideal" in v["engine_note"] and any("not changed" in w for w in v["warnings"])


def test_preview_of_a_contour_by_characteristics_uses_the_gas(up):
    d = alone(up, type="moc")
    a = ok(up, "POST", "/v1/nozzle/preview", {})
    d["gas"]["gamma"] = 1.3
    put(up, "nozzle", d)
    b = ok(up, "POST", "/v1/nozzle/preview", {})
    assert a["geometry"]["gamma"] == 1.2 and b["geometry"]["gamma"] == 1.3 and a["geometry"]["length_m"] != b["geometry"]["length_m"] and not b["warnings"]
    from rocketstudio.solid import view as sview
    s = sview.defaults()
    ok(up, "POST", "/v1/project/new", {"name": "motor"})
    put(up, "solid", s["inputs"] if "inputs" in s else s["example"])
    n = ok(up, "GET", "/v1/nozzle/defaults")["with_motor"]
    n["contour"]["type"] = "tic"
    put(up, "nozzle", n)
    c = ok(up, "POST", "/v1/nozzle/preview", {})
    assert c["geometry"]["gamma"] == 1.2 and "no result yet" in c["warnings"][-1]


def test_scene_solids(up):
    alone(up)
    bad(up, "/v1/nozzle/scene", {}, 409, "NOT_SOLVED")
    run(up, "nozzle")
    a = ok(up, "POST", "/v1/nozzle/scene", {})
    k = a["scene"]["keys"][0]
    m = a["scene"]["meshes"][k]
    pts = struct.unpack(f"<{m['points'] * 6}f", base64.b64decode(m["v"]))
    assert min(pts[0::6]) >= -1e-7 and abs(max(pts[0::6]) - a["dimensions"]["length_m"]) < 1e-6 and m["triangles"] == a["triangles"] and not a["stale"]
    assert ok(up, "POST", "/v1/nozzle/scene", {"have": [k]})["scene"]["meshes"] == {}
    w = ok(up, "POST", "/v1/nozzle/scene", {"solid": "wall", "wall_m": 0.004, "chamber_length_m": 0.1})
    assert w["dimensions"]["length_m"] == pytest.approx(a["dimensions"]["length_m"] + 0.1) and w["scene"]["keys"][0] != k
    assert bad(up, "/v1/nozzle/scene", {"solid": "wall"}, 422, "WALL_NEEDED")["field"] == "wall_m"
    bad(up, "/v1/nozzle/scene", {"solid": "cheese"}, 422, "BAD_SOLID")
    bad(up, "/v1/nozzle/scene", {"wall_m": -1, "solid": "wall"}, 400, "BAD_VALUE")
    assert bad(up, "/v1/nozzle/scene", {"chamber": True}, 409, "NO_CHAMBER")["fix"]


def test_saved_solids(up, tmp_path):
    d = alone(up)
    bad(up, "/v1/nozzle/export", {"kind": "step"}, 409, "NOT_SOLVED")
    run(up, "nozzle")
    r = ok(up, "POST", "/v1/nozzle/export", {"kind": "stl"})
    raw = Path(r["path"]).read_bytes()
    assert r["path"].endswith("t27_nozzle_gas.stl") and len(raw) == 84 + 50 * struct.unpack("<I", raw[80:84])[0]
    s = ok(up, "POST", "/v1/nozzle/export", {"kind": "step", "solid": "wall", "wall_m": 0.004, "chamber_length_m": 0.05})
    text = Path(s["path"]).read_text(encoding="ascii")
    assert s["path"].endswith("t27_nozzle_wall_chamber.step") and text.startswith("ISO-10303-21;") and "AP214" in text.upper().replace("_", "") or "AUTOMOTIVE_DESIGN" in text
    bad(up, "/v1/nozzle/export", {"kind": "step", "solid": "wall"}, 422, "WALL_NEEDED")
    assert "step" in bad(up, "/v1/nozzle/export", {"kind": "iges"}, 400, "BAD_KIND")["fix"]
    d["geometry"]["exit_diameter_m"] = 0.07
    put(up, "nozzle", d)
    for k in ("stl", "step", "dxf", "csv"):
        bad(up, "/v1/nozzle/export", {"kind": k}, 409, "NOT_SOLVED")
    assert ok(up, "POST", "/v1/nozzle/scene", {})["stale"] is True
