"""T29 over HTTP: Flowfield Studio's port and body cases, the sweep point by point, the drag table and what it does in Aerodynamics. The engine's own solver stands in for the graphics card."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from t6_helpers import start, stop
from t7_helpers import DownEngines
from t28_helpers import C, cm
from test_t28_api import CARD, Page
from t29_helpers import EXAMPLES, KNSB


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """One project for the whole file: its motor and its rocket are solved once. Every test sets its own case."""
    tmp = tmp_path_factory.mktemp("t29")
    mp = pytest.MonkeyPatch()
    mp.setenv("ROCKETSTUDIO_USER_DATA", str(tmp / "user"))
    mp.setenv("ROCKETSTUDIO_EXPORT_DIR", str(tmp / "out"))
    httpd, sc, _ = start(tmp, engines=DownEngines())
    p = Page(httpd, sc)
    shutil.copy(EXAMPLES / f"{KNSB}.rocketstudio", tmp / "p.rocketstudio")
    p.ok("POST", "/v1/project/open", {"path": str(tmp / "p.rocketstudio")})
    before = p.ok("GET", "/v1/cfd/page")
    p.unsolved = before
    for m in ("solid", "design"):
        assert p.solve(m)["result"]["outcomes"][-1]["status"] == "solved"
    p.ok("POST", "/v1/cfd/create", {})
    yield p
    stop(httpd)
    mp.undo()


def port(page, **changes):
    page.set(geometry_source="solid", mesh="custom", cells=2000, max_iterations=100, instant="peak", t_burn_s=None, segment_gap_m=None, machs=None, **changes)


def body(page, machs, **changes):
    page.set(geometry_source="design", mesh="custom", cells=2000, max_iterations=100, machs=machs, **changes)


def march(page, head, iterations=100):
    c = page.sc.cfd_state["cases"][head["id"]]["case"]
    d = cm.march(c, iterations, 4.0)
    return C.pack({"id": head["id"], "adapter": CARD["name"], "seconds": 0.5, "ms_per_iteration": 3.0, "bytes": 1000}, {"U": d["U"], "history": np.asarray(d["history"])})


def sweep(page, iterations=100):
    """Every point of a sweep, as the page runs it."""
    st, head = page.case()
    assert st == 200, head
    seen = [head["mach"]]
    for _ in head["machs"][1:]:
        st, b = page.raw("POST", "/v1/cfd/next", march(page, head, iterations))
        assert st == 200, b[:300]
        h, a = C.unpack(b)
        assert a["U"].size == 4 * head["ni"] * head["nj"] and h["id"] == head["id"]
        seen.append(h["mach"])
    st, b = page.raw("POST", "/v1/cfd/finish", march(page, head, iterations))
    assert st == 200, b[:300]
    return seen, json.loads(b)


def test_the_page_offers_three_cases_and_says_what_is_missing(page):
    u, p = page.unsolved, page.ok("GET", "/v1/cfd/page")
    assert {s["id"] for s in p["choices"]["sources"]} == {"nozzle", "solid", "design"}
    assert u["solid"]["status"] != "solved" and u["solid"].get("instants") is None
    assert p["solid"]["status"] == "solved" and p["solid"]["segments"] == 4 and p["solid"]["instants"]["start"] < p["solid"]["instants"]["end"]
    assert p["design"]["status"] == "solved" and p["design"]["length_m"] > 1 and p["design"]["left_out"]


def test_the_estimate_of_a_port_says_the_instant_it_belongs_to(page):
    port(page)
    e = page.ok("POST", "/v1/cfd/estimate", {"adapter": CARD})
    assert e["cells"] == pytest.approx(2000, rel=0.1) and e["port"]["t_s"] == pytest.approx(page.ok("GET", "/v1/cfd/page")["solid"]["instants"]["peak"]) and e["port"]["estimate"] is False
    page.set(instant="custom", t_burn_s=99.0)
    assert page.bad("/v1/cfd/estimate", {"adapter": CARD}, 409, "TIME_OUTSIDE_BURN")["fix"]


def test_a_port_from_the_case_to_the_picture(page):
    port(page)
    st, head = page.case()
    assert st == 200 and head["watch"] == "port" and [o["kind"] for o in head["outline"]].count("grain") == 4 and head["level"]["every"] >= 500
    st, p = page.finish(head)
    v = p["results"]
    assert st == 200 and p["status"] == "solved" and v["case"]["source"] == "solid" and len(v["port"]["core"]) == 4 and p["drag_table"] is None
    assert C.unpack(page.raw("GET", "/v1/cfd/mesh")[1])[0]["outline"][0]["kind"] == "wall"
    assert page.bad("/v1/cfd/send", {}, 409, "NO_TABLE")["fix"] and page.bad("/v1/cfd/table", {}, 409, "NO_TABLE")
    c = page.ok("POST", "/v1/help/calc", {"id": "cfd-kpi-head", "value": v["port"]["head_pressure_Pa"], "kind": "pressure"})
    assert c["inputs"] and c["references"]


def test_a_sweep_goes_point_by_point_and_an_unsettled_one_is_not_sent(page):
    body(page, [0.8, 1.5])
    seen, p = sweep(page)
    v = p["results"]
    assert seen == [0.8, 1.5] and [r["mach"] for r in v["sweep"]] == [0.8, 1.5] and len(v["histories"]) == 2
    assert not any(r["converged"] for r in v["sweep"]) and p["drag_table"]["can"] is False
    assert page.bad("/v1/cfd/send", {}, 409, "TOO_FEW_POINTS")["why"]
    f = Path(page.ok("POST", "/v1/cfd/table", {})["path"])
    rows = list(csv.reader(f.read_text(encoding="utf-8-sig").splitlines()))
    assert [float(r[0]) for r in rows[1:]] == [0.8, 1.5] and float(rows[2][1]) == pytest.approx(v["sweep"][1]["cd"], rel=1e-6)


def test_there_is_no_point_after_the_last(page):
    body(page, [2.0])
    _, head = page.case()
    st, b = page.raw("POST", "/v1/cfd/next", march(page, head))
    assert st == 409 and json.loads(b)["code"] == "NO_NEXT_POINT"
    port(page)
    _, head = page.case()
    assert page.raw("POST", "/v1/cfd/next", march(page, head))[0] == 409


def test_wrong_inputs_say_what_is_right(page):
    body(page, [0.01, 1.5])
    out = page.bad("/v1/cfd/estimate", {"adapter": CARD}, 400, "BAD_INPUTS")
    assert out["field"] == "machs" and "0.1 to 5" in out["message"]


@pytest.fixture()
def settled(page, monkeypatch):
    """A sweep whose points count as settled: the march of a hundred iterations is too short for it, and what follows does not depend on how far it went."""
    from rocketstudio.cfd_host import module, sweep as W
    real, judge = module._convergence, W.verdict
    monkeypatch.setattr(module, "_convergence", lambda *a, **k: {**real(*a, **k), "verdict": "converged", "words": "converged", "converged": True})
    monkeypatch.setattr(W, "verdict", lambda *a, **k: {**judge(*a, **k), "converged": True})
    body(page, [0.8, 1.5, 2.0])
    return sweep(page)[1]


def test_a_table_sent_is_offered_and_not_used_until_it_is_chosen(page, settled):
    cd = [r["total"] for r in settled["results"]["sweep"]]
    got = page.ok("POST", "/v1/cfd/send", {})
    assert got["sent"]["machs"] == [0.8, 1.5, 2.0] and got["used_by_the_flight"] is False
    assert page.ok("GET", "/v1/cfd/page")["drag_table"] | {"machs": 0, "why": 0} == {"can": True, "why": 0, "sent": True, "used": False, "machs": 0}
    st = page.ok("GET", "/v1/aero/state")
    src = {s["id"]: s for s in st["sources"]}["cfd"]
    assert src["available"] and src["curves"] == {"cd": True, "cna": False} and src["why"]["cna"] and st["cfd"]["other_shape"] is False
    page.bad("/v1/aero/source", {"cd": "cfd", "cna": "cfd"}, 422, "SOURCE_UNAVAILABLE")
    page.ok("POST", "/v1/aero/source", {"cd": "cfd", "cna": "builtin"})
    assert page.ok("GET", "/v1/cfd/page")["drag_table"]["used"] is True
    r = page.ok("POST", "/v1/aero/sweep", {"variable": "mach", "start": 0.8, "stop": 2.0, "points": 13})
    over = next(o for o in r["overlays"] if o["id"] == "cfd")
    assert over["cd"][0] == pytest.approx(cd[0], rel=1e-6) and over["cd"][-1] == pytest.approx(cd[-1], rel=1e-6) and "cna" not in over
    page.ok("POST", "/v1/project/undo", {})
    page.ok("POST", "/v1/project/undo", {})
    assert page.ok("GET", "/v1/aero/state")["cfd"] is None                       # two steps back: the choice, then the table


def section(page) -> str:
    from rocketstudio.reports import full
    from rocketstudio.reports.doc import Document, Formatter
    from rocketstudio.reports.kinds import Ctx
    ctx = Ctx(page.sc, Formatter(page.sc.prefs.get()))
    doc = Document(kind="full", title="", subtitle="", fmt=ctx.fmt, status={})
    return json.dumps([str(b.data) for b in full.topic(ctx, doc, "cfd").blocks])


def test_the_report_and_the_calculations_of_a_sweep(page, settled):
    for k in ("at", "cd", "points"):
        c = page.ok("POST", "/v1/help/calc", {"id": f"cfd-kpi-{k}", "value": 1.0, "kind": "ratio"})
        assert c["inputs"] and c["references"]
    text = section(page)
    assert "Whole rocket" in text and "Not in this flow" in text and "Drag coefficient of the rocket against Mach number" in text and "Separation screening" not in text


def test_the_report_of_a_port(page):
    port(page)
    _, head = page.case()
    assert page.finish(head)[0] == 200
    text = section(page)
    assert "Pressure at the head end" in text and "One-dimensional" in text and "Pressure along the port" in text and "Thrust" not in text
