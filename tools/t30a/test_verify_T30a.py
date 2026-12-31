"""Negative and positive tests of verify_T30a (T30a "Checks first"): every measured check passes data that meets its threshold, refuses data that misses it by a little,
refuses a missing part and a source nobody named. Made-up inputs only."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T30a as V  # noqa: E402

HASH = "c" * 64


def stream(project: str, fmt: str, receiver: str) -> dict:
    r = {"project": project, "format": fmt, "receiver": receiver, "lines_of_the_trace": 2000, "sent": 2000, "received": 2000, "twice": 0, "out_of_order": 0, "not_readable": 0, "values": 9000,
         "samples": {s: {"trace": 100, "read": 100} for s in V.SENSORS}, "worst_at": ""}
    return {**r, **({"worst_last_digits": 0.5} if fmt == "text" else {"not_equal_32_bit": 0})}


def timing(fmt: str, hz: float, late: float) -> dict:
    return {"format": fmt, "rate_hz": hz, "seconds": 20.0, "lines": int(20 * hz) + 1, "late_99_ms": late * 0.99, "late_999_ms": 990.0 / hz, "late_max_ms": 30.0, "drift_ms": 0.9}


@pytest.fixture(scope="module")
def engine() -> dict:
    unchanged = [{"case": c, "what": w, "before": "b", "now": "b"} for c in V.OLD_EXAMPLES for w in ("input_hash", "file")] + [{"case": "sensors: a", "what": "sensor file", "before": "s", "now": "s"}]
    return {"source": "cloud", "code_hash": HASH,
            "stream": {"rows": [stream(p, f, r) for p in V.STREAM_PROJECTS for f in V.FORMATS for r in V.RECEIVERS[f]]},
            "timing": {"rows": [timing(f, hz, V.LATE_99_MS) for f in V.FORMATS for hz in V.RATES]},
            "serial": {"pair": "pty", "rows": [{**timing(f, 100.0, V.SERIAL_99_MS), "received": 2001, "wrong_lines": 0} for f in V.FORMATS]},
            "injected": {"rows": [{"way": w, "period_ms": 10.0, "injected": 40, "landed_minus_sample_ms": [9.9] * 39 + [-9.9]} for w in V.WAYS]},
            "verdicts": {"got": dict(V.VERDICTS), "repeats_sent": 3, "repeats_counted": 3},
            "practice": {"rows": [{"project": p, "format": f, "events": {e: {"verdict": "on_time", "planned_s": 20.0, "found_s": 20.99} for e in V.PRACTICE_EVENTS}} for p in V.PRACTICE_PROJECTS for f in V.FORMATS]},
            "sockets": {"listening_before": ["127.0.0.1:5000"], "listening_during": ["127.0.0.1:5000"], "listening_after": ["127.0.0.1:5000"], "to_other_machines": [], "bench_process_sockets": 0, "udp": 0, "looks": 50,
                        "bench_process_seen": True, "control_seen": True},
            "refusals": {"names": {n: "BAD_PORT" for n in V.BAD_NAMES}, "overfull": "LINE_FULL", "overfull_load_percent": 101.0, "without_the_word": "NOT_CONFIRMED", "port_opened_without_the_word": False},
            "api": {f: True for f in V.API_FEATURES}, "unchanged": {"before_commit": "a" * 40, "rows": unchanged}}


@pytest.fixture(scope="module")
def page() -> dict:
    return {"source": "chrome-cloud", "ids": {i: [{"name": "n", "ok": True}] for i in V.T30A_IDS}, "features": {f: True for f in V.UI_FEATURES}, "console_errors": 0, "external_requests": 0, "stray_words": 0,
            "page_switch": {k: {"first_ms": 80.0, "later_ms": [30.0] * V.LATER_VISITS_MIN} for k in V.NEW_TABS}, "while_running": {"switch_ms": [100.0] * V.LATER_VISITS_MIN},
            "contrast": {t: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for t in V.THEMES}, "keyboard": {"tabs": {k: {"focusable": 9, "reached": 9} for k in V.NEW_TABS}},
            "windows": {w: {k: {"sideways_px": 0, "cut_off": []} for k in V.NEW_TABS} for w in V.WINDOWS}}


SIZES = {"source": "github-windows", "sidecar_bytes": 699e6, "installer_bytes": 299e6, "added": ["pyserial"], "gone": [], "serial_network_modules": [], "bench_in_build": True, "ports_listed_in_build": True}
CAPTURE = {"source": "cloud", "control_packet_seen": True, "packets_off_machine": 0, "tour_errors": [], "bench": {"state": "finished", "lines": 500}}
ENGINE = {"stream": V.c1, "timing": V.j1, "serial": V.j2, "injected": V.e1, "verdicts": V.e2, "practice": V.e3, "sockets": V.n1, "refusals": V.f1, "api": V.a1, "unchanged": V.z1}
PAGE = {"features": V.p1, "page_switch": V.p2, "while_running": V.p2, "contrast": V.p3, "keyboard": V.p4, "windows": V.p5}


def _set(d, path, value):
    d = copy.deepcopy(d)
    at = d
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value(at[path[-1]]) if callable(value) else value
    return d


@pytest.mark.parametrize("part", ENGINE)
def test_good_measurements_pass_and_missing_ones_do_not(engine, part):
    ok, msg = ENGINE[part](engine)
    assert ok is True, msg
    for bad in (None, {}, {**engine, "source": "dev"}, {k: v for k, v in engine.items() if k != part}, {**engine, part: {"error": "x"}}):
        assert ENGINE[part](bad)[0] is not True


def test_the_values_the_capture_and_the_sizes(engine):
    assert V.c2(engine)[0] is True and V.s1(SIZES)[0] is True and V.n2(CAPTURE)[0] is True
    for bad in (None, {**SIZES, "source": "cloud"}, {**SIZES, "sidecar_bytes": 701e6}, {**SIZES, "installer_bytes": 301e6}, {**SIZES, "added": []}, {**SIZES, "added": ["pyserial", "x"]}, {**SIZES, "gone": ["scipy"]},
                {**SIZES, "serial_network_modules": ["serial.rfc2217"]}, {**SIZES, "bench_in_build": False}, {**SIZES, "ports_listed_in_build": None}, {**SIZES, "sidecar_bytes": None}):
        assert V.s1(bad)[0] is not True
    for bad in (None, {**CAPTURE, "source": "dev"}, {**CAPTURE, "error": "x"}, {**CAPTURE, "control_packet_seen": False}, {**CAPTURE, "packets_off_machine": 1}, {**CAPTURE, "packets_off_machine": None}, {**CAPTURE, "bench": None},
                {**CAPTURE, "bench": {"state": "finished", "lines": 499}}, {**CAPTURE, "bench": {"state": "cancelled", "lines": 900}}, {**CAPTURE, "tour_errors": ["x"]}):
        assert V.n2(bad)[0] is not True


@pytest.mark.parametrize("part", PAGE)
def test_a_good_page_run_passes_and_a_missing_one_does_not(page, part):
    ok, msg = PAGE[part](page)
    assert ok is True, msg
    for bad in (None, {**page, "source": "dev"}, {k: v for k, v in page.items() if k != part}):
        assert PAGE[part](bad)[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.c1, ("stream", "rows"), lambda r: r[1:]), (V.c1, ("stream", "rows", 0, "sent"), 1999), (V.c1, ("stream", "rows", 1, "received"), 2001), (V.c1, ("stream", "rows", 2, "twice"), 1), (V.c1, ("stream", "rows", 0, "out_of_order"), None),
    (V.c1, ("stream", "rows", 0, "not_readable"), 1), (V.c1, ("stream", "rows", 0, "samples", "gnss", "read"), 99), (V.c1, ("stream", "rows", 0, "samples", "barometer"), {"trace": 0, "read": 0}),
    (V.c1, ("stream", "rows", 0), lambda r: {**r, "lines_of_the_trace": 0, "sent": 0, "received": 0}),
    (V.c2, ("stream", "rows", 0, "worst_last_digits"), 0.51), (V.c2, ("stream", "rows", 0, "worst_last_digits"), None), (V.c2, ("stream", "rows", 2, "not_equal_32_bit"), 1), (V.c2, ("stream", "rows", 0, "values"), 999), (V.c2, ("stream", "rows"), []),
    (V.j1, ("timing", "rows", 0, "late_99_ms"), 2.01), (V.j1, ("timing", "rows", 1, "late_999_ms"), 5.1), (V.j1, ("timing", "rows", 0, "drift_ms"), 1.1), (V.j1, ("timing", "rows", 0, "drift_ms"), None), (V.j1, ("timing", "rows", 0, "seconds"), 19.0),
    (V.j1, ("timing", "rows", 0, "lines"), 1900), (V.j1, ("timing", "rows"), lambda r: r[1:]),
    (V.j2, ("serial", "pair"), "loop"), (V.j2, ("serial", "rows", 0, "received"), 2000), (V.j2, ("serial", "rows", 1, "wrong_lines"), 1), (V.j2, ("serial", "rows", 0, "late_99_ms"), 5.1), (V.j2, ("serial", "rows"), lambda r: r[1:]),
    (V.e1, ("injected", "rows", 0, "landed_minus_sample_ms", 3), 10.1), (V.e1, ("injected", "rows", 4, "landed_minus_sample_ms", 3), -10.1), (V.e1, ("injected", "rows", 1, "injected"), 41), (V.e1, ("injected", "rows"), lambda r: r[1:]),
    (V.e1, ("injected", "rows", 2, "landed_minus_sample_ms"), [1.0] * 39), (V.e1, ("injected", "rows", 2, "period_ms"), None),
    (V.e2, ("verdicts", "got", "early"), "on_time"), (V.e2, ("verdicts", "got"), {}), (V.e2, ("verdicts", "repeats_counted"), 2), (V.e2, ("verdicts", "repeats_sent"), 0),
    (V.e3, ("practice", "rows", 0, "events", "main", "found_s"), 21.1), (V.e3, ("practice", "rows", 0, "events", "main", "verdict"), "missing"), (V.e3, ("practice", "rows"), lambda r: r[1:]),
    (V.n1, ("sockets", "listening_during"), ["127.0.0.1:5000", "0.0.0.0:14550"]), (V.n1, ("sockets", "listening_after"), []), (V.n1, ("sockets", "listening_before"), []), (V.n1, ("sockets", "to_other_machines"), ["192.0.2.1:80"]),
    (V.n1, ("sockets", "bench_process_sockets"), 1), (V.n1, ("sockets", "udp"), 1), (V.n1, ("sockets", "looks"), 49), (V.n1, ("sockets", "control_seen"), False), (V.n1, ("sockets", "bench_process_seen"), False),
    (V.f1, ("refusals", "names", V.BAD_NAMES[0]), None), (V.f1, ("refusals", "overfull"), None), (V.f1, ("refusals", "overfull_load_percent"), 99.0), (V.f1, ("refusals", "without_the_word"), "started"),
    (V.f1, ("refusals", "port_opened_without_the_word"), None),
    (V.a1, ("api", V.API_FEATURES[0]), "no"), (V.z1, ("unchanged", "rows", 0, "now"), "x"), (V.z1, ("unchanged", "rows"), lambda r: r[:-1]), (V.z1, ("unchanged", "rows"), lambda r: r[1:]), (V.z1, ("unchanged", "before_commit"), "main")])
def test_a_measurement_that_misses_its_limit_fails(engine, check, path, value):
    assert check(_set(engine, path, value))[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.p1, ("ids", "UX-HB1"), []), (V.p1, ("ids", "UX-HB3"), [{"name": "n", "ok": False}]), (V.p1, ("features", V.UI_FEATURES[0]), None), (V.p1, ("console_errors",), 1), (V.p1, ("stray_words",), None),
    (V.p2, ("page_switch", V.NEW_TABS[0], "first_ms"), 151.0), (V.p2, ("page_switch", V.NEW_TABS[1], "later_ms"), [30.0]), (V.p2, ("while_running", "switch_ms"), [151.0] * 5),
    (V.p3, ("contrast", "dark", "worst_text"), 4.4), (V.p3, ("contrast", "light", "worst_line"), 2.9), (V.p3, ("contrast", "light", "samples"), 29), (V.p3, ("contrast", "hc-dark", "tabs"), []),
    (V.p4, ("keyboard", "tabs", V.NEW_TABS[0], "reached"), 8), (V.p5, ("windows", V.WINDOWS[0], V.NEW_TABS[0], "sideways_px"), 1), (V.p5, ("windows", V.WINDOWS[2], V.NEW_TABS[1], "cut_off"), ["x"])])
def test_a_page_run_that_misses_its_limit_fails(page, check, path, value):
    assert check(_set(page, path, value))[0] is not True


def test_repository_checks_refuse_an_empty_repository(tmp_path):
    for d in ("docs/adr", "engine/rocketstudio"):
        (tmp_path / d).mkdir(parents=True)
    for f in ("PLAN.md", "UI_SPEC.md", "NOTICE.md", "docs/licences.md", "engine/requirements.txt"):
        (tmp_path / f).write_text("nothing\n", encoding="utf-8")
    assert V.k1(tmp_path)[0] is not True and V.q1(tmp_path)[0] is not True


@pytest.mark.parametrize("bad", ["import urllib.request\n", "from socket import socket\n", "import serial.rfc2217\n", "from serial import rfc2217\n", "import serial\np = serial.serial_for_url('x')\n", "from serial import serial_for_url\nserial_for_url('x')\n"])
def test_a_network_module_and_an_address_are_found(tmp_path, bad):
    for rel in V.NEW_CODE:
        f = tmp_path / "engine" / "rocketstudio" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("import math\nimport serial\n", encoding="utf-8")
    for rel in V.NEW_JS:
        f = tmp_path / "app" / "ui" / "shell" / "js" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("export const a = 1;\n", encoding="utf-8")
    assert V.k1(tmp_path)[0] is True
    (tmp_path / "engine" / "rocketstudio" / V.NEW_CODE[0]).write_text(bad, encoding="utf-8")
    assert V.k1(tmp_path)[0] is not True
    (tmp_path / "engine" / "rocketstudio" / V.NEW_CODE[0]).write_text("import math\n", encoding="utf-8")
    (tmp_path / "app" / "ui" / "shell" / "js" / V.NEW_JS[0]).write_text("fetch('https://example.org/x')\n", encoding="utf-8")
    assert V.k1(tmp_path)[0] is not True


def test_no_results_at_all_fail_every_measured_check():
    for label, fn in V.checks(None, None, None, None, None):
        if label[0] in "CJENFSAZP" or label.startswith("H1"):
            assert fn()[0] is not True, label
