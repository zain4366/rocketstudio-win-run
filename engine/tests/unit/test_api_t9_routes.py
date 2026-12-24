"""T9 sidecar routes and job kinds (PLAN 9; T8 carry-overs): solid.simulate and solid.size as
cancellable jobs through the engine worker, page views built by the engine, exports that are the
engine's own text, the shared nozzle geometry, nothing stored after a cancel."""

import copy
import time

import pytest

from rocketstudio.core.store import RunStore
from rocketstudio.nozzle import export as nexport
from rocketstudio.nozzle import module as nmod
from rocketstudio.solid import checks, export, fmm
from t6_helpers import WSClient, req, start, stop
from t7_helpers import DownEngines, table_engines, wait_job

CANCEL_S = 0.200
MOTOR = checks.demo_motors()["Finocyl"]
SIZING = {"mode": "sizing", "propellant": checks.demo_propellant(),
          "sizing": {"total_impulse_Ns": 2000.0, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.07}}


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    em = table_engines(tmp_path, tmp_path / "user")
    httpd, sc, _ = start(tmp_path, engines=em)
    yield httpd.server_port, sc, em
    stop(httpd)
    em.stop_all()


@pytest.fixture()
def down(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, eng = start(tmp_path, engines=DownEngines())
    yield httpd.server_port, sc, eng
    stop(httpd)


def put(port, module, inputs):
    st, body = req(port, "POST", "/v1/project/inputs", {"module": module, "inputs": inputs})
    assert st == 200, body
    return body


def job(port, kind, params=None):
    st, body = req(port, "POST", "/v1/jobs", {"kind": kind, "params": params or {}})
    assert st == 202, body
    return body["job_id"]


def runs(tmp_path) -> int:
    f = tmp_path / "user" / "runs.sqlite"
    if not f.is_file():
        return 0
    s = RunStore(f)
    try:
        return len(s.list(limit=10000))
    finally:
        s.close()


def test_solid_simulate_runs_in_the_engine_worker_and_stores_the_result(up, tmp_path):
    port, sc, em = up
    req(port, "POST", "/v1/project/new", {"name": "t9"})
    put(port, "solid", MOTOR)
    ws = WSClient(port)
    assert ws.recv()["type"] == "hello"
    jid = job(port, "solid.simulate")
    ev = ws.events(jid, timeout=120.0)
    ws.close()
    assert ev[-1]["type"] == "done", ev[-1]
    fr = [e["data"]["fraction"] for e in ev if e["type"] == "progress"]
    assert len(fr) >= 3 and fr == sorted(fr)
    j = wait_job(port, jid)
    assert j["result"]["where"] == "engine worker" and j["result"]["outcomes"][0]["status"] == "solved"
    st, s = req(port, "GET", "/v1/project/status")
    assert s["modules"]["solid"]["status"] == "solved"
    assert runs(tmp_path) == 1


def test_job_kinds_check_the_mode_and_the_inputs(up):
    port, _, _ = up
    req(port, "POST", "/v1/project/new", {"name": "t9"})
    st, err = req(port, "POST", "/v1/jobs", {"kind": "solid.simulate", "params": {}})
    assert st == 409 and err["code"] == "NO_INPUTS"
    put(port, "solid", MOTOR)
    st, err = req(port, "POST", "/v1/jobs", {"kind": "solid.size", "params": {}})
    assert st == 409 and err["code"] == "WRONG_MODE" and "sizing" in err["fix"]
    put(port, "solid", SIZING)
    st, err = req(port, "POST", "/v1/jobs", {"kind": "solid.simulate", "params": {}})
    assert st == 409 and err["code"] == "WRONG_MODE"
    st, err = req(port, "POST", "/v1/jobs", {"kind": "solid.simulate", "params": {"inputs": {}}})
    assert st == 400 and err["field"] == "params"


@pytest.mark.parametrize("kind,inputs", [("solid.simulate", MOTOR), ("solid.size", SIZING)])
def test_cancel_within_200_ms_and_nothing_stored(up, tmp_path, kind, inputs):
    port, sc, em = up
    req(port, "POST", "/v1/project/new", {"name": "t9"})
    put(port, "solid", inputs)
    times = []
    for k in range(3):
        assert em.engines["thermo"].wait_ready(60.0)
        ws = WSClient(port)
        assert ws.recv()["type"] == "hello"
        jid = job(port, kind)
        got = ws.events(jid, until=("progress", "done", "failed", "cancelled"), timeout=60.0)
        assert got[-1]["type"] == "progress", got[-1]
        time.sleep(0.05 * k)
        t0 = time.perf_counter()
        st, body = req(port, "DELETE", f"/v1/jobs/{jid}")
        assert st == 200 and body["cancelled"] is True
        got = ws.events(jid, timeout=10.0)
        times.append(time.perf_counter() - t0)
        ws.close()
        assert got[-1]["type"] == "cancelled"
        assert wait_job(port, jid)["state"] == "cancelled"
        st, s = req(port, "GET", "/v1/project/status")
        assert s["modules"]["solid"]["status"] == "unsolved"
        st, m = req(port, "GET", "/v1/project/module/solid")
        assert m["result"] is None
    assert max(times) <= CANCEL_S, times
    assert runs(tmp_path) == 0
    # and the next run works
    assert em.engines["thermo"].wait_ready(60.0)
    assert wait_job(port, job(port, kind), timeout=180.0)["state"] == "done"
    assert runs(tmp_path) == 1


def test_fallback_in_the_sidecar_when_the_engine_is_down_is_cancellable(down, tmp_path):
    port, sc, eng = down
    req(port, "POST", "/v1/project/new", {"name": "t9"})
    put(port, "solid", MOTOR)
    jid = job(port, "solid.simulate")
    time.sleep(0.15)
    t0 = time.perf_counter()
    st, body = req(port, "DELETE", f"/v1/jobs/{jid}")
    j = wait_job(port, jid)
    assert st == 200 and j["state"] == "cancelled" and time.perf_counter() - t0 <= 2.0
    st, m = req(port, "GET", "/v1/project/module/solid")
    assert m["result"] is None and eng.calls == []
    j = wait_job(port, job(port, "solid.simulate"), timeout=180.0)
    assert j["state"] == "done" and j["result"]["where"] == "sidecar (engine not available)"


@pytest.fixture()
def solved(down):
    port, sc, eng = down
    req(port, "POST", "/v1/project/new", {"name": "t9 views"})
    motor = copy.deepcopy(checks.demo_motors()["BATES x3"])
    motor["propellant"] = checks.demo_propellant(viscosity=8.0e-5)
    put(port, "solid", motor)
    put(port, "nozzle", nmod.default_inputs("solid"))
    assert wait_job(port, job(port, "solid.simulate"), timeout=180.0)["state"] == "done"
    st, body = req(port, "POST", "/v1/project/solve", {"module": "nozzle"})
    assert wait_job(port, body["job_id"])["state"] == "done"
    return port, sc, motor


def test_views_come_from_the_engine_with_estimate_and_source(solved):
    port, sc, motor = solved
    before = fmm.CALLS
    st, r = req(port, "GET", "/v1/solid/review")
    assert st == 200 and r["status"] == "solved" and r["badge"] == "ESTIMATE" and len(r["thermo_source"]) > 8
    assert r["class"]["designation"].startswith("L ") and r["stale"] is False
    assert {u["item"] for u in r["unverified"]} >= {"burn-rate ranges", "erosive screening"}
    n_t = len(r["curves"]["t_s"])
    for name in ("hot", "cold"):                    # drawn on the nominal time axis without UI arithmetic
        on = r["curves"][name]["on_nominal_t"]
        assert len(on["pc_Pa"]) == len(on["thrust_amb_N"]) == n_t and on["end_s"] == r["curves"][name]["t_s"][-1]
    assert max(r["curves"]["hot"]["on_nominal_t"]["pc_Pa"]) >= max(r["curves"]["pc_Pa"]) >= max(r["curves"]["cold"]["on_nominal_t"]["pc_Pa"])
    st, b = req(port, "GET", "/v1/solid/burnback")
    assert st == 200 and b["fmm_calls"] == 0 and len(b["sets"]) == 1 and b["badge"] == "ESTIMATE"
    st, n = req(port, "GET", "/v1/nozzle/view")
    assert st == 200 and n["status"] == "solved" and n["badge"] == "ESTIMATE" and n["thermo_source"] == r["thermo_source"]
    assert n["geometry_owner"] == {"module": "solid", "throat_diameter_m": "nozzle.throat_diameter_m",
                                   "exit_diameter_m": "nozzle.exit_diameter_m", "half_angle_rad": "nozzle.half_angle_rad"}
    assert n["screening"]["motor"]["agrees"] is True
    assert set(n["shared_geometry"]) >= {"throat_diameter_m", "exit_diameter_m", "half_angle_rad"}   # the default angle is shown too
    assert fmm.CALLS == before
    st, s = req(port, "GET", "/v1/solid/section")
    assert st == 200 and len([p for p in s["parts"] if p["kind"] == "segment"]) == 3
    st, d = req(port, "GET", "/v1/solid/defaults")
    assert st == 200 and d["inputs"]["mode"] == "grain" and {s["id"] for s in d["shapes"]} >= {"bates", "finocyl", "end_burner"}
    assert all(f["key"].endswith(("_m", "s")) or f["quantity"] == "ratio" for sh in d["shapes"] for f in sh["fields"])


def test_unsolved_views_say_so_without_numbers(down):
    port, _, _ = down
    req(port, "POST", "/v1/project/new", {"name": "empty"})
    st, r = req(port, "GET", "/v1/solid/review")
    assert st == 200 and r["status"] == "absent" and r["kpis"] == [] and r["curves"] is None
    st, n = req(port, "GET", "/v1/nozzle/view")
    assert st == 200 and n["status"] == "absent" and n["contour"] is None
    st, b = req(port, "GET", "/v1/solid/burnback")
    assert st == 200 and b["sets"] == []


def test_preview_routes_answer_without_solving(down):
    port, _, _ = down
    before = fmm.CALLS
    st, p = req(port, "POST", "/v1/solid/preview", {"segment": checks.SHAPE_EXAMPLES["finocyl"]})
    assert st == 200 and p["outline"] and fmm.CALLS == before
    st, p = req(port, "POST", "/v1/solid/preview", {"segment": {"shape": "bates", "outer_diameter_m": 0.05, "length_m": 0.1, "core_diameter_m": 0.09}})
    assert st == 200 and p["error"]["field"] == "core_diameter_m"
    st, c = req(port, "POST", "/v1/nozzle/preview", {"geometry": {"type": "bell", "throat_diameter_m": 0.014, "exit_diameter_m": 0.0443, "bell_fraction": 0.8}})
    assert st == 200 and len(c["contour"]["x_m"]) >= 100 and c["geometry"]["type"] == "bell"
    st, err = req(port, "POST", "/v1/nozzle/preview", {"geometry": {"type": "bell", "throat_diameter_m": 0.014, "exit_diameter_m": 0.001}})
    assert st == 422 and err["code"] == "BAD_VALUE" and err["field"] == "exit_diameter_m"


def test_throat_change_from_either_page_marks_everything_stale(solved):
    port, sc, motor = solved
    st, li = req(port, "GET", "/v1/propellants/loss-inputs")
    assert li["from"] == "project" and li["stale"] is False
    # from the Solid Motor page
    req(port, "POST", "/v1/project/inputs", {"module": "solid", "set": {"nozzle.throat_diameter_m": 0.0145}})
    st, s = req(port, "GET", "/v1/project/status")
    assert s["modules"]["solid"]["status"] == "stale" and s["modules"]["nozzle"]["status"] == "stale"
    assert req(port, "GET", "/v1/propellants/loss-inputs")[1]["stale"] is True
    assert req(port, "GET", "/v1/solid/review")[1]["stale"] is True and req(port, "GET", "/v1/nozzle/view")[1]["stale"] is True
    req(port, "POST", "/v1/project/undo")
    st, s = req(port, "GET", "/v1/project/status")
    assert s["modules"]["solid"]["status"] == "solved" and s["modules"]["nozzle"]["status"] == "solved"
    # from the Nozzle page: the same project input through the page's own route
    st, body = req(port, "POST", "/v1/nozzle/geometry", {"throat_diameter_m": 0.0146})
    assert st == 200 and body["modules"]["solid"]["status"] == "stale" and body["modules"]["nozzle"]["status"] == "stale"
    st, m = req(port, "GET", "/v1/project/module/solid")
    assert m["inputs"]["nozzle"]["throat_diameter_m"] == 0.0146
    st, mn = req(port, "GET", "/v1/project/module/nozzle")
    assert mn["inputs"].get("geometry") is None
    assert req(port, "GET", "/v1/propellants/loss-inputs")[1]["throat_diameter_m"] == 0.0146
    st, err = req(port, "POST", "/v1/nozzle/geometry", {"wall_thickness_m": 0.002})
    assert st == 400 and err["code"] == "BAD_FIELD"


def test_exports_are_the_engine_text(solved, tmp_path):
    port, sc, motor = solved
    st, m = req(port, "GET", "/v1/project/module/solid")
    values, inputs = m["result"]["values"], m["inputs"]
    dx = export.to_dxf(values, inputs)
    want = {"eng": export.to_eng(values), "rse": export.to_rse(values), "csv": export.to_csv(values),
            "dxf_section": dx["section"], "dxf_port": dx["port"]}
    for kind, text in want.items():
        st, out = req(port, "POST", "/v1/solid/export", {"kind": kind})
        assert st == 200, out
        assert open(out["path"], encoding="utf-8", newline="").read() == text, kind
    st, mn = req(port, "GET", "/v1/project/module/nozzle")
    nv = mn["result"]["values"]
    for kind, text in (("dxf", nexport.to_dxf(nv)), ("csv", nexport.to_csv(nv))):
        st, out = req(port, "POST", "/v1/nozzle/export", {"kind": kind})
        assert st == 200 and open(out["path"], encoding="utf-8", newline="").read() == text
    st, pv = req(port, "GET", "/v1/nozzle/export-preview")
    assert st == 200 and pv["units"] == "mm" and pv["points"] == len(nv["contour"]["x_m"]) and pv["hash"] == nexport.entities_hash(nexport.entities(nv))
    st, d = req(port, "GET", "/v1/solid/drawings")
    assert st == 200 and {x["id"] for x in d["drawings"]} == {"section", "port"}
    for x in d["drawings"]:
        assert x["entities"] and x["title_block"]["project"] == "t9 views" and x["title_block"]["units"] == "mm" and x["points"] > 0
        assert set(x["title_block"]) >= {"project", "drawing", "scale", "units", "date", "revision", "state", "app"}
    st, err = req(port, "POST", "/v1/solid/export", {"kind": "exe"})
    assert st == 400 and err["code"] == "BAD_KIND"


def test_export_of_a_stale_or_unsolved_motor_is_refused(down):
    port, _, _ = down
    req(port, "POST", "/v1/project/new", {"name": "x"})
    put(port, "solid", checks.demo_motors()["BATES x3"])
    st, err = req(port, "POST", "/v1/solid/export", {"kind": "eng"})
    assert st == 409 and err["code"] == "NOT_SOLVED" and "Simulate" in err["fix"]


def test_apply_proposal_turns_a_sizing_result_into_a_grain_definition(down):
    port, _, _ = down
    req(port, "POST", "/v1/project/new", {"name": "size"})
    put(port, "solid", SIZING)
    assert wait_job(port, job(port, "solid.size"), timeout=300.0)["state"] == "done"
    st, r = req(port, "GET", "/v1/solid/review")
    assert r["mode"] == "sizing" and [t["target"] for t in r["targets"]] == ["total_impulse_Ns", "burn_time_s", "max_pc_Pa", "grain_od_m"]
    assert all(t["state"] in ("met", "close", "missed") for t in r["targets"])
    st, s = req(port, "POST", "/v1/solid/apply-proposal")
    assert st == 200 and s["modules"]["solid"]["status"] == "stale"          # the sizing result no longer matches the inputs
    st, m = req(port, "GET", "/v1/project/module/solid")
    assert m["inputs"]["mode"] == "grain" and len(m["inputs"]["segments"]) >= 1 and m["inputs"]["nozzle"]["throat_diameter_m"] > 0
    assert m["inputs"]["sizing"]["total_impulse_Ns"] == 2000.0                     # the targets stay for the comparison
    st, s = req(port, "POST", "/v1/project/undo")
    assert req(port, "GET", "/v1/project/module/solid")[1]["inputs"]["mode"] == "sizing"
