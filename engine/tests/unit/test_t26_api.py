"""T26 over HTTP: options, starting engines, solving through the project, comparison, stability, nozzle, budget, report."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from t6_helpers import req, start, stop
from t7_helpers import DownEngines, wait_job

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, _ = start(tmp_path, engines=DownEngines())
    port = httpd.server_port
    ok(port, "POST", "/v1/project/new", {"name": "t26"})
    yield port
    stop(httpd)


def ok(port, method, path, body=None):
    st, out = req(port, method, path, body)
    assert st in (200, 202), (path, st, out)
    return out


def bad(port, path, body, status, code):
    st, out = req(port, "POST", path, body)
    assert st == status and out["code"] == code and out["fix"] is not None, (st, out)
    return out


def run(port, module):
    return wait_job(port, ok(port, "POST", "/v1/project/solve", {"module": module})["job_id"], timeout=120.0)["result"]["outcomes"]


def engine(port, preset="pressure_fed"):
    d = ok(port, "GET", f"/v1/liquid/defaults?preset={preset}")["inputs"]
    ok(port, "POST", "/v1/liquid/inputs", {"inputs": d})
    return d


def test_options_and_starting_engines(up):
    o = ok(up, "GET", "/v1/liquid/options")
    assert {"LOX", "LH2", "RP-1"} <= {p["id"] for p in o["propellants"]} and len(o["elements"]) == 6 and len(o["cycles"]) == 5 and [p["id"] for p in o["presets"]] == ["pressure_fed", "gas_generator", "expander", "storable"]
    assert o["labels"] == {"cycle": "screening: not turbomachinery design", "other": "screening", "mass": "rough estimate"}
    assert all(p["role"] == "fuel" for p in o["propellants"] if p["can_cool"])
    st, e = req(up, "GET", "/v1/liquid/defaults?preset=nothing")
    assert st == 422 and e["code"] == "UNKNOWN_PRESET"
    assert req(up, "GET", "/v1/liquid/nothing")[0] == 404 and req(up, "POST", "/v1/liquid/options", {})[0] == 405 and req(up, "GET", "/v1/liquid/heat")[0] == 405


def test_an_engine_through_the_project(up):
    assert ok(up, "GET", "/v1/liquid/view")["status"] == "absent"
    bad(up, "/v1/liquid/evaluate", {}, 409, "NO_ENGINE")
    bad(up, "/v1/liquid/stability", {}, 409, "NOT_SOLVED")
    d = engine(up)
    assert run(up, "liquid")[-1]["status"] == "solved"
    v = ok(up, "GET", "/v1/liquid/view")
    assert v["status"] == "solved" and v["picture"]["shapes"] and v["credibility"]
    d["operating"]["pc_Pa"] = 2.5e6
    ok(up, "POST", "/v1/liquid/inputs", {"inputs": d})
    assert ok(up, "GET", "/v1/liquid/view")["status"] == "stale"
    bad(up, "/v1/liquid/stability", {}, 409, "NOT_SOLVED")                                   # an outdated result is not screened as if it were current
    assert ok(up, "POST", "/v1/liquid/evaluate", {})["values"]["operating"]["pc_Pa"] == 2.5e6
    ok(up, "POST", "/v1/project/undo")
    assert ok(up, "GET", "/v1/liquid/view")["inputs"]["operating"]["pc_Pa"] == 2.0e6


def test_wrong_inputs_name_the_field(up):
    d = ok(up, "GET", "/v1/liquid/defaults")["inputs"]
    e = bad(up, "/v1/liquid/inputs", {"inputs": {**d, "operating": {**d["operating"], "of": -1}}}, 422, "BAD_INPUTS")
    assert e["field"] == "operating.of" and ok(up, "GET", "/v1/liquid/view")["status"] == "absent"
    bad(up, "/v1/liquid/inputs", {"inputs": [1]}, 400, "BAD_INPUTS")
    bad(up, "/v1/liquid/evaluate", {"inputs": {**d, "chamber": {"lstar_m": 0.05}}}, 422, "CHAMBER_TOO_SHORT")
    bad(up, "/v1/liquid/stability", {"source": "solid"}, 400, "BAD_SOURCE")
    for td in (0, -1, "soon", True):
        bad(up, "/v1/liquid/stability", {"dead_time_s": td}, 400, "BAD_NUMBER")


def test_tables_and_cycles(up):
    d = ok(up, "GET", "/v1/liquid/defaults?preset=gas_generator")["inputs"]
    h = ok(up, "POST", "/v1/liquid/heat", {"inputs": d})
    for t in (h["flux"], h["jacket"]):
        n = len(t["values"]["x_m"])
        assert n >= 50 and all(len(t["values"][c["key"]]) == n and c["unit"] for c in t["columns"])
        first, *lines = t["csv"].splitlines()
        rows = list(csv.reader(lines))
        assert first == "# screening" and len(rows) == n + 1 and all(len(r) == len(t["columns"]) for r in rows) and rows[0][0] == "From the throat [m]"       # a title with a comma stays one column
        assert float(rows[1][0]) == pytest.approx(t["values"]["x_m"][0], rel=1e-7)
    c = ok(up, "POST", "/v1/liquid/cycles", {"inputs": d})
    by = {r["cycle"]: r for r in c["rows"]}
    assert len(by) == 5 and by["gas_generator"]["status"] == "balanced" and by["expander"]["status"] == "refused" and by["expander"]["error"]["fix"]


def test_nozzle_budget_and_report_read_the_engine(up):
    ok(up, "POST", "/v1/project/open", {"path": str(ROOT / "examples" / "l2-generic-j.rocketstudio"), "discard": True})
    engine(up)
    run(up, "liquid")
    v = ok(up, "GET", "/v1/liquid/view")["values"]
    ok(up, "POST", "/v1/project/inputs", {"module": "nozzle", "inputs": {"engine": {"source": "liquid"}}})
    assert run(up, "nozzle")[-1]["status"] == "solved"
    n = ok(up, "GET", "/v1/nozzle/view")
    assert n["operating"]["throat_area_m2"] == pytest.approx(v["performance"]["throat_area_m2"], rel=1e-9)
    assert req(up, "POST", "/v1/nozzle/geometry", {"throat_diameter_m": 0.02})[0] == 409
    m0 = ok(up, "GET", "/v1/design/build")["mass"]
    ok(up, "POST", "/v1/design/build/set", {"patch": {"liquid_engine": True}})
    m1 = ok(up, "GET", "/v1/design/build")["mass"]
    assert m1["mass_kg"] - m0["mass_kg"] == pytest.approx(v["dry_mass"]["total_kg"]) and "engine" not in m0
    text = json.dumps(ok(up, "POST", "/v1/reports/preview", {"kind": "full_review"})["doc"], ensure_ascii=False)
    assert "Liquid" in text and "rough estimate" in text and "screening" in text and "Pump cycle" not in text


def test_a_changed_engine_makes_the_nozzle_stale(up):
    d = engine(up)
    run(up, "liquid")
    ok(up, "POST", "/v1/project/inputs", {"module": "nozzle", "inputs": {"engine": {"source": "liquid"}}})
    run(up, "nozzle")
    assert ok(up, "GET", "/v1/project/status")["modules"]["nozzle"]["status"] == "solved"
    d["target"]["value"] = 6000.0
    ok(up, "POST", "/v1/liquid/inputs", {"inputs": d})
    s = ok(up, "GET", "/v1/project/status")["modules"]
    assert s["liquid"]["status"] == "stale" and s["nozzle"]["status"] == "stale"


def test_the_propellants_page_does_not_touch_the_engine(up):
    """The engine has propellants of its own. The point of the Propellants page once made it outdated, and one that failed kept it from solving."""
    engine(up)
    run(up, "liquid")
    ok(up, "POST", "/v1/project/inputs", {"module": "thermo", "inputs": {"of": 5.0}})
    s = ok(up, "GET", "/v1/project/status")["modules"]
    assert s["liquid"]["status"] == "solved" and s["thermo"]["status"] == "unsolved"
    d = ok(up, "GET", "/v1/liquid/view")["inputs"]
    d["target"]["value"] = 6000.0
    ok(up, "POST", "/v1/liquid/inputs", {"inputs": d})
    assert [(o["module"], o["status"]) for o in run(up, "liquid")] == [("liquid", "solved")]
