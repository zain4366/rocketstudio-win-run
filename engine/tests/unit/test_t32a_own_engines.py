"""T32a: the project's own hybrid motor and liquid engine as motors of a configuration (HYB-06, LIQ-18; ADR-037 decisions 5 to 7)."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

from rocketstudio.core.modules import DECLARED, ModuleError
from rocketstudio.motors import own

from t6_helpers import req, start, stop
from t7_helpers import DownEngines, wait_job

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
from t32a import own_engines as part  # noqa: E402


@pytest.fixture(scope="module", params=["hybrid", "liquid"])
def solved(request):
    from rocketstudio.core import pipeline
    from rocketstudio.core.schema import ModuleData, new_project
    w = request.param
    doc = json.loads((ROOT / "examples" / f"{part.EXAMPLE[w]}.rocketstudio").read_text(encoding="utf-8"))
    p = new_project("t", created_utc="2026-12-31T00:00:00.000Z")
    p.modules[w] = ModuleData(inputs=doc["modules"][w]["inputs"])
    pipeline.solve(p, w)
    return w, p.results[w].values, p.modules[w].inputs


def config(key: str, count: int = 1) -> dict:
    return {"motors": {}, "active": "a", "configurations": [{"id": "a", "name": "A", "stages": [{"name": "", "mounts": [{"motor": key, "count": count}]}]}]}


def test_the_record_holds_the_engines_numbers_and_its_parts_balance(solved):
    w, v, inp = solved
    m = own.motor(f"project:{w}", {w: v, "_inputs": {w: inp}})
    full, empty = part.hand(w, v, inp)
    assert m["cg_full_m"] == pytest.approx(full, abs=1e-9) and m["cg_empty_m"] == pytest.approx(empty, abs=1e-9)
    assert sum(p["full_kg"] for p in m["parts"]) == pytest.approx(m["total_mass_kg"]) and 0 < m["cg_full_m"] < m["length_m"]
    assert sum(p["full_kg"] - p["empty_kg"] for p in m["parts"]) == pytest.approx(m["propellant_mass_kg"])
    assert m["origin"] == "project" and m["warnings"] == []


def test_the_motor_library_depends_on_the_engine_it_flies_and_on_no_other():
    spec = next(s for s in DECLARED if s.id == "motor_library")
    assert spec.dynamic_deps(config("project:hybrid")) == ["hybrid"] and spec.reads_inputs(config("project:hybrid")) == ["hybrid"]
    assert spec.dynamic_deps(config("project:liquid")) == ["liquid"] and spec.reads_inputs(config("project:liquid")) == []
    assert spec.dynamic_deps(config("generic:generic-h")) == [] and spec.dynamic_deps({"configurations": None}) == []


def test_a_cluster_of_the_engine_keeps_each_engines_centres(solved):
    from rocketstudio.motors.module import MotorLibraryInputs, solve
    w, v, inp = solved
    key = f"project:{w}"
    one, two = (solve(MotorLibraryInputs.model_validate(config(key, n)), {w: v, "_inputs": {w: inp}}, {}, None).values["configurations"][0]["stages"][0]["mounts"][0] for n in (1, 2))
    assert two["total_mass_kg"] == pytest.approx(2 * one["total_mass_kg"]) and two["cg_full_m"] == one["cg_full_m"] and two["peak_thrust_N"] == pytest.approx(2 * one["peak_thrust_N"])


@pytest.mark.parametrize("key", list(own.MODULE_OF))
def test_an_engine_that_is_not_solved_is_named_with_its_page(key):
    with pytest.raises(ModuleError) as e:
        own.motor(key, {})
    assert own.PAGES[key] in e.value.fix and e.value.code == f"NO_{own.MODULE_OF[key].upper()}_RESULT"


@pytest.mark.parametrize("solved", ["liquid"], indirect=True)
def test_a_liquid_engine_without_a_burn_time_says_what_is_missing(solved):
    w, v, _ = solved
    with pytest.raises(ModuleError) as e:
        own.liquid_motor(dict(v, tanks=None))
    assert e.value.code == "NO_TANKS" and "burn time" in e.value.fix


@pytest.mark.parametrize("solved", ["hybrid"], indirect=True)
def test_a_hybrid_too_short_for_its_tank_balances_in_the_middle_and_says_so(solved):
    w, v, inp = solved
    short = copy.deepcopy(v)
    short["hardware"]["length_m"] = 0.5
    m = own.hybrid_motor(short, inp)
    assert m["cg_full_m"] == pytest.approx(0.25) and any("leaves no room" in x for x in m["warnings"])
    short["hardware"]["length_m"] = 1.0                       # room for the chamber and a part of the tank
    m = own.hybrid_motor(short, inp)
    assert any("in front of the chamber" in x for x in m["warnings"]) and m["cg_full_m"] < 0.5


def test_motor_files_carry_what_burns_and_read_back(solved):
    from rocketstudio.hybrid import export as hx
    from rocketstudio.io import eng, rse
    from rocketstudio.liquid import export as lx
    w, v, inp = solved
    m = own.motor(f"project:{w}", {w: v, "_inputs": {w: inp}})
    e = eng.read((hx.to_eng(v) if w == "hybrid" else lx.write(v, "eng")).encode())[0]
    r = rse.read((hx.to_rse(v) if w == "hybrid" else lx.write(v, "rse")).encode())[0]
    for got in (e, r):
        assert got["propellant_mass_kg"] == pytest.approx(m["propellant_mass_kg"], abs=1e-4) and got["total_mass_kg"] == pytest.approx(m["total_mass_kg"], abs=1e-4)
        assert got["length_m"] == pytest.approx(m["length_m"], abs=1e-3)
    text = lx.write(v, "eng") if w == "liquid" else hx.to_eng(v)
    assert ("liquid engine" if w == "liquid" else "hybrid motor") in text and "solid" not in text


def test_a_solid_motors_files_are_what_they_were():
    from rocketstudio.solid import export as sol
    v = {"nominal": {"oxidizer_used_kg": None}, "hardware": {"propellant_mass_kg": 1.0}}
    assert sol.motor_kind(v) == "solid" and sol._stays(v) == 0.0


# ----------------------------------------------------------------------------- over HTTP

@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    monkeypatch.setenv("ROCKETSTUDIO_EXPORT_DIR", str(tmp_path / "out"))
    httpd, sc, _ = start(tmp_path, engines=DownEngines())
    ok(httpd.server_port, "POST", "/v1/project/new", {"name": "t32a"})
    yield httpd.server_port
    stop(httpd)


def ok(port, method, path, body=None):
    st, out = req(port, method, path, body)
    assert st in (200, 202), (path, st, out)
    return out


def run(port, module):
    out = wait_job(port, ok(port, "POST", "/v1/project/solve", {"module": module})["job_id"], timeout=120.0)["result"]["outcomes"]
    assert out[-1]["status"] == "solved", out[-1]


@pytest.mark.parametrize("w", ["hybrid", "liquid"])
def test_the_engine_is_in_the_library_and_goes_into_the_flight(up, w, tmp_path):
    inp = json.loads((ROOT / "examples" / f"{part.EXAMPLE[w]}.rocketstudio").read_text(encoding="utf-8"))["modules"][w]["inputs"]
    key = f"project:{w}"
    ok(up, "POST", "/v1/project/inputs", {"module": w, "inputs": inp})
    st, out = req(up, "POST", "/v1/motors/use", {"key": key})
    assert st == 404 and out["code"] == "NO_MOTOR"                                     # nothing to fly before it is solved
    run(up, w)
    found = ok(up, "POST", "/v1/motors/query", {"filters": {"mine": True}})["records"]
    mine = next(r for r in found if r["key"] == key)
    assert mine["origin"] == "project"
    used = ok(up, "POST", "/v1/motors/use", {"key": key})
    assert used["used"]["key"] == key and used["inputs"]["motors"] == {}
    run(up, "motor_library")
    got = ok(up, "GET", "/v1/motors/configs")["values"]["configurations"][0]["stages"][0]["mounts"][0]
    assert got["cg_full_m"] != got["length_m"] / 2
    if w == "liquid":
        page = ok(up, "GET", "/v1/liquid/page")["results"]["motor"]
        assert [r for r in page["rows"] if r["title"] == "Loaded mass"][0]["value"] == pytest.approx(got["total_mass_kg"])
        for kind in ("eng", "rse", "csv"):
            f = ok(up, "POST", "/v1/liquid/export", {"kind": kind})
            assert Path(f["path"]).read_text(encoding="utf-8")
        st, out = req(up, "POST", "/v1/liquid/export", {"kind": "step"})
        assert st == 400 and out["code"] == "BAD_KIND"
    changed = copy.deepcopy(inp)
    changed["ambient_p_Pa" if w == "hybrid" else "target"] = 9.0e4 if w == "hybrid" else dict(inp["target"], value=5100.0)
    ok(up, "POST", "/v1/project/inputs", {"module": w, "inputs": changed})
    assert ok(up, "GET", "/v1/motors/configs")["status"] == "stale"
