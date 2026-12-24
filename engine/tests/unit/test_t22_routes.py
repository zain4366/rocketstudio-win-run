"""T22 sidecar routes: importing an aero table and choosing it per curve (AER-04, UX-AE2), high angle, roll and wind (AER-09, AER-10,
AER-11), and the structures page's state, inputs, solve and instant (UX-SR1), each edit one undo step."""

import base64

import pytest

from t14_helpers import env_inputs, ml_inputs, rocket
from t6_helpers import req, start, stop

TABLE = "Mach,Cd\n0.1,0.5\n0.5,0.45\n1.0,0.7\n"
FULL = "Mach,Cd,CNalpha (per rad)\n0.1,0.5,12\n0.5,0.45,12.5\n1.0,0.7,14\n"


@pytest.fixture()
def srv(tmp_path):
    httpd, sc, _ = start(tmp_path)
    d = rocket()
    port = httpd.server_port
    req(port, "POST", "/v1/project/new", {"name": "t22"})
    sc.session.set_many({"motor_library": ml_inputs(d), "design": d, "aero": {}, "environment": env_inputs(levels=[(0.0, 5.0, 270.0)]), "recovery": {},
                         "flight": {"engine": "3dof"}})
    yield port, sc
    stop(httpd)


def _rev(port):
    return req(port, "GET", "/v1/project/status")[1].get("revision")


def _solve(sc, module):
    from rocketstudio.api.worker import pipeline_solve
    r = pipeline_solve({"document": sc.session.document(), "module": module, "use_cache": False, "force": True, "store": None, "settings": None}, None, None)
    sc.session.merge_solved(r["document"], ["design", "motor_library", "aero", "environment", "recovery", "flight", "structures"])


def test_AER_04_import_choose_and_undo(srv):
    port, sc = srv
    st, s = req(port, "GET", "/v1/aero/state")
    assert st == 200 and s["imported"] is None and next(x for x in s["sources"] if x["id"] == "imported")["available"] is False
    st, e = req(port, "POST", "/v1/aero/source", {"cd": "imported", "cna": "builtin"})
    assert st == 422 and e["code"] == "SOURCE_UNAVAILABLE"
    before, r0 = sc.session.inputs_of("aero"), _rev(port)
    st, s = req(port, "POST", "/v1/aero/import", {"name": "C:\\x\\ras.csv", "base64": base64.b64encode(TABLE.encode()).decode()})
    src = next(x for x in s["sources"] if x["id"] == "imported")
    assert st == 200 and s["imported"]["name"] == "ras.csv" and src["curves"] == {"cd": True, "cna": False} and _rev(port) == r0 + 1
    assert s["flight_source"] == {"cd": "builtin", "cna": "builtin"}                 # an import chooses nothing by itself
    assert req(port, "POST", "/v1/aero/source", {"cd": "imported", "cna": "imported"})[1]["code"] == "SOURCE_UNAVAILABLE"
    st, s = req(port, "POST", "/v1/aero/source", {"cd": "imported", "cna": "builtin"})
    assert st == 200 and s["flight_source"]["cd"] == "imported" and _rev(port) == r0 + 2
    st, sw = req(port, "POST", "/v1/aero/sweep", {"variable": "mach", "start": 0.05, "stop": 0.5, "points": 10})
    o = sw["overlays"][0]
    assert o["cd"][0] is None and o["cd"][-1] == pytest.approx(0.45) and "cna" not in o
    st, s = req(port, "POST", "/v1/aero/import/clear", {})
    assert s["imported"] is None and s["flight_source"]["cd"] == "builtin"
    for _ in range(3):
        req(port, "POST", "/v1/project/undo", {})
    assert sc.session.inputs_of("aero") == before


def test_AER_04_a_bad_file_is_named_and_changes_nothing(srv):
    port, sc = srv
    r0 = _rev(port)
    st, e = req(port, "POST", "/v1/aero/import", {"name": "x.csv", "text": "Mach,Cd\n0.1,abc\n0.2,0.4\n"})
    assert st == 422 and e["code"] == "AERO_TABLE_NOT_A_NUMBER" and "abc" in e["message"] and e["fix"]
    assert _rev(port) == r0 and "imported" not in (sc.session.inputs_of("aero") or {})


def test_AER_04_a_new_table_without_the_curve_gives_the_flight_the_builtin_back(srv):
    port, _ = srv
    req(port, "POST", "/v1/aero/import", {"name": "a.csv", "text": FULL})
    assert req(port, "POST", "/v1/aero/source", {"cd": "imported", "cna": "imported"})[0] == 200
    st, s = req(port, "POST", "/v1/aero/import", {"name": "b.csv", "text": TABLE})
    assert s["flight_source"] == {"cd": "imported", "cna": "builtin"}


def test_AER_09_10_11_routes(srv):
    port, _ = srv
    st, h = req(port, "POST", "/v1/aero/high-alpha", {"mach": 0.3, "alpha_max_deg": 20, "step_deg": 2})
    assert st == 200 and len(h["alpha_deg"]) == 11 and h["badge"] == "ESTIMATE"
    st, r = req(port, "POST", "/v1/aero/roll-wind", {"angle_deg": 0.5})
    assert st == 200 and r["misalignment"]["angle_deg"] == 0.5 and r["weathercock"]["own"] is None and len(r["weathercock"]["rows"]) >= 20
    assert req(port, "POST", "/v1/aero/roll-wind", {"angle_deg": 50})[1]["code"] == "OUT_OF_RANGE"
    assert req(port, "GET", "/v1/aero/roll-wind")[0] == 405 and req(port, "GET", "/v1/structures/nothing")[0] == 404


def test_structures_state_inputs_solve_and_instant(srv):
    port, sc = srv
    st, s = req(port, "GET", "/v1/structures/state")
    assert st == 200 and s["has_design"] and s["has_motor"] and s["result"] is None and s["settings"]["gust_m_s"] == 5.0
    kinds = {o["kind"] for o in s["outline"]}
    assert {"body", "fin"} <= kinds and all(len(q) >= 3 for o in s["outline"] for q in o["polys"])
    assert max(x for o in s["outline"] if o["kind"] == "body" for q in o["polys"] for x, _ in q) == pytest.approx(1.47, abs=0.2)
    assert req(port, "POST", "/v1/structures/instant", {"t_s": 1.0})[1]["code"] == "STRUCTURES_NOT_SOLVED"
    st, j = req(port, "POST", "/v1/structures/solve", {})
    assert st == 200 and j["job_id"] and j["created"] == ["structures"]
    _solve(sc, "structures")
    st, s = req(port, "GET", "/v1/structures/state")
    assert s["status"] == "solved" and s["result"]["worst"]["max_moment_N_m"] > 0
    st, i = req(port, "POST", "/v1/structures/instant", {"t_s": s["result"]["worst"]["t_s"]})
    assert st == 200 and i["instant"]["max_moment_N_m"] == pytest.approx(s["result"]["worst"]["max_moment_N_m"]) and i["parts"] and i["joints"]
    st, w = req(port, "POST", "/v1/aero/roll-wind", {})
    assert w["weathercock"]["own"]["wind_m_s"] == pytest.approx(5.0) and w["has_motor"]
    r0 = _rev(port)
    st, s = req(port, "POST", "/v1/structures/inputs", {"inputs": {"gust_m_s": 8.0, "materials": {"Birch, bulk": {"tension_Pa": 5e7}}}})
    assert st == 200 and s["status"] == "stale" and s["settings"]["gust_m_s"] == 8.0 and s["materials_own"]["Birch, bulk"]["tension_Pa"] == 5e7
    assert _rev(port) == r0 + 1
    req(port, "POST", "/v1/project/undo", {})
    assert req(port, "GET", "/v1/structures/state")[1]["status"] == "solved"
    assert req(port, "POST", "/v1/structures/inputs", {"inputs": {"gust_m_s": -1}})[0] == 422
    assert req(port, "POST", "/v1/structures/inputs", {"inputs": {"flutter_warn": 0.1}})[1]["code"] == "BAD_RANGE"


def test_structures_without_a_rocket(tmp_path):
    httpd, _, _ = start(tmp_path)
    try:
        port = httpd.server_port
        req(port, "POST", "/v1/project/new", {"name": "empty"})
        st, s = req(port, "GET", "/v1/structures/state")
        assert st == 200 and s["has_design"] is False and s["fix"]
        assert req(port, "POST", "/v1/structures/solve", {})[1]["code"] == "NO_ROCKET"
    finally:
        stop(httpd)


def test_every_new_card_has_its_calculation():
    """HLP-02, UX-X7: each KPI id of the T22 pages has an entry in help/calc.py with references that exist."""
    import re
    from pathlib import Path

    from rocketstudio.help import calc as C
    from rocketstudio.help import content
    js = Path(__file__).resolve().parents[3] / "app" / "ui" / "shell" / "js" / "pages"
    text = (js / "structures_loads.js").read_text(encoding="utf-8") + (js / "aero_extensions.js").read_text(encoding="utf-8")
    ids = set(re.findall(r'"((?:st|aero)-kpi-[a-z-]+)"', text)) | {f"st-kpi-{n}" for n in re.findall(r'kid\("([a-z]+)"\)', text)}
    assert len(ids) >= 14
    bib = content.bibliography()
    for i in ids | {f"st-kpi-{n}-{k}" for n in ("flutter", "vf", "v") for k in range(1, C.FINS_MAX)}:
        r = C.calc(None, i, 1.5, "ratio", {"alpha_deg": 5.0, "t_s": 1.0, "mach": 0.4})
        assert r["formula"] and r["inputs"] and r["refs"] and all(k in bib for k in r["refs"]), i
        assert r["result"]["value"] == 1.5 and r["source"] == "the card", i


def test_the_validation_page_shows_the_t22_cases(tmp_path, monkeypatch):
    """Rows from results/T22/engine.json: judged against case.yaml's own tolerance, RASAero II's case reported without one."""
    from rocketstudio.help import validation as V
    eng = {"addons": {"rows": [{"kind": "bracket", "item": "plate", "c_w": 1.05, "reference": 1.0}, {"kind": "fairing", "item": "hood", "c_w": 1.2, "reference": 1.0}],
                      "q_rows": [{"item": "T", "delta_mm": 13.0, "q_ratio": 0.9, "reference": 0.9}]},
           "rasaero": {"cd": [{"mach": 0.6, "rasaero": 0.3, "ours": 0.4}], "cp": [], "tunnel": []},
           "heating": {"table": [{"prandtl": 0.7, "N": 7, "mach": m, "r": 0.88, "reference": 0.878} for m in (0, 3)]},
           "flutter_example": {"rows": [{"thickness_in": 0.125, "flutter_ft_s": 1425.9, "reference": 1425.0}]}}
    real = V._load
    monkeypatch.setattr(V, "_load", lambda rel: eng if rel == "results/T22/engine.json" else real(rel))
    by = {r["key"]: r for r in V.rows()}
    assert by["V-AERO-03|bracket|plate"]["status"] == "pass" and by["V-AERO-03|fairing|hood"]["status"] == "fail"
    assert by["V-AERO-03|q|T|13.0"]["status"] == "pass" and by["V-AERO-04|0.7|7"]["status"] == "pass"
    assert by["V-STR-01|0.125"]["status"] == "pass" and by["V-STR-01|0.125"]["error"] == pytest.approx(0.9 / 1425)
    assert by["V-AERO-02|cd|0.6"]["status"] == "reported"
