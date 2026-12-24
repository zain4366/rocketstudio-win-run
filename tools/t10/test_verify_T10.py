"""Negative tests of verify_T10: every check passes on a complete, good result and fails on each
planted fault (wrong source, a number past its threshold, a missing part). No engine needed."""

from __future__ import annotations

import copy
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T10 as v  # noqa: E402

TC = "https://www.thrustcurve.org/simfiles/"


def good_lib() -> dict:
    sample = []
    for i in range(52):
        tc = 100.0 + i
        ours = tc * (1.0 + (0.004 if i % 2 else -0.003))
        sample.append({"simfile_id": f"{i:024x}", "format": "RASP" if i % 3 else "RockSim", "data_url": TC + f"{i:024x}/download/data.eng",
                       "tc_samples": 30, "our_impulse_Ns": ours, "tc_impulse_Ns": tc, "rel": abs(ours - tc) / tc,
                       "catalogue_impulse_Ns": tc * 1.05, "licence": "PD", "repairs": []})
    files = [{"simfile_id": f"{i:024x}", "licence": ("PD", "free", "other", "unknown")[i % 4], "data_source": ("cert", "mfr", "user")[i % 3],
              "sha256": "a" * 64, "size": 1200, "data_url": TC + f"{i:024x}/download/data.eng",
              "inspector_licence": ("PD", "free", "other", "unknown")[i % 4], "inspector_source": ("cert", "mfr", "user")[i % 3]} for i in range(120)]
    return {"source": "laptop", "fixture": False, "origin": "button:thrustcurve.download", "sample": sample, "parse_errors": [],
            "manifest": {"files": files, "cached_files": 120}}


def good_engine() -> dict:
    fz = {k: {"inputs": 1200, "accepted": 400, "typed_errors": 800, "other_exceptions": 0, "timeouts": 0, "slowest_s": 0.05, "example": ""}
          for k in v.FUZZ_KINDS}
    fz["library_import"] = {"inputs": 250, "crashed": 0, "index_consistent": True}
    reqs = [{"path": "/api/v1/metadata.json", "body_keys": [], "gap_s": None}]
    reqs += [{"path": "/api/v1/search.json", "body_keys": ["impulseClass", "hasDataFiles", "availability", "maxResults"], "gap_s": 1.02}
             for _ in range(5)]
    reqs += [{"path": "/api/v1/download.json", "body_keys": ["motorIds", "data"], "gap_s": 1.01, "ids": 20, "data": "both"} for _ in range(4)]
    job = {"finished": {"state": "done"}, "cancel_ms": [20, 30, 40, 25, 60], "ended": "cancelled", "unchanged_after_cancel": True, "staging_left": 0}
    gen = []
    for name, cls in zip(("Generic H", "Generic J", "Generic M"), v.GENERIC_CLASSES):
        gen.append({"name": name, "class": cls, "class_from_curve": cls, "designation": f"{cls} 200", "label_in_file": True, "label_in_record": True,
                    "badge": "ESTIMATE", "thermo_source": "embedded table (NASA CEA, T7)", "inputs_file": f"data/motors/generic/{cls}.json",
                    "fresh": {"eng": {"header_ok": True, "points_ok": True}, "rse": {"header_ok": True, "points_ok": True}, "impulse_rel": 1e-6}})
    return {
        "source": "laptop",
        "fuzz": fz,
        "net": {"default_off": True, "refusals": dict(v.NET_REFUSALS), "requests_while_refused": 0},
        "client": {"requests": reqs, "retry": {"max_attempts": 3, "retry_after_honoured": True, "gave_up_cleanly": True},
                   "user_agent": "<APP_NAME>/0.1.0 (offline desktop app; motor download)"},
        "generic": gen,
        "solved_motor": {"appears": True, "from_values_equal": True, "estimate": True, "stale_shown": True, "absent_hidden": True,
                         "not_recomputed": True, "thermo_source": "NASA CEA", "designation": "J 412"},
        "configs": {"one_place": "modules.motor_library.inputs.configurations", "cluster_impulse_rel": 0.0, "cluster_class_ok": True,
                    "plugged_ok": True, "negative_delay_refused": True, "unlisted_delay_warned": True, "per_stage_ok": True,
                    "stale_dependent": True, "stale_from_solid": True, "undo_clears": True},
        "classes": {"records": 10, "mismatches": 0, "implementation": "rocketstudio.units.format.motor_class",
                    "overlay": {"max": 6, "six_ok": True, "seventh_refused": True}},
        "jobs": {"through": "sidecar job system", **{k: copy.deepcopy(job) for k in v.JOB_KINDS}},
    }


def good_caps() -> tuple[dict, dict, dict, dict]:
    off = {"task": "T10", "mode": "app", "etw_ok": True, "app_events_not_excepted": 0, "app_dns_not_excepted": 0, "app_events_loopback": 300,
           "network": {"default_routes": 1}, "app_remote_addresses": [], "exceptions_applied": [{"id": "EX-01", "events": 2, "dns": 1}]}
    tour = {"tour": {"pages": ["home", "motor-library", "settings"], "online_enabled_at_start": False,
                     "download_attempt": {"status": 409, "code": "ONLINE_OFF"}, "net_requests": 0}}
    on = {"task": "T10", "mode": "download", "etw_ok": True,
          "app_dns_names": [{"name": "www.thrustcurve.org (pid 10 rocketstudio-sidecar.exe)", "queries": 1},
                            {"name": "substrate.office.com (pid 11 msedgewebview2.exe browser) [EX-01]", "queries": 1}],
          "app_remote_addresses": [{"address": "1.2.3.4 (pid 10 rocketstudio-sidecar.exe)", "events": 40}]}
    rep = {"download": {"origin": "button:thrustcurve.download", "state": "done"}, "online_enabled_during": True, "online_enabled_after": False,
           "net_log": {"requests": 60, "hosts": ["www.thrustcurve.org"], "bytes_sent": 9000, "bytes_received": 4_000_000}}
    return off, tour, on, rep


def good_inst() -> dict:
    return {"source": "laptop", "files_scanned": 1700, "thrustcurve_markers": [], "cache_dirs": [], "foreign_motor_files": [],
            "generic_motor_files": ["data/motors/generic/a.eng", "data/motors/generic/b.eng", "data/motors/generic/c.eng"]}


def good_ui(tmp: Path) -> dict:
    (tmp / "ui").mkdir(parents=True, exist_ok=True)
    shots = []
    for page, tab, theme in v.SHOTS:
        f = f"T10_{page}_{tab}_{theme}.png".replace(" ", "_")
        (tmp / "ui" / f).write_bytes(b"x" * 6000)
        shots.append({"page": page, "tab": tab, "theme": theme, "file": f, "w": 1536, "h": 864, "console_errors": [], "overflow_x": False})
    return {"source": "webview2", "coverage": {i: [{"name": "a", "ok": True}] for i in v.UX_IDS}, "screenshots": shots,
            "all_console_errors": [], "requests": {"external": 0},
            "perf": {"page_switch_during_job_ms": [40, 50, 60, 55, 45, 70], "ui_cancel_ms": {k: [30, 40] for k in v.UI_JOB_KINDS},
                     "overlay": {"component": "uPlot", "series": 6}},
            "stale": {"library_stale_after_change": True, "dependent_stale_after_change": True, "cleared_after_solve": True},
            "badges": {k: True for k in ("solved_estimate", "solved_thermo_source", "generic_label", "downloaded_licence", "downloaded_source",
                                         "imported_licence")}}


@pytest.fixture()
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "OUT", tmp_path)
    return tmp_path


# ------------------------------------------------------------------ download and library

def test_l1_c1_good_and_faults():
    lib = good_lib()
    assert v.l1(lib)[0], v.l1(lib)
    assert v.c1(lib)[0], v.c1(lib)
    for mut in (lambda d: d.update(source="cloud-dry-run"), lambda d: d.update(fixture=True), lambda d: d.update(origin="script"),
                lambda d: d.update(sample=d["sample"][:49]), lambda d: d.update(parse_errors=["x"]),
                lambda d: [r.update(format="RASP") for r in d["sample"]],
                lambda d: d["sample"][3].update(our_impulse_Ns=d["sample"][3]["tc_impulse_Ns"] * 1.006, rel=0.006),
                lambda d: d["sample"][4].update(rel=0.0), lambda d: d["sample"][5].update(data_url="http://localhost/x"),
                lambda d: d["sample"][6].update(tc_samples=0), lambda d: d["sample"][7].pop("catalogue_impulse_Ns")):
        bad = good_lib()
        mut(bad)
        assert not v.l1(bad)[0]
    for mut in (lambda d: d["manifest"]["files"][0].update(licence=None), lambda d: d["manifest"]["files"][1].update(licence="CC-BY"),
                lambda d: d["manifest"]["files"][2].update(data_source=""), lambda d: d["manifest"]["files"][3].update(sha256="x"),
                lambda d: d["manifest"].update(cached_files=119), lambda d: d["manifest"]["files"][4].update(inspector_licence="other"),
                lambda d: d["manifest"].update(files=[], cached_files=0), lambda d: d["manifest"]["files"][5].update(data_url="")):
        bad = good_lib()
        mut(bad)
        assert not v.c1(bad)[0]


def test_f1():
    e = good_engine()
    assert v.f1(e)[0], v.f1(e)
    for mut in (lambda d: d["fuzz"]["eng"].update(inputs=999, accepted=199), lambda d: d["fuzz"]["rse"].update(other_exceptions=1),
                lambda d: d["fuzz"]["tc"].update(timeouts=1), lambda d: d["fuzz"]["tc"].update(slowest_s=2.5),
                lambda d: d["fuzz"].pop("rse"), lambda d: d["fuzz"]["eng"].update(accepted=10),
                lambda d: d["fuzz"]["library_import"].update(index_consistent=False), lambda d: d["fuzz"]["library_import"].update(inputs=10)):
        bad = good_engine()
        mut(bad)
        assert not v.f1(bad)[0]


def test_o1_o2():
    off, tour, on, rep = good_caps()
    assert v.o1(off, tour)[0], v.o1(off, tour)
    assert v.o2(on, rep)[0], v.o2(on, rep)
    assert not v.o1(None, tour)[0] and not v.o2(None, rep)[0]
    for mut in (lambda c, t: c.update(app_events_not_excepted=1), lambda c, t: c.update(app_dns_not_excepted=2),
                lambda c, t: c.update(app_events_loopback=0), lambda c, t: c.update(mode="download"), lambda c, t: c.update(etw_ok=False),
                lambda c, t: c.update(network={"default_routes": 0}), lambda c, t: t["tour"].update(pages=["home"]),
                lambda c, t: t["tour"].update(online_enabled_at_start=True), lambda c, t: t["tour"].update(download_attempt={"status": 202}),
                lambda c, t: t["tour"].update(net_requests=1)):
        c, t, _, _ = good_caps()
        mut(c, t)
        assert not v.o1(c, t)[0]
    for mut in (lambda c, r: c["app_dns_names"].append({"name": "cdn.example.com (pid 10 rocketstudio-sidecar.exe)"}),
                lambda c, r: c["app_remote_addresses"].append({"address": "5.6.7.8 (pid 12 msedgewebview2.exe renderer)"}),
                lambda c, r: r["download"].update(origin="script"), lambda c, r: r.update(online_enabled_after=True),
                lambda c, r: r["net_log"].update(hosts=["www.thrustcurve.org", "example.com"]), lambda c, r: r["net_log"].update(requests=0),
                lambda c, r: c.update(mode="app"), lambda c, r: r["download"].update(state="failed"),
                lambda c, r: r.update(errors=["status poll: internal sidecar error"])):
        _, _, c, r = good_caps()
        mut(c, r)
        assert not v.o2(c, r)[0]


def _net_root(tmp: Path, extra: dict[str, str] | None = None) -> Path:
    pkg = tmp / "engine" / "rocketstudio"
    (pkg / "net").mkdir(parents=True)
    (pkg / "api").mkdir(parents=True)
    (pkg / "net" / "core.py").write_text("import urllib.request\nimport ssl\n", encoding="utf-8")
    (pkg / "api" / "t10.py").write_text("from ..net import grant_for_button\ng = grant_for_button('x')\n", encoding="utf-8")
    (pkg / "api" / "other.py").write_text("import json\n", encoding="utf-8")
    for rel, text in (extra or {}).items():
        (pkg / rel).parent.mkdir(parents=True, exist_ok=True)
        (pkg / rel).write_text(text, encoding="utf-8")
    return tmp


def test_n1(tmp_path):
    root = _net_root(tmp_path / "a")
    assert v.n1(good_engine(), root)[0], v.n1(good_engine(), root)
    for extra in ({"solid/x.py": "import urllib.request\n"}, {"io/y.py": "from http import client\nimport socket\n"},
                  {"flight/z.py": "import requests\n"}, {"api/w.py": "from urllib import request\n"},
                  {"api/q.py": "x = grant_for_button('thrustcurve.download')\n"}, {"core/s.py": "import ssl\n"},
                  {"api/server.py": "import socket\nimport ssl\n"}, {"solid/s.py": "import socket\n"}):
        r = _net_root(tmp_path / str(abs(hash(str(extra)))), extra)
        probs = v.choke_point_problems(r)
        # "from http import client" is http.client; "from urllib import request" is urllib.request
        assert probs, extra
    for mut in (lambda d: d["net"].update(default_off=False), lambda d: d["net"]["refusals"].update(redirect=None),
                lambda d: d["net"]["refusals"].pop("plain_http"), lambda d: d["net"].update(requests_while_refused=1),
                lambda d: d.update(source="cloud-dry-run")):
        bad = good_engine()
        mut(bad)
        assert not v.n1(bad, root)[0]


def test_n1_loopback_socket_allowed(tmp_path):
    root = _net_root(tmp_path, {"api/server.py": "import socket\n", "api/ws.py": "import socket\n",
                                "flight/rocketpy_adapter.py": "import socket\n"})
    assert v.choke_point_problems(root) == []


def test_a1():
    assert v.a1(good_engine())[0], v.a1(good_engine())
    for mut in (lambda d: d["client"]["requests"][3].update(gap_s=0.5), lambda d: d["client"]["requests"][-1].update(ids=21),
                lambda d: d["client"]["requests"][-1].update(data="file"), lambda d: d["client"]["requests"].pop(0),
                lambda d: d["client"]["requests"][2].update(body_keys=["email"]), lambda d: d["client"]["retry"].update(max_attempts=5),
                lambda d: d["client"]["retry"].update(retry_after_honoured=False), lambda d: d["client"].update(user_agent=""),
                lambda d: d["client"]["requests"].insert(7, {"path": "/api/v1/search.json", "body_keys": [], "gap_s": 1.1})):
        bad = good_engine()
        mut(bad)
        assert not v.a1(bad)[0]


def _inst_root(tmp: Path, spec: str = "datas += [('data/motors', 'data/motors')]", row: str = "Downloaded at runtime, not bundled") -> Path:
    (tmp / "app" / "sidecar").mkdir(parents=True)
    (tmp / "docs").mkdir(parents=True)
    (tmp / "app/sidecar/rocketstudio-sidecar.spec").write_text(spec, encoding="utf-8")
    (tmp / "docs/licences.md").write_text(f"| ThrustCurve.org simulator files | x | {row} |\n", encoding="utf-8")
    return tmp


def test_i1(tmp_path):
    root = _inst_root(tmp_path / "a")
    assert v.i1(good_inst(), root)[0], v.i1(good_inst(), root)
    assert not v.i1(good_inst(), _inst_root(tmp_path / "b", spec="datas = []"))[0]
    assert not v.i1(good_inst(), _inst_root(tmp_path / "c", row="Data at runtime"))[0]
    for mut in (lambda d: d.update(thrustcurve_markers=["x/manifest.json"]), lambda d: d.update(cache_dirs=["cache/thrustcurve"]),
                lambda d: d.update(foreign_motor_files=["x/AT_H128.eng"]), lambda d: d.update(generic_motor_files=["a"]),
                lambda d: d.update(files_scanned=3), lambda d: d.update(source="cloud-dry-run")):
        bad = good_inst()
        mut(bad)
        assert not v.i1(bad, root)[0]



def test_i1_permitted_snapshot(tmp_path):
    """ADR-010 amendment 2: the ThrustCurve.org snapshot is accepted only in data/motors/thrustcurve, fully checked, with the
    licence row saying so; a ThrustCurve file anywhere else still fails."""
    snap = {"dir": "sidecar/_internal/data/motors/thrustcurve", "ok": True, "problems": [], "files": 1500, "records": 1400,
            "snapshot_utc": "2026-11-28T10:00:00Z"}
    row = "Bundled with ThrustCurve.org's written permission (snapshot); also downloadable at runtime"
    root = _inst_root(tmp_path / "a", row=row)
    good = dict(good_inst(), bundled_snapshot=snap)
    assert v.i1(good, root)[0], v.i1(good, root)
    # the snapshot with the old row, a failing snapshot check, a snapshot elsewhere, files outside it
    assert not v.i1(good, _inst_root(tmp_path / "b"))[0]
    for mut in (lambda d: d["bundled_snapshot"].update(ok=False, problems=["3 of 1500 files missing or changed"]),
                lambda d: d["bundled_snapshot"].update(dir="sidecar/_internal/data/thrustcurve"),
                lambda d: d.update(foreign_motor_files=["x/AT_H128.eng"]), lambda d: d.update(cache_dirs=["cache/thrustcurve"])):
        bad = dict(good_inst(), bundled_snapshot=dict(snap))
        mut(bad)
        assert not v.i1(bad, root)[0]
    # no snapshot: either row wording passes
    assert v.i1(good_inst(), root)[0]
    # About's licence folder for the snapshot passes beside a checked snapshot, never without one
    assert v.i1(dict(good, licence_text_dirs=["licenses/data/thrustcurve"]), root)[0]
    assert not v.i1(dict(good_inst(), licence_text_dirs=["licenses/data/thrustcurve"]), root)[0]


def _scan(tmp_path, monkeypatch, layout, snapshot_ok=True):
    """run_T10's installer scan over a fake installed app (the real function, its inputs pointed at tmp_path)."""
    import json
    import run_T10 as r
    inst = tmp_path / "install"
    for rel, text in layout.items():
        f = inst / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    (tmp_path / "results" / "T2" / "logs").mkdir(parents=True)
    (tmp_path / "results" / "T2" / "logs" / "installer.json").write_text(json.dumps({"install_dir": str(inst)}), encoding="utf-8")
    (tmp_path / "out").mkdir()
    (tmp_path / "shared").mkdir()
    shutil.copy(Path(__file__).resolve().parents[2] / "shared" / "constants.json", tmp_path / "shared" / "constants.json")
    monkeypatch.setattr(r, "ROOT", tmp_path)
    monkeypatch.setattr(r, "OUT", tmp_path / "out")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))
    import thrustcurve_bundle
    monkeypatch.setattr(thrustcurve_bundle, "check", lambda d: {"ok": snapshot_ok, "problems": [] if snapshot_ok else ["x"], "files": 1, "records": 1})
    rc = r.stage_installer()
    return rc, json.loads((tmp_path / "out" / "installer.json").read_text(encoding="utf-8"))


SNAP_LAYOUT = {"sidecar/_internal/data/motors/thrustcurve/BUNDLE.json": "{}",
               "sidecar/_internal/data/motors/generic/generic-h.eng": "; generic",
               "licenses/data/thrustcurve/LICENSE.txt": "ThrustCurve.org motor database, shipped with ThrustCurve.org's written permission"}


def test_scan_licence_folder_beside_the_snapshot(tmp_path, monkeypatch):
    rc, out = _scan(tmp_path, monkeypatch, SNAP_LAYOUT)
    assert rc == 0 and out["cache_dirs"] == [] and out["licence_text_dirs"] == ["licenses/data/thrustcurve"]


def test_scan_licence_folder_counts_as_cache_otherwise(tmp_path, monkeypatch):
    rc, out = _scan(tmp_path / "a", monkeypatch, SNAP_LAYOUT, snapshot_ok=False)
    assert rc == 1 and out["cache_dirs"] == ["licenses/data/thrustcurve"]
    extra = dict(SNAP_LAYOUT, **{"licenses/data/thrustcurve/AT_H128.eng": "; not a licence"})
    rc, out = _scan(tmp_path / "b", monkeypatch, extra)
    assert rc == 1 and "licenses/data/thrustcurve" in out["cache_dirs"]
    rc, out = _scan(tmp_path / "c", monkeypatch, dict(SNAP_LAYOUT, **{"licenses/data/thrustcurve/LICENSE.txt": "some other text"}))
    assert rc == 1 and out["cache_dirs"] == ["licenses/data/thrustcurve"]
    rc, out = _scan(tmp_path / "d", monkeypatch, dict(SNAP_LAYOUT, **{"cache/thrustcurve/x.txt": "x"}))
    assert rc == 1 and "cache/thrustcurve" in out["cache_dirs"]

# ------------------------------------------------------------------ motors

def test_g1_m1_k1_e1_j1():
    e = good_engine()
    for fn in (v.g1, v.m1, v.k1, v.e1, v.j1):
        assert fn(e)[0], (fn.__name__, fn(e))
    muts = {
        v.g1: [lambda d: d["generic"].pop(), lambda d: d["generic"][0].update(**{"class": "G"}), lambda d: d["generic"][1].update(class_from_curve="K"),
               lambda d: d["generic"][2].update(label_in_file=False), lambda d: d["generic"][0].update(badge="VERIFIED"),
               lambda d: d["generic"][0].update(thermo_source=""), lambda d: d["generic"][1].update(inputs_file="tools/x.json"),
               lambda d: d["generic"][2]["fresh"]["rse"].update(points_ok=False), lambda d: d["generic"][0]["fresh"].update(impulse_rel=0.002)],
        v.m1: [lambda d: d["solved_motor"].update(appears=False), lambda d: d["solved_motor"].update(from_values_equal=False),
               lambda d: d["solved_motor"].update(stale_shown=False), lambda d: d["solved_motor"].update(not_recomputed=False),
               lambda d: d["solved_motor"].update(thermo_source=" "), lambda d: d["solved_motor"].update(absent_hidden=False)],
        v.k1: [lambda d: d["configs"].update(one_place="modules.design.inputs"), lambda d: d["configs"].update(cluster_impulse_rel=1e-6),
               lambda d: d["configs"].update(plugged_ok=False), lambda d: d["configs"].update(negative_delay_refused=False),
               lambda d: d["configs"].update(stale_dependent=False), lambda d: d["configs"].update(stale_from_solid=False),
               lambda d: d["configs"].update(undo_clears=False), lambda d: d["configs"].update(unlisted_delay_warned=None)],
        v.e1: [lambda d: d["classes"].update(mismatches=1), lambda d: d["classes"].update(implementation="rocketstudio.solid.ballistics.motor_class"),
               lambda d: d["classes"]["overlay"].update(seventh_refused=False), lambda d: d["classes"]["overlay"].update(max=8)],
        v.j1: [lambda d: d["jobs"]["thrustcurve.download"].update(cancel_ms=[20, 30, 40, 25, 260]),
               lambda d: d["jobs"]["motors.import"].update(cancel_ms=[20, 30]), lambda d: d["jobs"]["motors.reindex"].update(unchanged_after_cancel=False),
               lambda d: d["jobs"]["motors.import"].update(staging_left=1), lambda d: d["jobs"].pop("motors.reindex"),
               lambda d: d["jobs"]["thrustcurve.download"].update(finished={"state": "failed"}), lambda d: d["jobs"].update(through="direct")],
    }
    for fn, ms in muts.items():
        for mut in ms:
            bad = good_engine()
            mut(bad)
            assert not fn(bad)[0], (fn.__name__, fn(bad))
        bad = good_engine()
        bad["source"] = "cloud-dry-run"
        assert not fn(bad)[0]


# ------------------------------------------------------------------ UI

def test_ui_checks(out):
    ui = good_ui(out)
    for fn in (v.u1, v.s2, v.p2, v.t1, v.b1):
        assert fn(ui)[0], (fn.__name__, fn(ui))
    muts = {
        v.u1: [lambda d: d["coverage"].pop("SET-06"), lambda d: d["coverage"]["UX-ML2"].append({"name": "x", "ok": False})],
        v.s2: [lambda d: d["screenshots"].pop(), lambda d: d["screenshots"][0].update(w=1280), lambda d: d["screenshots"][1].update(overflow_x=True),
               lambda d: d.update(all_console_errors=["boom"]), lambda d: d["requests"].update(external=1)],
        v.p2: [lambda d: d["perf"].update(page_switch_during_job_ms=[40, 50, 160, 55, 45, 70]), lambda d: d["perf"].update(page_switch_during_job_ms=[40]),
               lambda d: d["perf"]["ui_cancel_ms"].update({"motors.import": [250]}), lambda d: d["perf"]["ui_cancel_ms"].pop("motors.reindex"),
               lambda d: d["perf"].update(overlay={"component": "canvas", "series": 6}), lambda d: d["perf"]["overlay"].update(series=7)],
        v.t1: [lambda d: d["stale"].update(cleared_after_solve=False), lambda d: d["stale"].pop("dependent_stale_after_change")],
        v.b1: [lambda d: d["badges"].update(generic_label=False), lambda d: d["badges"].pop("downloaded_licence")],
    }
    for fn, ms in muts.items():
        for mut in ms:
            bad = good_ui(out)
            mut(bad)
            assert not fn(bad)[0], fn.__name__
        bad = good_ui(out)
        bad["source"] = "chrome-cloud"
        assert not fn(bad)[0]
    ui = good_ui(out)
    (out / "ui" / ui["screenshots"][0]["file"]).write_bytes(b"x")         # a file too small to be a screenshot
    assert not v.s2(ui)[0]


# ------------------------------------------------------------------ code

def _pages(tmp: Path, extra: str = "", css: str = "") -> tuple[Path, Path]:
    pages, cssd = tmp / "pages", tmp / "css"
    pages.mkdir(parents=True)
    cssd.mkdir(parents=True)
    for n in v.PAGE_FILES:
        body = "import { plot } from \"../components/plot.js\";\n" if n == "motor_library_compare.js" else ""
        if n == "motor_library.js":
            body += "const f = pageFrame(id, {});\n"
        (pages / n).write_text(body + (extra if n == "motor_library_browse.js" else ""), encoding="utf-8")
    (cssd / "tokens.css").write_text(":root { --a: #fff; }\n", encoding="utf-8")
    (cssd / "components.css").write_text(css or ".x { color: var(--a); }\n", encoding="utf-8")
    return pages, cssd


def test_k2(tmp_path):
    assert v.page_problems(*_pages(tmp_path / "a")) == []
    for i, (extra, css) in enumerate((("el.style.color = '#ff0000';\n", ""), ("fetch('/v1/x');\n", ""), ("const total_impulse_Ns = 3;\n", ""),
                                      ("impulse += f * dt;\n", ""), ("new uPlot(opts, data, el);\n", ""), ("", ".x { color: rgb(1,2,3); }\n"),
                                      ("const c = motorClass(I);\n", ""))):
        assert v.page_problems(*_pages(tmp_path / f"b{i}", extra, css)), (extra, css)


def _doc_root(tmp: Path, adr: str | None = None, issues: int = 7, ex: list[str] | None = None) -> Path:
    (tmp / "docs/adr").mkdir(parents=True)
    (tmp / "shared").mkdir(parents=True)
    text = adr if adr is not None else ("Status: Accepted\nmetadata.json search.json download.json at least 1.0 s; manifest.json; licence; "
                                        "Retry-After; never bundled (not bundled)\n")
    (tmp / "docs/adr/ADR-010-thrustcurve-download.md").write_text(text, encoding="utf-8")
    rows = "\n".join(f"| {n} | {w} | x |" for n, w in zip(range(1, issues + 1), v.OPEN_ISSUES))
    (tmp / "docs/open_data_issues.md").write_text(rows + "\n" + " ".join(v.OPEN_ISSUES[issues:]) + "\n", encoding="utf-8")
    import json
    (tmp / "shared/offline_exceptions.json").write_text(json.dumps({"exceptions": [{"id": i} for i in (ex or ["EX-01"])]}), encoding="utf-8")
    (tmp / "STATUS.md").write_text("nothing\n", encoding="utf-8")
    return tmp


def test_d1(tmp_path):
    assert v.doc_problems(_doc_root(tmp_path / "a")) == []
    assert v.doc_problems(_doc_root(tmp_path / "b", adr="Status: Proposed\n"))
    assert v.doc_problems(_doc_root(tmp_path / "c", issues=6))
    assert v.doc_problems(_doc_root(tmp_path / "d", ex=["EX-01", "EX-02"]))
    r = _doc_root(tmp_path / "e", ex=["EX-01", "EX-02"])
    (r / "STATUS.md").write_text("Decision: EX-02 added, owner 2026-11-15\n", encoding="utf-8")
    assert v.doc_problems(r) == ["named exception EX-02 is not in PLAN.md"]
    (r / "PLAN.md").write_text("v1.1.2: EX-02\n", encoding="utf-8")
    assert v.doc_problems(r) == []


def _script_root(tmp: Path, push: str, e2e: str) -> Path:
    (tmp / "tools/t10").mkdir(parents=True)
    (tmp / "tools/run_T10.ps1").write_text("function Other {}\nfunction Stage-Push {\n" + push + "\n}\nfunction After {}\n", encoding="utf-8")
    (tmp / "tools/t10/e2e_T10.cjs").write_text(e2e, encoding="utf-8")
    return tmp


GOOD_PUSH = "    $ErrorActionPreference = 'Continue'\n    $dirty = @(git status --porcelain --untracked-files=no)\n    git rebase \"origin/$branch\""
GOOD_E2E = "const SAVED = (s, e) => new RegExp(`${s}( \\\\(\\\\d+\\\\))?\\\\.${e}$`);\nconst HOME = require('os').homedir(); x.split(HOME).join(\"~\");\n"


def test_w1(tmp_path):
    assert v.script_problems(_script_root(tmp_path / "a", GOOD_PUSH, GOOD_E2E)) == []
    assert v.script_problems(_script_root(tmp_path / "b", GOOD_PUSH.replace('git rebase', 'git rebase --autostash'), GOOD_E2E))
    assert v.script_problems(_script_root(tmp_path / "c", GOOD_PUSH + "\n git stash push", GOOD_E2E))
    assert v.script_problems(_script_root(tmp_path / "d", GOOD_PUSH.replace("git status --porcelain", "git diff"), GOOD_E2E))
    assert v.script_problems(_script_root(tmp_path / "e", GOOD_PUSH.replace("'Continue'", "'Stop'"), GOOD_E2E))
    assert v.script_problems(_script_root(tmp_path / "f", GOOD_PUSH, GOOD_E2E.replace("( \\\\(\\\\d+\\\\))?", "")))
    assert v.script_problems(_script_root(tmp_path / "g", GOOD_PUSH, GOOD_E2E.replace("\"~\"", "'x'")))


def test_thresholds_are_the_prompt_values():
    assert v.PARSE_FILES_MIN == 50 and v.IMPULSE_TOL == 0.005 and v.FUZZ_MIN == 1000
    assert v.CANCEL_MS == 200.0 and v.PAGE_SWITCH_MS == 150.0 and v.OVERLAY_MAX == 6
    assert v.GENERIC_CLASSES == ("H", "J", "M") and v.REQ_GAP_S == 1.0 and v.IDS_PER_REQUEST == 20
    assert set(v.LICENCE_CLASSES) == {"PD", "free", "other", "unknown"}


def teardown_module(module):
    shutil.rmtree(Path(__file__).resolve().parent / "__pycache__", ignore_errors=True)
