"""T28 over HTTP: Flowfield Studio's routes. The engine's own solver stands in for the graphics card: it works out the case the page would get, and hands the field back the same way."""

from __future__ import annotations

import http.client
import json
from pathlib import Path

import numpy as np
import pytest

from rocketstudio.cfd_host import post
from t6_helpers import TOKEN, req, start, stop
from t7_helpers import DownEngines, wait_job
from t28_helpers import C, cm

CARD = {"name": "Some card", "max_buffer_bytes": 1 << 30}


class Page:
    def __init__(self, httpd, sc):
        self.port, self.sc = httpd.server_port, sc

    def ok(self, method, path, body=None):
        st, out = req(self.port, method, path, body)
        assert st in (200, 202), (path, st, out)
        return out

    def bad(self, path, body, status, code):
        st, out = req(self.port, "POST", path, body)
        assert st == status and out["code"] == code and out["message"], (st, out)
        return out

    def raw(self, method, path, data=None, kind="application/octet-stream"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request(method, path, data, {"X-RS-Token": TOKEN, **({"Content-Type": kind} if data is not None else {})})
        r = c.getresponse()
        return r.status, r.read()

    def solve(self, module):
        return wait_job(self.port, self.ok("POST", "/v1/project/solve", {"module": module})["job_id"], timeout=120.0)

    def set(self, **changes):
        self.ok("POST", "/v1/project/inputs", {"module": "cfd", "set": changes})

    def case(self, adapter=CARD):
        st, b = self.raw("POST", "/v1/cfd/case", json.dumps({"adapter": adapter}).encode(), "application/json")
        return (st, C.unpack(b)[0]) if st == 200 else (st, json.loads(b))

    def finish(self, head, iterations=100, U=None, nu=True, **more):
        c = self.sc.cfd_state["cases"][head["id"]]["case"]
        d = cm.march(c, iterations, 4.0)
        st, b = self.raw("POST", "/v1/cfd/finish", C.pack({"id": head["id"], "adapter": CARD["name"], "seconds": 0.5, "ms_per_iteration": 3.0, "bytes": 1000, **more}, {"U": d["U"] if U is None else U, **({"nu": d["nu"]} if "nu" in d and nu else {}), "history": np.asarray(d["history"])}))
        return st, json.loads(b)


@pytest.fixture()
def page(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    monkeypatch.setenv("ROCKETSTUDIO_EXPORT_DIR", str(tmp_path / "out"))
    httpd, sc, _ = start(tmp_path, engines=DownEngines())
    p = Page(httpd, sc)
    p.ok("POST", "/v1/project/new", {"name": "t28"})
    yield p
    stop(httpd)


@pytest.fixture()
def ready(page):
    page.ok("POST", "/v1/project/inputs", {"module": "nozzle", "inputs": page.ok("GET", "/v1/nozzle/defaults")["standalone"]})
    assert page.solve("nozzle")["result"]["outcomes"][-1]["status"] == "solved"
    page.ok("POST", "/v1/cfd/create", {})
    page.set(mesh="custom", cells=2000, max_iterations=100)
    return page


def test_an_empty_project_gets_the_defaults_and_nothing_is_written_into_it(page):
    p = page.ok("GET", "/v1/cfd/page")
    assert p["status"] == "absent" and p["inputs"] is None and p["defaults"]["mesh"] == "medium" and p["nozzle"]["contour"] is None
    assert "cfd" not in json.loads(page.ok("GET", "/v1/project/document")["text"])["modules"]
    page.ok("POST", "/v1/cfd/create", {})
    page.bad("/v1/cfd/estimate", {}, 409, "NO_NOZZLE")
    assert page.case()[1]["code"] == "NOZZLE_NOT_SOLVED"
    assert req(page.port, "POST", "/v1/cfd/page", {})[0] == 405 and req(page.port, "GET", "/v1/cfd/estimate")[0] == 405


def test_a_run_from_the_case_to_the_picture(ready):
    st, head = ready.case()
    assert st == 200 and head["rules"]["cap"] == 100 and head["cells"] == pytest.approx(2000, rel=0.03)
    st, p = ready.finish(head, verdict="converged")
    v = p["results"]
    assert st == 200 and p["status"] == "solved" and v["convergence"]["verdict"] == "not_converged" and v["solver"]["adapter"] == "Some card" and "field" not in v
    st, b = ready.raw("GET", "/v1/cfd/field?name=pressure_Pa")
    h, a = C.unpack(b)
    assert st == 200 and h["unit"] == "Pa" and a["q"].size == h["rows"] * h["columns"]
    st, b = ready.raw("GET", "/v1/cfd/mesh")
    assert C.unpack(b)[1]["there"].sum() == v["mesh"]["cells"]
    x = v["mesh"]["exit_x_m"]
    q = ready.ok("POST", "/v1/cfd/probe", {"x_m": 0.5 * x, "r_m": 0.0})
    assert q["inside"] and set(q["values"]) == set(post.FIELDS)
    assert ready.ok("POST", "/v1/cfd/probe", {"x_m": -9.0, "r_m": 0.0})["inside"] is False
    assert len(ready.ok("POST", "/v1/cfd/line", {"from": [0, 0], "to": [x, 0], "points": 9})["fields"]["mach"]) == 9
    assert len(ready.ok("POST", "/v1/cfd/streamlines", {"count": 5})["lines"]) == 5
    out = [ready.ok("POST", "/v1/cfd/vtk", {})["path"], ready.ok("POST", "/v1/cfd/line", {"from": [0, 0], "to": [x, 0], "save": True})["path"], json.loads(ready.raw("POST", "/v1/cfd/picture?name=mach", b"\x89PNG\r\n\x1a\n0")[1])["path"]]
    assert [Path(f).suffix for f in out] == [".vtk", ".csv", ".png"] and all(Path(f).is_file() for f in out)
    assert head["id"] not in ready.sc.cfd_state["cases"]                        # a case is finished once


def test_bad_fields_are_refused_and_say_why(ready):
    st, head = ready.case()
    st, b = ready.finish(head, U=np.ones(8))
    assert (st, b["code"]) == (400, "BAD_FIELD") and b["fix"]
    st, b = ready.raw("POST", "/v1/cfd/finish", b"xx")
    assert st == 400 and json.loads(b)["code"] == "BAD_FIELD"
    U = np.full(4 * head["ni"] * head["nj"], np.nan)
    st, b = ready.finish(head, U=U)
    assert (st, b["code"]) == (409, "DIVERGED")
    st, b = ready.raw("POST", "/v1/cfd/finish", C.pack({"id": "case-9"}, {"U": np.ones(4), "history": np.ones(7)}))
    assert st == 409 and json.loads(b)["code"] == "UNKNOWN_CASE"
    assert ready.ok("GET", "/v1/cfd/page")["results"] is None


def test_a_turbulent_run_brings_its_turbulence_and_shows_it(ready):
    """T32a (CFD-02): more memory, one more quantity, and a field without its turbulence is refused."""
    plain = ready.ok("POST", "/v1/cfd/estimate", {"adapter": CARD})
    assert [f["id"] for f in ready.ok("GET", "/v1/cfd/page")["choices"]["fields"]] == list(post.FIELDS)
    ready.set(model="turbulent")
    more = ready.ok("POST", "/v1/cfd/estimate", {"adapter": CARD})
    assert more["memory"]["bytes"] > plain["memory"]["bytes"] and more["time"]["cpu_seconds"] > plain["time"]["cpu_seconds"]
    _, head = ready.case()
    assert head["turbulent"] is True and head["names"]["model"] == "Turbulent"
    st, b = ready.finish(head, nu=False)
    assert (st, b["code"]) == (400, "BAD_FIELD") and "turbulence" in b["message"]
    st, p = ready.finish(head)
    assert st == 200 and "eddy" not in p["results"] and [f["id"] for f in p["choices"]["fields"]] == list(post.EVERY)
    st, raw = ready.raw("GET", "/v1/cfd/field?name=eddy_viscosity_ratio")
    assert st == 200 and C.unpack(raw)[1]["q"].max() > 1
    assert ready.ok("POST", "/v1/cfd/vtk", {})["fields"] == 9
    ready.set(model="euler")
    ready.finish(ready.case()[1])
    assert ready.raw("GET", "/v1/cfd/field?name=eddy_viscosity_ratio")[0] == 400


def test_odd_words_about_the_run_do_not_lose_the_flow(ready):
    _, head = ready.case()
    st, b = ready.finish(head, seconds="soon", ms_per_iteration=None, bytes=[1])
    assert st == 200 and b["results"]["solver"]["seconds"] == 0 and b["results"]["solver"]["ms_per_iteration"] is None


def test_a_change_during_the_run_leaves_the_result_outdated(ready):
    _, head = ready.case()
    ready.set(max_iterations=120)
    st, p = ready.finish(head)
    assert st == 200 and p["status"] == "stale" and p["results"]["convergence"]["max_iterations"] == 100 and p["why"]


def test_another_project_opened_meanwhile_does_not_get_the_flow(ready):
    _, head = ready.case()
    got = ready.sc.cfd_state["cases"][head["id"]]
    ready.ok("POST", "/v1/project/new", {"name": "other", "discard": True})
    ready.sc.cfd_state["cases"][head["id"]] = got
    st, b = ready.finish(head)
    assert (st, b["code"]) == (409, "OTHER_PROJECT") and ready.ok("GET", "/v1/cfd/page")["status"] == "absent"


def test_the_memory_limit_is_kept(ready):
    e = ready.ok("POST", "/v1/cfd/estimate", {"adapter": CARD})
    small = {"name": "tiny", "max_buffer_bytes": e["memory"]["bytes"]}
    ready.set(mesh="fine")
    m = ready.ok("POST", "/v1/cfd/estimate", {"adapter": small})["memory"]
    st, b = ready.case(small)
    assert not m["fits"] and st == 409 and b["code"] == "NO_MEMORY" and f"{m['largest_cells']:,}" in b["fix"] and m["percent"] == 70


@pytest.mark.parametrize("body,field", [({"adapter": CARD, "cells": 10, "model": "euler", "ms_per_iteration": 0}, "ms_per_iteration"), ({"adapter": CARD, "cells": True, "model": "euler", "ms_per_iteration": 1.0}, "cells"),
                                        ({"adapter": {}, "cells": 10, "model": "euler", "ms_per_iteration": 1.0}, "model")])
def test_a_speed_that_cannot_be_is_refused(page, body, field):
    assert page.bad("/v1/cfd/rate", body, 400, "BAD_VALUE")["field"] == field


def test_the_speed_of_a_card_is_kept_between_starts(ready, tmp_path):
    ready.ok("POST", "/v1/cfd/rate", {"adapter": CARD, "cells": 2000, "model": "euler", "plume": True, "ms_per_iteration": 4.0})
    del ready.sc.cfd_state["rates"]
    t = ready.ok("POST", "/v1/cfd/estimate", {"adapter": CARD})["time"]
    assert t["ms_per_iteration"] == pytest.approx(4.0, rel=0.03) and t["low_s"] < t["seconds"] < t["high_s"]
    assert t["measured_near"] is True
    assert ready.ok("POST", "/v1/cfd/estimate", {"adapter": {"name": "another"}})["time"]["seconds"] is None
    ready.set(domain="nozzle")
    t = ready.ok("POST", "/v1/cfd/estimate", {"adapter": CARD})["time"]
    assert t["seconds"] and t["measured_near"] is False            # a first guess; the page measures this kind of flow now


def test_wrong_inputs_name_their_field(ready):
    d = ready.ok("GET", "/v1/cfd/page")["inputs"]
    out = ready.bad("/v1/cfd/estimate", {"inputs": {**d, "ambient": "altitude"}}, 400, "BAD_INPUTS")
    assert out["field"] == "altitude_m" and "altitude" in out["message"]
    ready.bad("/v1/cfd/probe", {"x_m": "1"}, 400, "BAD_VALUE")
    ready.bad("/v1/cfd/probe", {"x_m": 0.0, "r_m": 0.0}, 409, "NO_RESULT")


def test_the_engines_own_solver_and_a_report_of_its_result(ready):
    ready.set(domain="nozzle")
    assert ready.solve("cfd")["result"]["outcomes"][-1]["status"] == "solved"
    p = ready.ok("GET", "/v1/cfd/page")
    assert p["results"]["solver"]["id"] == "numpy" and p["results"]["convergence"]["iterations"] == 100
    from rocketstudio.reports import full
    from rocketstudio.reports.doc import Document, Formatter
    from rocketstudio.reports.kinds import Ctx
    fmt = Formatter(ready.sc.prefs.get())
    ctx = Ctx(ready.sc, fmt)
    doc = Document(kind="full", title="", subtitle="", fmt=ctx.fmt, status={})
    sec = full.topic(ctx, doc, "cfd")
    text = json.dumps([str(b.data) for b in sec.blocks])
    assert sec.title == "Flow field" and "not converged" in text and "Separation screening" in text and "no section" not in text


@pytest.mark.parametrize("quantity", ["ratio"])
def test_a_plain_number_in_a_field_without_a_unit_is_taken(quantity):
    """Typing 1.25 for gamma on the Nozzle page was refused: the page sends "1", the table's name for "no unit"."""
    from rocketstudio.units.parse import UnitError, parse
    assert parse("1.25", quantity, "1") == 1.25 and parse("1.25", quantity) == 1.25
    assert parse("2", "length", "mm") == pytest.approx(2e-3)
    with pytest.raises(UnitError):
        parse("2 mm", quantity, "1")
