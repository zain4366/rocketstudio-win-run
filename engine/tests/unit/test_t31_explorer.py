"""T31 over HTTP: the Explorer's routes: the runs table, one run, the correlogram's numbers, tags, deleting, restore, CSV and runs again (UX-EX1, UX-EX2, EXP-01 to EXP-03)."""

from __future__ import annotations

import csv
import io

import pytest

from t17_helpers import Box
from t31_helpers import FAST, KNSB, L1, ModuleData, RunStore, example, fins, json, pipeline, project_file, solve, text


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    b = Box(tmp_path_factory.mktemp("t31"))
    assert b.req("GET", "/v1/explorer/runs")[1]["count"] == 0
    with RunStore(b.sc.user_dir / "runs.sqlite") as s:
        p = example(L1)
        solve(p, s, *FAST)
        for span in (0.05, 0.06, 0.07):
            fins(p, span)
            solve(p, s, "design", "aero")
        solve(p, s, "recovery", "flight")
        q = example(KNSB)
        solve(q, s, "solid")
    yield b
    b.stop()


def ok(b, method, path, body=None):
    st, v = b.req(method, path, body)
    assert st in (200, 202), (path, st, v)
    return v


def refused(b, method, path, body=None):
    st, v = b.req(method, path, body)
    assert 400 <= st < 500, (st, v)
    return v["error"] if "error" in v else v


def rows(b, query=""):
    return ok(b, "GET", "/v1/explorer/runs" + query)


def test_the_table_lists_filters_searches_and_sorts(box):
    t = rows(box)
    assert t["total"] == t["count"] == 13 and t["unread"] == 0 and [r["id"] for r in t["rows"]] == sorted((r["id"] for r in t["rows"]), reverse=True)
    assert {m["id"] for m in t["modules"]} == {*FAST, "recovery", "flight", "solid"} and len(t["projects"]) == 2
    flight = rows(box, "?module=flight")["rows"][0]
    assert [i["label"] for i in flight["inputs"]] == ["Motor", "Engine", "Rail angle", "Wind at the ground"] and flight["inputs"][1]["value"] == "6-DOF"
    assert [r["label"] for r in flight["results"]] == ["Apogee", "Max speed", "Max Mach"] and {"app", "rocketpy", "python"} <= set(flight["versions"]) and "rocketstudio" not in flight["versions"] and flight["whole"]
    assert rows(box, "?q=knsb")["total"] == 1 and rows(box, "?q=aerodynamics")["total"] == 4 and rows(box, "?q=aerodynamics%20nothing")["total"] == 0 and rows(box, f"?q=%23{flight['id']}")["rows"][0]["id"] == flight["id"]
    a = [r["results"] for r in rows(box, "?module=aero&sort=aero.margin_cal.launch_alpha0&down=0")["rows"]]
    margin = [next(x["value"] for x in r if x["column"] == "aero.cp_x_alpha0_m") for r in a]
    assert len(margin) == 4 and margin == sorted(margin)
    p = rows(box, "?limit=5&offset=10")
    assert len(p["rows"]) == 3 and p["total"] == 13
    assert refused(box, "GET", "/v1/explorer/runs?sort=x;drop")["code"] == "BAD_SORT" and refused(box, "GET", "/v1/explorer/runs?status=x")["code"] == "BAD_FILTER" and refused(box, "GET", "/v1/explorer/runs?limit=x")["code"] == "BAD_VALUE"


def test_a_percent_sign_is_a_letter_of_the_search(box):
    assert rows(box, "?q=%25")["total"] == 0 and rows(box, "?q=_")["total"] == sum(m["runs"] for m in rows(box)["modules"] if "_" in m["id"])


def test_one_run_in_detail_and_how_it_differs(box):
    ok(box, "POST", "/v1/project/open", {"path": str(__import__("t31_helpers").EXAMPLES / f"{L1}.rocketstudio")})
    i = rows(box, "?module=flight")["rows"][0]["id"]
    d = ok(box, "GET", f"/v1/explorer/run?id={i}")
    assert d["same_project"] and not d["same_design"] and [x["label"] for x in d["differences"]] == ["Rocket › Fins › span"] and d["differences"][0]["value"] == 0.07 and d["differences"][0]["now"] != 0.07
    assert {"flight.summary.apogee_agl_m", "aero.margin_cal.launch_alpha0", "design.launch.mass_kg"} <= {x["column"] for x in d["results"]} and d["rerun"] == {"how": "here"}
    assert refused(box, "GET", "/v1/explorer/run?id=99999")["code"] == "NO_RUN"
    # two examples carry the same time of creation: they are two projects all the same
    ok(box, "POST", "/v1/project/open", {"path": str(__import__("t31_helpers").EXAMPLES / "knsb-dual-deploy.rocketstudio")})
    assert ok(box, "GET", f"/v1/explorer/run?id={i}")["same_project"] is False


def test_the_correlogram_has_the_stored_numbers(box):
    a = ok(box, "GET", "/v1/explorer/axes?module=aero")
    by = {c["column"]: c for c in a["columns"]}
    assert by["design.Fins.span_m"]["differs"] and by["design.Fins.span_m"]["group"] == "Input" and not by["design.length_m"]["differs"] and a["runs"] == 4
    assert "design.Fins.span_m" in a["suggested"] and any(c.startswith("aero.") for c in a["suggested"])
    m = ok(box, "POST", "/v1/explorer/matrix", {"filter": {"module": "aero"}, "columns": ["design.Fins.span_m", "aero.margin_cal.launch_alpha0"]})
    with RunStore(box.sc.user_dir / "runs.sqlite") as s:
        for k, i in enumerate(m["runs"]):
            assert m["columns"][1]["values"][k] == s.get(i)["result"]["margin_cal"]["launch_alpha0"]
    assert sorted(m["columns"][0]["values"])[:3] == [0.05, 0.06, 0.07] or 0.05 in m["columns"][0]["values"]
    assert refused(box, "POST", "/v1/explorer/matrix", {"columns": ["nothing.at_all"]})["code"] == "UNKNOWN_COLUMN"
    assert refused(box, "POST", "/v1/explorer/matrix", {"columns": [f"a{i}" for i in range(7)]})["code"] == "TOO_MANY_COLUMNS" and refused(box, "POST", "/v1/explorer/matrix", {"columns": []})["code"] == "NO_COLUMNS"


def test_tags(box):
    i = rows(box)["rows"][0]["id"]
    assert ok(box, "POST", "/v1/explorer/tags", {"runs": [i], "add": ["  good   one "]})["tags"] == {str(i): ["good one"]}
    t = rows(box, "?tag=good%20one")
    assert t["total"] == 1 and t["tags"] == [{"tag": "good one", "runs": 1}] and rows(box, "?q=GOOD")["total"] == 1
    assert refused(box, "POST", "/v1/explorer/tags", {"runs": [i], "add": ["a,b"]})["code"] == "BAD_TAG" and refused(box, "POST", "/v1/explorer/tags", {"runs": [i], "add": ["x" * 41]})["code"] == "BAD_TAG"
    assert refused(box, "POST", "/v1/explorer/tags", {"runs": [10**6], "add": ["a"]})["code"] == "NO_RUN" and refused(box, "POST", "/v1/explorer/tags", {"runs": [], "add": ["a"]})["code"] == "BAD_RUNS"
    ok(box, "POST", "/v1/explorer/tags", {"runs": [i], "remove": ["good one"]})
    assert rows(box)["tags"] == []


def test_csv_names_units_and_only_what_differs(box):
    c = ok(box, "POST", "/v1/explorer/csv", {"filter": {"module": "aero"}})
    t = list(csv.reader(io.StringIO(c["text"])))
    assert len(t) == 5 and "design.Fins.span_m [m]" in t[0] and "aero.margin_cal.launch_alpha0 [cal]" not in t[0] and not any(h.startswith("environment.rail") for h in t[0])
    assert {float(r[t[0].index("design.Fins.span_m [m]")]) for r in t[1:]} >= {0.05, 0.06, 0.07}


def test_restore_and_undo_over_http(box):
    ok(box, "POST", "/v1/project/open", {"path": str(__import__("t31_helpers").EXAMPLES / f"{L1}.rocketstudio")})
    before = ok(box, "GET", "/v1/project/document")["text"]
    i = rows(box, "?module=flight")["rows"][0]["id"]
    out = ok(box, "POST", "/v1/explorer/restore", {"run": i})
    assert out["changed"] and out["same_project"] and "flight" in out["brought_back"]
    with RunStore(box.sc.user_dir / "runs.sqlite") as s:
        assert text(box.sc.session.document_copy()) == __import__("t31_helpers").snapshot.text(s.design(s.design_of(i)[0]))
    ok(box, "POST", "/v1/project/undo", {})
    assert ok(box, "GET", "/v1/project/document")["text"] == before
    assert refused(box, "POST", "/v1/explorer/restore", {"run": 99999})["code"] == "NO_RUN" and refused(box, "POST", "/v1/explorer/restore", {"run": i, "into": "elsewhere"})
    other = rows(box, "?module=solid")["rows"][0]["id"]
    assert ok(box, "POST", "/v1/explorer/restore", {"run": other, "into": "new"})["into"] == "new"
    assert box.sc.session.document_copy().project.name == example(KNSB).project.name


def test_run_again_over_http(box):
    n = rows(box)["count"]
    i = rows(box, "?module=solid")["rows"][0]["id"]
    j = box.job("/v1/explorer/rerun", {"run": i})
    assert j["state"] == "done" and j["result"]["identical"] is True and j["result"]["of"] == i and rows(box)["count"] == n + 1
    assert rows(box, "?module=solid")["rows"][0]["kind"] == "rerun"
    assert refused(box, "POST", "/v1/explorer/rerun", {"run": 99999})["code"] == "NO_RUN"


def test_a_monte_carlo_is_recorded_and_repeats(box):
    p = example(L1)
    p.modules["mc"] = ModuleData(inputs={"runs": 10, "workers": 1})
    with RunStore(box.sc.user_dir / "runs.sqlite") as s:
        pipeline.bring_back(p, s)
        pipeline.solve(p, "flight", store=s)
    box.sc.session.open_text(project_file.dumps(p))
    j = box.job("/v1/mc/run", {})
    assert j["state"] == "done", j
    r = rows(box, "?module=mc")["rows"][0]
    assert r["whole"] and r["results"][0]["label"] == "Apogee, mean" and [i["label"] for i in r["inputs"]] == ["Motor", "Flights", "Seed"]
    j = box.job("/v1/explorer/rerun", {"run": r["id"]})
    assert j["state"] == "done" and j["result"]["identical"] is True, j


def test_flow_fields_and_studies_are_started_on_their_pages(box):
    with RunStore(box.sc.user_dir / "runs.sqlite") as s:
        for module in ("cfd", "opt"):
            s.record(module=module, kind="solve", status="solved", cache_key="k", input_hash="i", own_input_hash="o", inputs={"inputs": {}, "upstream": {}}, versions={}, settings={}, values={})
            i = s.list(limit=1)[0]["id"]
            assert refused(box, "POST", "/v1/explorer/rerun", {"run": i})["code"] == "ON_ITS_PAGE" and ok(box, "GET", f"/v1/explorer/run?id={i}")["rerun"]["how"] == "page"
            ok(box, "POST", "/v1/explorer/delete", {"runs": [i]})


def test_deleting(box):
    n = rows(box)["count"]
    i = rows(box, "?module=environment")["rows"][0]["id"]
    assert ok(box, "POST", "/v1/explorer/delete", {"runs": [i]}) == {"deleted": 1, "count": n - 1, "frames_deleted": 0}
    assert refused(box, "POST", "/v1/explorer/delete", {"runs": [i]})["code"] == "NO_RUN" and rows(box)["count"] == n - 1


def test_methods_and_unknown_routes(box):
    assert box.req("POST", "/v1/explorer/runs", {})[0] == 405 and box.req("GET", "/v1/explorer/nothing")[0] == 404 and json
