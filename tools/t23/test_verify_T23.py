"""Negative and positive tests of verify_T23 (T23 "Checks first"): every measured check passes data that meets its threshold, refuses data
that misses it by a little, and refuses numbers from another computer. Made-up inputs only; nothing here measures anything."""

from __future__ import annotations

import copy
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T23 as V  # noqa: E402

SRC = V._sources(ROOT)


def good_eng() -> dict:
    quantities = [{"name": "apogee", "ours": 1000.5, "exact": 1000.0}, {"name": "burnout_speed_1", "ours": 100.0, "exact": 100.0}]
    log = lambda w: {"id": w["id"], "sha256": w["sha256"], "maker": w["maker"], "rows_in_file": 9, "rows_read": 9, "max_height_m": 100.0,
                     "stated_apogee_m": 100.05 if w["id"] in ("perfectflite-slcf", "eggtimer-euler") else None}
    return {
        "source": "laptop",
        "airbrakes": {"apogee_agl_m": 3020.0, "apogee_shut_m": 3400.0, "max_deployment": 0.9},
        "control_laws": {"rows": [{"law": x, "min_deployment": 0.0, "max_deployment": 1.0, "max_step": 0.02, "step_limit": 0.02,
                                   "apogee_m": 1010.0, "target_m": 1000.0} for x in V.LAWS]},
        "staging_analytic": {"rows": [{"id": f, "features": [f], "quantities": copy.deepcopy(quantities)}
                                      for f in ("two_stage", "three_stage", "delay", "boosters")]},
        "staging_bookkeeping": {"separations": [{"id": f"s{i}", "mass_before_kg": 2.0, "mass_after_kg": 2.0, "position_jump_m": 0.0,
                                                 "velocity_jump_m_s": 0.0, "t_separation_s": 1.0, "t_upper_ignition_s": 1.0} for i in range(3)],
                                "dropped": [{"id": f"d{i}", "end_height_m": 0.0, "points": 9} for i in range(3)]},
        "openrocket_three_stage": {"rows": [{"name": f"c{i}", "ours_m": 105.0, "openrocket_m": 100.0} for i in range(3)]},
        "unstaged_identical": {"before_commit": "0" * 40, "rows": [{"id": f"r{i}", "engine": e, "now": "a", "before": "a"}
                                                                   for i in range(3) for e in ("6dof", "3dof")]},
        "pods": {"instances": 3, **{k: {"ours": 1.0, "by_hand": 1.0} for k in ("mass_kg", "cg_m", "cna", "total_impulse_ns")}},
        "kml": {"validator": "x", "broken_file_errors": 1, "rows": [{"id": f"k{i}", "schema_errors": 0, "max_deg": 0.0, "max_alt_m": 0.0}
                                                                  for i in range(3)]},
        "logs": {"rows": [log(w) for w in SRC]},
        "log_variants": {"rows": [{"id": w["id"], "variant": v, "digest": "a", "original_digest": "a", "mapping": "automatic"}
                                  for w in SRC for v in V.VARIANTS]},
        "log_pairs": {"rows": [{"id": "p", "offset_found_s": 0.26, "offset_true_s": 0.25, "low_step_s": 0.05, "rows_low": 5, "rows_low_kept": 5,
                                "rows_high": 50, "rows_high_kept": 50}]},
        "trackers": {"rows": [{"id": f, "format": f, "error_m": 0.5} for f in ("gpx", "kml")]},
        "refusals": {"outside_domain": {"code": V.OUTSIDE_CODE, "requests": 0, "message": "outside"},
                     "switch_off": {b: {"code": "ONLINE_OFF", "requests": 0} for b in V.BUTTON_HOSTS}},
        "wmm": {"values": 100, "max_declination_deg": 0.005, "max_field_nt": 0.05},
        "earth": {"coriolis": {"east_m": 1.005, "exact_east_m": 1.0, "east_off_m": 0.0},
                  "geodesic": [{"id": str(i), "ours_m": 1.0, "published_m": 1.0} for i in range(3)]},
        "avionics": {"digest": "a", "repeat_digest": "a", "other_seed_digest": "b",
                     "rows": [{"sensor": s, "rms_vs_rocketpy_rel": 5e-4, "noise_sd": 1.01, "noise_sd_set": 1.0} for s in V.SENSORS]},
        "compare": {"self_max_difference": 0, "shift_found_s": 1.01, "shift_true_s": 1.0, "step_s": 0.05, "curves": 3},
        "simtable": {"rows": [{"id": str(i), "digest": "a", "single_digest": "a"} for i in range(4)],
                     "states": {s: True for s in V.STATES}, "csv_equal": True},
        "timeline": {"events": [{"kind": k, "t_s": float(i), "flight_t_s": float(i)} for i, k in enumerate(V.EVENTS_REQUIRED)]},
        "api": {k: True for k in V.API_FEATURES},
    }


def good_online() -> dict:
    fl = {"apogee_m": 900.0, "network_attempts": 0, "network_blocked": True}
    lv = [{"hpa": p, "t_k": 280.0, "ref_t_k": 280.005, "u_m_s": 1.0, "ref_u_m_s": 1.005, "v_m_s": -2.0, "ref_v_m_s": -2.0} for p in (850, 700, 500)]
    prof = {"levels": lv, "reference": "independent", "grid_distance_m": 900.0, "cached": True, "offline_flight": fl}
    return {"source": "laptop-online", "hrrr": copy.deepcopy(prof), "gfs": copy.deepcopy(prof), "era5": copy.deepcopy(prof),
            "sounding": {"cached": True, "offline_flight": dict(fl)}, "terrain": {"tile_max_difference_m": 0.0, "reference": "independent", "cached": True},
            "requests": {b: {"hosts": [h]} for b, h in V.BUTTON_HOSTS.items()}}


def good_ui() -> dict:
    return {"source": "webview2", "console_errors": 0, "external_requests": 0, "ids": {i: [{"ok": True}] for i in V.T23_IDS},
            "features": {f: True for f in V.UI_FEATURES},
            "page_switch": {t: {"first_ms": 100.0, "later_ms": [50.0] * 5} for t in V.NEW_TABS},
            "contrast": {t: {"samples": 300, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for t in V.THEMES},
            "keyboard": {"tabs": {t: {"reached": 9, "focusable": 9} for t in V.NEW_TABS}, "track3d_keyboard": True}}


ENG = {"airbrakes": V.b1, "control_laws": V.b2, "staging_analytic": V.s1, "staging_bookkeeping": V.s2, "openrocket_three_stage": V.s3,
       "unstaged_identical": V.z1, "pods": V.d1, "kml": V.g1, "logs": V.l1, "log_variants": V.l2, "log_pairs": V.l3, "trackers": V.l4,
       "wmm": V.e1, "earth": V.e2, "avionics": V.a1, "compare": V.c1, "simtable": V.t2, "timeline": V.q1, "api": V.m1}


@pytest.mark.parametrize("part", ENG)
def test_good_passes_missing_and_other_computers_fail(part):
    e = good_eng()
    ok, msg = ENG[part](e)
    assert ok, msg
    assert not ENG[part](None)[0]
    assert not ENG[part](dict(e, source="github-actions"))[0]
    assert not ENG[part]({k: v for k, v in e.items() if k != part})[0]
    assert not ENG[part](dict(e, **{part: {"error": "boom"}}))[0]


BAD = [
    (V.b1, "airbrakes", lambda p: p.update(apogee_agl_m=3013.504 * 1.0101)),
    (V.b1, "airbrakes", lambda p: p.update(apogee_shut_m=3019.0)),
    (V.b1, "airbrakes", lambda p: p.update(apogee_agl_m=None)),
    (V.b2, "control_laws", lambda p: p["rows"].pop()),
    (V.b2, "control_laws", lambda p: p["rows"][0].update(max_deployment=1.001)),
    (V.b2, "control_laws", lambda p: p["rows"][0].update(max_step=0.0201)),
    (V.b2, "control_laws", lambda p: p["rows"][1].update(apogee_m=1020.1)),
    (V.s1, "staging_analytic", lambda p: p["rows"][0]["quantities"][0].update(ours=1001.1)),
    (V.s1, "staging_analytic", lambda p: p["rows"].pop()),
    (V.s1, "staging_analytic", lambda p: p["rows"][1].update(quantities=[])),
    (V.s2, "staging_bookkeeping", lambda p: p["separations"][0].update(position_jump_m=2e-6)),
    (V.s2, "staging_bookkeeping", lambda p: p["separations"][0].update(velocity_jump_m_s=2e-6)),
    (V.s2, "staging_bookkeeping", lambda p: p["separations"][0].update(mass_after_kg=2.0000001)),
    (V.s2, "staging_bookkeeping", lambda p: p["separations"][0].update(t_separation_s=1.1)),
    (V.s2, "staging_bookkeeping", lambda p: p["dropped"][0].update(end_height_m=12.0)),
    (V.s2, "staging_bookkeeping", lambda p: p["dropped"].pop()),
    (V.s3, "openrocket_three_stage", lambda p: p["rows"][0].update(ours_m=110.1)),
    (V.z1, "unstaged_identical", lambda p: p["rows"][0].update(now="b")),
    (V.z1, "unstaged_identical", lambda p: p.update(before_commit=None)),
    (V.d1, "pods", lambda p: p["cna"].update(ours=1.00001)),
    (V.g1, "kml", lambda p: p["rows"][0].update(schema_errors=1)),
    (V.g1, "kml", lambda p: p.update(broken_file_errors=0)),
    (V.g1, "kml", lambda p: p["rows"][0].update(max_deg=2e-6)),
    (V.l1, "logs", lambda p: p["rows"].pop()),
    (V.l1, "logs", lambda p: p["rows"][0].update(rows_read=8)),
    (V.l1, "logs", lambda p: p["rows"][0].update(maker="CATS")),
    (V.l1, "logs", lambda p: p["rows"][0].update(sha256="0")),
    (V.l1, "logs", lambda p: [r.update(max_height_m=101.0) for r in p["rows"]]),
    (V.l1, "logs", lambda p: [r.update(stated_apogee_m=None) for r in p["rows"]]),
    (V.l2, "log_variants", lambda p: p["rows"][0].update(digest="b")),
    (V.l2, "log_variants", lambda p: p["rows"].pop(0)),
    (V.l2, "log_variants", lambda p: [r.update(mapping="by hand") for r in p["rows"]]),
    (V.l3, "log_pairs", lambda p: p["rows"][0].update(offset_found_s=0.28)),
    (V.l3, "log_pairs", lambda p: p["rows"][0].update(rows_high_kept=49)),
    (V.l4, "trackers", lambda p: p["rows"][0].update(error_m=1.1)),
    (V.l4, "trackers", lambda p: p["rows"].pop()),
    (V.e1, "wmm", lambda p: p.update(max_declination_deg=0.011)),
    (V.e1, "wmm", lambda p: p.update(max_field_nt=0.11)),
    (V.e1, "wmm", lambda p: p.update(values=99)),
    (V.e2, "earth", lambda p: p["coriolis"].update(east_m=1.011)),
    (V.e2, "earth", lambda p: p["coriolis"].update(east_off_m=0.5)),
    (V.e2, "earth", lambda p: p["geodesic"][0].update(ours_m=1.000002)),
    (V.a1, "avionics", lambda p: p["rows"][0].update(rms_vs_rocketpy_rel=0.0011)),
    (V.a1, "avionics", lambda p: p["rows"][0].update(noise_sd=1.06)),
    (V.a1, "avionics", lambda p: p.update(repeat_digest="b")),
    (V.a1, "avionics", lambda p: p.update(other_seed_digest="a")),
    (V.c1, "compare", lambda p: p.update(self_max_difference=1e-12)),
    (V.c1, "compare", lambda p: p.update(shift_found_s=1.06)),
    (V.t2, "simtable", lambda p: p["rows"][0].update(digest="b")),
    (V.t2, "simtable", lambda p: p["states"].update(aborted=False)),
    (V.t2, "simtable", lambda p: p.update(csv_equal=False)),
    (V.q1, "timeline", lambda p: p["events"].pop(4)),
    (V.q1, "timeline", lambda p: p["events"][0].update(t_s=99.0, flight_t_s=99.0)),
    (V.q1, "timeline", lambda p: p["events"][0].update(flight_t_s=0.1)),
    (V.m1, "api", lambda p: p.update(kml=False)),
]


@pytest.mark.parametrize("i", range(len(BAD)))
def test_a_small_miss_fails(i):
    fn, part, change = BAD[i]
    e = good_eng()
    change(e[part])
    assert not fn(e)[0]


def test_online_checks():
    e, o = good_eng(), good_online()
    for fn in (V.w1, V.w2):
        assert fn(o)[0], fn(o)[1]
        assert not fn(None)[0]
        assert not fn(dict(o, source="github-actions-online"))[0]
    assert V.w3(e, o)[0], V.w3(e, o)[1]
    for part, change in [("hrrr", lambda p: p["levels"][0].update(t_k=280.02)), ("hrrr", lambda p: p["levels"][0].update(u_m_s=1.02)),
                         ("hrrr", lambda p: p["levels"].pop()), ("hrrr", lambda p: p["offline_flight"].update(network_attempts=1)),
                         ("hrrr", lambda p: p["offline_flight"].update(network_blocked=False)), ("hrrr", lambda p: p.update(cached=False)),
                         ("hrrr", lambda p: p.update(reference=None)), ("hrrr", lambda p: p.update(grid_distance_m=2300.0))]:
        b = copy.deepcopy(o)
        change(b[part])
        assert not V.w1(b)[0]
    for part, change in [("gfs", lambda p: p["levels"][0].update(v_m_s=-2.02)), ("era5", lambda p: p["levels"].pop()),
                         ("sounding", lambda p: p.update(cached=False)), ("terrain", lambda p: p.update(tile_max_difference_m=0.002))]:
        b = copy.deepcopy(o)
        change(b[part])
        assert not V.w2(b)[0]
    b = copy.deepcopy(o)
    b["requests"]["weather.hrrr"]["hosts"].append("example.com")
    assert not V.w3(e, b)[0]
    for button, hosts, ok in (("weather.sounding", ["iem.weather.im", "mesonet.agron.iastate.edu"], True), ("weather.sounding", ["example.com", "mesonet.agron.iastate.edu"], False),
                              ("weather.sounding", [], False), ("weather.gfs", ["iem.weather.im"], False)):
        b = copy.deepcopy(o)
        b["requests"][button]["hosts"] = hosts
        assert V.w3(e, b)[0] is ok, (button, hosts)
    for change in (lambda r: r["outside_domain"].update(requests=1), lambda r: r["outside_domain"].update(code="X"),
                   lambda r: r["switch_off"].pop("terrain.dem"), lambda r: r["switch_off"]["weather.gfs"].update(requests=1)):
        x = good_eng()
        change(x["refusals"])
        assert not V.w3(x, o)[0]


def test_page_checks():
    u = good_ui()
    for fn in (V.p1, V.p2, V.p3, V.p4):
        assert fn(u)[0], fn(u)[1]
        assert not fn(None)[0]
        assert not fn(dict(u, source="github-actions-page"))[0]
    for fn, change in [(V.p1, lambda x: x["ids"].pop("UX-F6")), (V.p1, lambda x: x.update(console_errors=1)),
                       (V.p1, lambda x: x.update(external_requests=1)), (V.p1, lambda x: x["features"].update(log_wizard=False)),
                       (V.p2, lambda x: x["page_switch"]["flight/Compare"].update(first_ms=150.0)),
                       (V.p3, lambda x: x["contrast"]["dark"].update(worst_text=4.4)),
                       (V.p4, lambda x: x["keyboard"].update(track3d_keyboard=False)),
                       (V.p4, lambda x: x["keyboard"]["tabs"]["flight/Compare"].update(reached=8))]:
        b = copy.deepcopy(u)
        change(b)
        assert not fn(b)[0]


def test_capture():
    cap = {"task": "T23", "mode": "app", "etw_ok": True, "app_events_not_excepted": 0, "app_dns_not_excepted": 0, "app_events_loopback": 9,
           "network": {"default_routes": 1}}
    tour = {"tour": {"pages": ["flight"], "flight_status": "solved", "errors": []}}
    assert V.o1(cap, tour)[0], V.o1(cap, tour)[1]
    assert not V.o1(None, tour)[0]
    assert not V.o1(cap, None)[0]
    for k, v in (("task", "T18"), ("etw_ok", False), ("app_events_not_excepted", 1), ("app_dns_not_excepted", 1), ("app_events_loopback", 0),
                 ("network", {"default_routes": 0})):
        assert not V.o1(dict(cap, **{k: v}), tour)[0]


def test_repository_checks_refuse(tmp_path):
    for d in ("validation/flight_ext", "validation/cases/V-FLT-30"):
        shutil.copytree(ROOT / d, tmp_path / d)
    assert V.x1(tmp_path)[0], V.x1(tmp_path)[1]
    logs = tmp_path / V.LOGS_DIR
    (logs / "eggtimer data.csv").write_text("x", encoding="utf-8")
    assert not V.x1(tmp_path)[0]
    (logs / "eggtimer data.csv").unlink()
    f = logs / "raven-ndrt.csv"
    f.write_bytes(f.read_bytes() + b"0")
    assert not V.x1(tmp_path)[0]


def test_only_the_laptop_counts_and_no_check_is_skipped():
    e, o, u = good_eng(), good_online(), good_ui()
    assert V.t1(e, o, u)[0]
    assert not V.t1(dict(e, source="github-actions"), o, u)[0]
    assert not V.t1(e, None, u)[0]
    labels = [label.split()[0] for label, _ in V.checks(None, None, None, None, None, None)]
    assert labels == ["B1", "B2", "S1", "S2", "S3", "Z1", "D1", "G1", "L1", "L2", "L3", "L4", "W1", "W2", "W3", "E1", "E2", "A1", "C1", "T2",
                      "Q1", "M1", "X2", "P1", "P2", "P3", "P4", "O1", "X1", "K1", "Q2", "U1", "T1", "H2"]
