"""T7 sidecar routes of the Propellants page (UI_SPEC 5.2): library and custom records (PRP-04,
PRP-05, PRP-07), the solved point's view with the data source used (PRP-06, UX-PR2, UX-PR4), the
loss build-up (PRP-08) and solving through the fallback tiers when the thermochemistry engine is
not available. Runs without NASA CEA."""

import json

import pytest

from t6_helpers import req, start, stop
from t7_helpers import THERMO_INPUTS, DownEngines, table_engines, wait_job

SRC = "Supplier data sheet, revision B, 2025, table 2"


@pytest.fixture()
def down(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, eng = start(tmp_path, engines=DownEngines())
    yield httpd.server_port, sc, eng
    stop(httpd)


def solve(port):
    st, _ = req(port, "POST", "/v1/project/new", {"name": "t7"})
    assert st == 200
    st, body = req(port, "POST", "/v1/project/inputs", {"module": "thermo", "inputs": THERMO_INPUTS})
    assert st == 200, body
    st, body = req(port, "POST", "/v1/project/solve", {"module": "thermo"})
    assert st == 202, body
    return wait_job(port, body["job_id"])


def test_UX_PR4_library_route_lists_records_with_sources(down):
    port, _, _ = down
    st, lib = req(port, "GET", "/v1/propellants/library")
    assert st == 200
    assert len(lib["liquids"]) >= 12 and len(lib["hybrid_pairs"]) == 5 and len(lib["solids"]) == 4
    for g in ("liquids", "hybrid_pairs", "solids", "ingredients"):
        assert all(r.get("source") for r in lib[g]), g
    assert lib["custom"] == {"ingredients": [], "propellants": []} and lib["custom_problem"] is None
    assert len(lib["tables"]) >= 6 and all(t["source"] for t in lib["tables"])
    assert "PRP-07" in lib["rule"] and lib["engine"] == "error"
    pmma = next(r for r in lib["hybrid_pairs"] if r["id"] == "GOX/PMMA")
    assert pmma["status"] == "unavailable" and pmma["reason"]


def test_PRP_05_custom_routes_save_export_import_remove(down, tmp_path):
    port, sc, _ = down
    rec = {"id": "Vendor X", "kind": "solid", "source": SRC,
           "reference_performance": {"Tc_K": 2900.0, "M_kg_mol": 0.0245, "gamma": 1.21, "pc_Pa": 6.9e6, "source": SRC}}
    st, body = req(port, "POST", "/v1/propellants/custom", {"kind": "propellant", "record": rec})
    assert st == 200, body
    assert body["saved"]["fuel"][0]["name"] == "ref:Vendor X"
    st, lib = req(port, "GET", "/v1/propellants/library")
    assert [p["id"] for p in lib["custom"]["propellants"]] == ["Vendor X"]
    # the shareable file
    st, ex = req(port, "POST", "/v1/propellants/custom/export", {})
    assert st == 200 and ex["propellants"] == 1
    text = open(ex["path"], encoding="utf-8").read()
    assert json.loads(text)["schema"] == "rocketstudio.propellant-library/1"
    st, body = req(port, "POST", "/v1/propellants/custom/remove", {"kind": "propellant", "id": "Vendor X"})
    assert st == 200 and body["removed"] is True
    st, body = req(port, "POST", "/v1/propellants/custom/import", {"text": text})
    assert st == 200 and body["imported"] == {"ingredients": 0, "propellants": 1}
    # PRP-07 at the route: refused with the field named, nothing stored
    bad = dict(rec, id="Vendor Y", mixing_procedure="...")
    st, err = req(port, "POST", "/v1/propellants/custom", {"kind": "propellant", "record": bad})
    assert st == 422 and err["code"] == "PRP07" and "mixing_procedure" in err["why"]
    st, err = req(port, "POST", "/v1/propellants/custom/import", {"text": json.dumps({"schema": "rocketstudio.propellant-library/1",
                                                                                      "propellants": [bad]})})
    assert st == 422 and err["code"] == "PRP07"
    st, lib = req(port, "GET", "/v1/propellants/library")
    assert [p["id"] for p in lib["custom"]["propellants"]] == ["Vendor X"]
    st, err = req(port, "POST", "/v1/propellants/custom", {"kind": "ingredient", "record": {"id": "a", "formula": {"C": 1}}})
    assert st == 422 and err["field"] == "dHf_kJ_per_mol"


def test_PRP_06_solve_uses_the_embedded_table_when_the_engine_is_down(down):
    port, _, eng = down
    job = solve(port)
    assert job["state"] == "done", job
    assert job["result"]["fallback"] is True and job["result"]["outcomes"][-1]["status"] == "solved"
    assert eng.calls == []                                    # the engine in the error state was not asked
    st, v = req(port, "GET", "/v1/propellants/point")
    assert st == 200 and v["status"] == "solved"
    assert v["source"]["kind"] == "table" and v["source"]["badge"] == "ESTIMATE"
    assert v["source"]["label"].startswith("Embedded table") and "NASA CEA 3.3.4" in v["source"]["label"]
    assert [k["id"] for k in v["kpis"]] == ["cstar", "Tc", "Isp_vac", "Isp_sl", "gamma", "M"]
    assert all(isinstance(k["value"], float) for k in v["kpis"])
    assert v["credibility"]["badge"] == "ESTIMATE" and v["credibility"]["method_id"] == "thermo.table.interpolated"
    assert v["stations"]["columns"] == ["Chamber", "Throat", "Exit"] and len(v["stations"]["rows"]) >= 10
    assert v["engine"] == "error" and any("embedded table used" in w for w in v["warnings"])
    st, mod = req(port, "GET", "/v1/project/module/thermo")
    assert mod["result"]["provenance"]["settings"] == {"thermo_sources": ["table", "screening"]}


def test_PRP_06_screening_through_the_routes(down):
    port, _, _ = down
    rec = {"id": "Vendor X", "kind": "solid", "source": SRC,
           "reference_performance": {"Tc_K": 2900.0, "M_kg_mol": 0.0245, "gamma": 1.21, "pc_Pa": 6.9e6, "source": SRC}}
    assert req(port, "POST", "/v1/propellants/custom", {"kind": "propellant", "record": rec})[0] == 200
    req(port, "POST", "/v1/project/new", {"name": "t7"})
    inputs = dict(THERMO_INPUTS, propellants={"fuel": [{"name": "ref:Vendor X", "fraction": 1.0, "T_K": None}], "oxidizer": []},
                  of=0.0, pc_Pa=5e6, eps=8.0)
    assert req(port, "POST", "/v1/project/inputs", {"module": "thermo", "inputs": inputs})[0] == 200
    st, body = req(port, "POST", "/v1/project/solve", {"module": "thermo"})
    job = wait_job(port, body["job_id"])
    assert job["state"] == "done", job
    st, v = req(port, "GET", "/v1/propellants/point")
    assert v["source"]["kind"] == "screening" and v["source"]["badge"] == "ESTIMATE"
    assert v["source"]["name"] == "Screening estimate" and SRC in v["source"]["label"]


def test_PRP_06_no_source_is_a_failed_result_with_the_reasons(down):
    port, _, _ = down
    req(port, "POST", "/v1/project/new", {"name": "t7"})
    inputs = dict(THERMO_INPUTS, of=6.0)                       # outside the LOX/RP-1 table
    req(port, "POST", "/v1/project/inputs", {"module": "thermo", "inputs": inputs})
    st, body = req(port, "POST", "/v1/project/solve", {"module": "thermo"})
    wait_job(port, body["job_id"])
    st, v = req(port, "GET", "/v1/propellants/point")
    assert v["status"] == "failed" and v["error"]["code"] == "NO_DATA_SOURCE" and "outside the table" in v["error"]["why"]
    assert v["kpis"] == [] and v["source"] is None


def test_PRP_08_losses_route(down):
    port, _, _ = down
    st, err = req(port, "POST", "/v1/propellants/losses", {"inputs": {}})
    assert st == 409 and err["code"] == "NO_IDEAL_POINT"
    assert solve(port)["state"] == "done"
    st, out = req(port, "POST", "/v1/propellants/losses", {"inputs": {"boundary_layer": {"throat_diameter_m": 0.03, "time_s": 2.0}}})
    assert st == 200, out
    assert [r["id"] for r in out["rows"]] == ["divergence", "boundary_layer", "kinetic", "two_phase", "erosion"]
    assert out["badge"] == "ESTIMATE" and out["credibility"]["badge"] == "ESTIMATE"
    assert out["credibility"]["method_id"] == "propellants.losses.buildup"
    assert out["delivered"]["Isp_vac_s"] < out["ideal"]["Isp_vac_s"] and out["stale"] is False
    assert out["ideal_source"]["kind"] == "table"
    st, err = req(port, "POST", "/v1/propellants/losses", {"inputs": {"divergence": {"half_angle_rad": 3.0}}})
    assert st == 422 and err["field"] == "divergence.half_angle_rad"
    # after an input change the build-up says it belongs to a stale point
    req(port, "POST", "/v1/project/inputs", {"module": "thermo", "set": {"pc_Pa": 6.0e6}})
    st, out = req(port, "POST", "/v1/propellants/losses", {"inputs": {}})
    assert st == 200 and out["stale"] is True


def test_routes_methods_and_unknown(down):
    port, _, _ = down
    assert req(port, "POST", "/v1/propellants/library", {})[0] == 405
    assert req(port, "GET", "/v1/propellants/losses")[0] == 405
    assert req(port, "GET", "/v1/propellants/nothing")[0] == 404
    assert req(port, "GET", "/v1/propellants/library", token=False)[0] == 401


def test_solve_runs_in_the_engine_worker_when_it_is_up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    em = table_engines(tmp_path, tmp_path / "user")
    httpd, sc, _ = start(tmp_path, engines=em)
    try:
        port = httpd.server_port
        job = solve(port)
        assert job["state"] == "done" and "fallback" not in job["result"]
        st, v = req(port, "GET", "/v1/propellants/point")
        assert v["source"]["kind"] == "table" and v["engine"] == "ready"
    finally:
        stop(httpd)
        em.stop_all()


def test_csp_allows_only_the_two_style_forms_the_heat_map_needs():
    """ADR-008 addendum (T7): Plotly needs one empty <style> element and style attributes. Scripts,
    style blocks with content and every remote origin stay blocked."""
    from rocketstudio.api.server import csp_for
    csp = dict(part.strip().split(" ", 1) for part in csp_for(1234, "/").split(";") if " " in part.strip())
    assert csp["script-src"] == "'self'" and csp["default-src"] == "'self'"
    assert csp["style-src"] == "'self' 'sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU='"      # sha256 of the empty string
    assert "unsafe-inline" not in csp["style-src"] and csp["style-src-attr"] == "'unsafe-inline'"
    import base64
    import hashlib
    assert base64.b64encode(hashlib.sha256(b"").digest()).decode() in csp["style-src"]
    assert csp["connect-src"] == "'self' ws://127.0.0.1:1234 ws://localhost:1234" and csp["object-src"] == "'none'"
    assert "http" not in csp_for(1234, "/").replace("ws://", "")
