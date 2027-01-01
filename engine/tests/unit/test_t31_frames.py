"""T31 (CFD-09, UX-CF5): the pictures of a sudden start in time: kept while the run goes on, named by the result, read back, gone with their run."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from rocketstudio.cfd_host import flow as F
from rocketstudio.cfd_host import frames as FR
from rocketstudio.cfd_host import post
from t28_helpers import C, cm
from test_t28_api import page, ready  # noqa: F401  (fixtures)

HALF = 1.1e-3                                    # rounding to 11 binary digits, twice in a quotient


@pytest.fixture()
def sudden(ready):  # noqa: F811
    ready.set(start="sudden", t_end_s=8.0e-5, max_iterations=100000)
    return ready


def fly(p, head, *, frames=True, stop_after=None):
    """What the page's graphics card does: every wanted picture to the engine, then the finished field."""
    c = p.sc.cfd_state["cases"][head["id"]]["case"]
    s, rows, kept, k = F.Solver(c), [], {}, 0
    while not s.done:
        r = s.step()
        rows.append([s.iterations, *cm.sample(s, r), s.time])
        if frames and not s.done and k < len(head["frames"]) and s.time >= head["frames"][k]:
            while k < len(head["frames"]) and s.time >= head["frames"][k]:
                k += 1
            st, b = p.raw("POST", f"/v1/cfd/frames/keep?id={head['id']}&time={s.time!r}&iteration={s.iterations}", np.asarray(s.U, "<f4").tobytes())
            assert st == 200, b
            kept[s.iterations] = np.array(s.U)
        if stop_after and s.iterations >= stop_after:
            break
    st, b = p.raw("POST", "/v1/cfd/finish", C.pack({"id": head["id"], "adapter": "Some card", "seconds": 0.5, "ms_per_iteration": 3.0, "bytes": 1000, "stopped": bool(stop_after)}, {"U": s.U, "history": np.array(rows)}))
    assert st == 200, b
    return json.loads(b)["results"], kept, c


def sets(p):
    return sorted(x.name for x in (Path(p.sc.user_dir) / FR.FOLDER).glob("*"))


def test_a_start_on_the_card_keeps_its_pictures_and_reads_them_back(sudden):
    st, head = sudden.case()
    assert st == 200 and len(head["frames"]) == FR.count_for(head["cells"]) - 2
    v, kept, c = fly(sudden, head)
    a, unit = v["frames"], c.meta["scale"]["time_s"]
    assert a["count"] == len(kept) + 2 >= 24 and a["times_s"][0] == 0.0 and all(y > x for x, y in zip(a["times_s"], a["times_s"][1:])) and a["times_s"][-1] == v["convergence"]["time_reached_s"]
    assert a["iterations"][1:-1] == list(kept) and sets(sudden) == [a["id"] + ".zip"]
    # evenly spaced: no picture is later than the wanted time by more than one step of the solver
    want = np.array(head["frames"]) * unit
    assert all(abs(t - want[np.argmin(np.abs(want - t))]) <= 1.01 * max(np.diff([0, *a["times_s"]])) for t in a["times_s"][1:-1])
    about = sudden.ok("GET", "/v1/cfd/frames")
    assert about["here"] and about["bytes"] > 0 and about["count"] == a["count"]
    gas = ~c.mesh.blank
    for name in ("mach", "pressure_Pa", "temperature_K", "density_gradient"):
        got, first = [], 0
        while first < a["count"]:
            st, b = sudden.raw("GET", f"/v1/cfd/frames/field?id={a['id']}&name={name}&first={first}&count={a['count'] - first}")
            h, x = C.unpack(b)
            assert st == 200 and h["first"] == first and len(h["ranges"]) == h["count"]
            got += list(x["q"].reshape(h["count"], h["rows"], h["columns"]))
            first += h["count"]
        full = C.unpack(sudden.raw("GET", f"/v1/cfd/field?name={name}")[1])[1]["q"].reshape(got[0].shape)
        assert np.abs(got[-1] - full)[gas].max() <= HALF * np.abs(full[gas]).max() * (30 if name == "density_gradient" else 1)         # a difference of neighbours loses digits
        k = len(kept) // 2
        U = list(kept.values())[k]
        W = F.primitive(U, c.gamma)
        if name == "pressure_Pa":
            assert (np.abs(got[k + 1][gas] / (W[gas][:, 3] * c.meta["scale"]["pressure_Pa"]) - 1) <= HALF).all()
        if name == "temperature_K":
            assert (np.abs(got[k + 1][gas] / (W[gas][:, 3] / W[gas][:, 0] * c.meta["scale"]["temperature_K"]) - 1) <= HALF).all()
    assert (C.unpack(sudden.raw("GET", f"/v1/cfd/frames/field?id={a['id']}&name=mach")[1])[1]["q"] == 0).all()                       # at rest before the start


def test_points_lines_and_files_of_one_picture(sudden):
    v, _, _ = fly(sudden, sudden.case()[1])
    x, n = v["mesh"]["exit_x_m"], v["frames"]["count"]
    at = lambda k: sudden.ok("POST", "/v1/cfd/probe", {"x_m": 0.3 * x, "r_m": 0.0, "frame": k})["values"]["pressure_Pa"]  # noqa: E731
    assert at(0) == pytest.approx(v["case"]["ambient_p_Pa"], rel=HALF) and at(n - 1) == sudden.ok("POST", "/v1/cfd/probe", {"x_m": 0.3 * x, "r_m": 0.0})["values"]["pressure_Pa"] and at(n // 2) != at(n - 1)
    q = sudden.ok("POST", "/v1/cfd/line", {"from": [0, 0], "to": [x, 0], "points": 5, "frame": 0})["fields"]["mach"]
    assert q == [0.0] * 5
    f = Path(sudden.ok("POST", "/v1/cfd/vtk", {"frame": 3})["path"]).read_bytes()
    assert b"ms after the start" in f[:300]
    for bad in (n, -1, True, 1.5):
        sudden.bad("/v1/cfd/probe", {"x_m": 0.0, "r_m": 0.0, "frame": bad}, 400, "BAD_FRAME")


def test_what_cannot_be_kept_is_refused_and_the_run_goes_on(sudden):
    st, head = sudden.case()
    c = sudden.sc.cfd_state["cases"][head["id"]]["case"]
    U = np.asarray(c.U0, "<f4")
    at = lambda t, it, data=U.tobytes(), key=head["id"]: (lambda r: (r[0], json.loads(r[1]).get("code")))(sudden.raw("POST", f"/v1/cfd/frames/keep?id={key}&time={t}&iteration={it}", data))  # noqa: E731
    assert at(0.1, 5) == (200, None)
    assert at(0.1, 6) == (400, "BAD_FRAME") and at(0.2, 5) == (400, "BAD_FRAME") and at(2 * c.t_end, 9) == (400, "BAD_FRAME") and at("nan", 9) == (400, "BAD_VALUE") and at("x", 9) == (400, "BAD_VALUE")
    assert at(0.2, 7, b"\0" * 16) == (400, "BAD_FRAME") and at(0.2, 7, key="case-99") == (409, "UNKNOWN_CASE")
    U2 = U.copy()
    U2.flat[4 * int(np.flatnonzero(~c.mesh.blank)[0]) + 3] = np.nan
    assert at(0.2, 7, U2.tobytes()) == (400, "BAD_FRAME")
    assert sudden.ok("POST", "/v1/cfd/frames/drop", {"id": head["id"]}) == {"dropped": True} and sets(sudden) == []
    assert at(0.3, 8) == (409, "CLOSED")
    v, _, _ = fly(sudden, head, frames=False)
    assert "frames" not in v and sudden.ok("GET", "/v1/cfd/frames")["here"] is False                        # dropped pictures, but the field is there


def test_a_stopped_start_keeps_what_there_is(sudden):
    v, kept, _ = fly(sudden, sudden.case()[1], stop_after=60)
    a = v["frames"]
    assert v["convergence"]["verdict"] == "not_ended" and a["times_s"][-1] == v["convergence"]["time_reached_s"] and a["count"] in (len(kept) + 1, len(kept) + 2)


def test_the_pictures_of_another_result_are_refused(sudden):
    v, _, _ = fly(sudden, sudden.case()[1])
    old = v["frames"]["id"]
    sudden.set(t_end_s=6.0e-5)
    w, _, _ = fly(sudden, sudden.case()[1])
    assert w["frames"]["id"] != old and len(sets(sudden)) == 2
    st, b = sudden.raw("GET", f"/v1/cfd/frames/field?id={old}&name=mach")
    assert st == 409 and json.loads(b)["code"] == "OTHER_FRAMES"
    now = w["frames"]["id"]
    for q, code in ((f"id={now}&name=mach&first=9999", "BAD_FRAME"), (f"id={now}&name=mach&first=x", "BAD_FRAME"), (f"id={now}&name=nothing", "UNKNOWN_FIELD")):
        st, b = sudden.raw("GET", f"/v1/cfd/frames/field?{q}")
        assert st == 400 and json.loads(b)["code"] == code


def test_the_pictures_go_with_their_run_and_nothing_else_does(sudden):
    a = fly(sudden, sudden.case()[1])[0]["frames"]["id"]
    sudden.set(t_end_s=6.0e-5)
    b = fly(sudden, sudden.case()[1])[0]["frames"]["id"]
    runs = {json.loads(r[1])["frames"]["id"]: r[0] for r in sqlite3.connect(Path(sudden.sc.user_dir) / "runs.sqlite").execute("SELECT id, result_json FROM runs WHERE module = 'cfd'")}
    assert set(runs) == {a, b}
    assert sudden.ok("POST", "/v1/explorer/delete", {"runs": [runs[b]]})["frames_deleted"] == 1
    assert sets(sudden) == [a + ".zip"]
    page_ = sudden.ok("GET", "/v1/cfd/frames")                                                              # the project still holds the finished field
    assert page_["here"] is False and "Explorer" in page_["why"] and page_["count"] > 0
    st, raw = sudden.raw("GET", f"/v1/cfd/frames/field?id={b}&name=mach")
    assert st == 404 and json.loads(raw)["code"] == "NO_FRAMES" and sudden.raw("GET", "/v1/cfd/field?name=mach")[0] == 200


def test_the_engines_own_solver_keeps_pictures_too_and_the_flow_stays_the_same(sudden):
    st, head = sudden.case()
    k = sudden.sc.cfd_state["cases"][head["id"]]
    plain = cm.march(k["case"], 100000, 4.0)

    class Ctx:
        frames_folder = Path(sudden.sc.user_dir) / "elsewhere"
    with_ = cm.march(k["case"], 100000, 4.0, Ctx())
    assert (plain["U"] == with_["U"]).all() and plain["history"] == with_["history"] and plain["frames"] is None
    out = cm.finish(k["inputs"], sudden.sc.session.peek("nozzle", lambda v, *a: v), k["case"], k["conditions"], with_).values
    assert out["frames"]["count"] >= 24
    with FR.Frames(Ctx.frames_folder, out["frames"]["id"]) as s:
        gas = ~k["case"].mesh.blank
        last = s.W(s.count - 1, gas)
        assert np.abs(last[gas][:, [0, 3]] / post.decode(out["field"], gas)[gas][:, [0, 3]] - 1).max() <= HALF / 2
        with pytest.raises(FR.FramesError):
            s.W(s.count, gas)
        with pytest.raises(FR.FramesError):
            s.W(0, gas[:-1])

    class Stopped(Ctx):
        def check_cancelled(self):
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        cm.march(k["case"], 10**9, 4.0, Stopped())
    assert [p.name for p in Ctx.frames_folder.glob("*")] == [out["frames"]["id"] + ".zip"]


def test_a_full_disk_costs_the_pictures_not_the_run(sudden, monkeypatch):
    st, head = sudden.case()
    k = sudden.sc.cfd_state["cases"][head["id"]]

    class Ctx:
        frames_folder = Path(sudden.sc.user_dir) / "full"

    def full(self, *a):
        if self.rows:
            raise OSError(28, "No space left on device")
        self.rows.append({"t": 0.0, "iteration": 0, "size": [1, 1, 1, 1], "name": "0000"})
    monkeypatch.setattr(FR.Keeper, "_put", full)
    d = cm.march(k["case"], 100000, 4.0, Ctx())
    assert "No space left" in d["frames"].failed and d["frames"].finish({"data": ""}, d["U"], 1.0, 9) is None and not list(Ctx.frames_folder.glob("*"))


def test_room_old_sets_and_unreadable_ones(tmp_path):
    for k, size in enumerate((400, 300, 200)):
        p = tmp_path / f"{k:032x}.zip"
        p.write_bytes(b"x" * size)
        os.utime(p, (1000 + k, 1000 + k))
    assert FR.make_room(tmp_path, limit=900) == [] and FR.make_room(tmp_path, keep=f"{0:032x}", limit=500) == [f"{1:032x}", f"{2:032x}"]
    with pytest.raises(FR.FramesError) as e:
        FR.Frames(tmp_path, f"{0:032x}")
    assert e.value.code == "BAD_FRAMES"
    for bad in ("../runs", "", "g" * 32, None):
        with pytest.raises(FR.FramesError):
            FR.path_of(tmp_path, bad)
    left = tmp_path / ".1-aa.part"
    left.write_bytes(b"x")
    os.utime(left, (1000, 1000))
    FR._sweep(tmp_path)
    assert not left.exists() and FR.remove(tmp_path, [f"{0:032x}", "../x", f"{5:032x}"]) == 1
    assert [FR.count_for(n) for n in (2000, 25_000, 100_000, 400_000, 2_000_000)] == [240, 240, 125, 31, 24]
