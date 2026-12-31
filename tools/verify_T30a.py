"""verify_T30a: the flight computer test bench (PLAN 11 T30a "Checks first"; PLAN 8.22; ADR-035).

Run with the engine venv's Python (tools/verify_T30a.ps1). Reads what tools/run_T30a.py measured (results/T30a/engine.json, capture.json), the sizes of the Windows build (results/T30a/sizes.json) and the page
run tools/t30a/e2e_T30a.cjs (results/T30a/ui.json); runs the repository checks and the unit tests itself. Results measured in the cloud or on GitHub's own Windows machines count, as for T24 to
T30; the last line names the sources used.

The measurements give plain numbers; the limits stand here. Every threshold was written in the commit "T30a: checks", before the engine code (ADR-035). Never loosened (PLAN 11.0 rule 4).

Checks
  C1  sample counts: every sample of the trace sent once and in order, text and MAVLink, three projects, read by receivers that share no code with the app
  C2  values: what the receivers read equals the trace, to the last printed digit (text) or to 32-bit precision (MAVLink)
  J1  timing in loop-back: arrival after each line's moment, at 100 and 200 lines per second; no drift
  J2  the same stream over a virtual serial port pair, through the operating system's port
  E1  events injected at known samples land on the time axis within one sample period, by each way back
  E2  nine cases with known verdicts
  E3  the practice computer finds drogue and main of three example flights by itself, in both formats
  N1  sockets: no new listening port and no connection to another machine before, during and after a test
  N2  capture: a run of the app with the bench sends no packet off the machine
  F1  refused: names that are no port's name, a stream the line cannot carry, a real port without the word that nothing can fire
  S1  sizes of the Windows build (PLAN 8.14); pySerial the only new package, without its network modules; the bench runs in the packaged program
  A1  every route in API_FEATURES answered as it should
  Z1  projects from before T30a: saved bytes and input hashes equal the code before T30a, bit for bit
  P1  page run: every T30a ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests; no bare "null" on a page
  P2  page switch < PAGE_SWITCH_MS on both tabs, first and later visits, also while a test runs
  P3  contrast as T18 in four themes on both tabs
  P4  keyboard: every control of both tabs reached by Tab
  P5  the smallest and the largest window of the plan: nothing cut off, no sideways scrolling
  K1  no network module in the new engine code, serial_for_url not called; the page code names no address
  Q1  PLAN rows frozen at T30a, RQ22 answered; ADR-035; UI_SPEC rows; docs/flight_computer_bench.md; the licence of pySerial; no product name in results/T30a
  U1  T30a unit tests: 0 failed, 0 skipped
  H1  results current: the code hash in results/T30a/metrics.json equals the hash of the code now

Prints one line per check and "verify_T30a: PASS" only if all pass.
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T30a"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from verify_T28 import _fail, _le, _num, _true, pytest_summary  # noqa: E402

# ---- thresholds (written in "T30a: checks", before the engine code; ADR-035; never loosened, PLAN 11.0 rule 4)
FORMATS = ("text", "mavlink")
SENSORS = ("accelerometer", "gyroscope", "barometer", "gnss")
STREAM_PROJECTS = ("l1-generic-h", "l2-generic-j", "knsb-dual-deploy")
# the receivers that must have read a stream; "own" is tools/t30a/receivers.py, "compiled" the example of the Format tab built with a C++ compiler
RECEIVERS = {"text": ("own", "compiled"), "mavlink": ("pymavlink",)}
LAST_DIGIT = 0.5 + 1e-6                            # units of the last printed digit
# J1, J2
RATES = (100.0, 200.0)
SECONDS_MIN = 20.0
LATE_99_MS, DRIFT_MS = 2.0, 1.0
SERIAL_99_MS = 5.0                                  # after the line's own time on the wire
PORT_PAIRS = ("pty", "com0com")
# E1, E2, E3
WAYS = ("text", "text with the board's time", "pin", "actuator", "status text")
INJECTED_MIN = 40
VERDICTS = {"on time": "on_time", "early": "early", "late": "late", "missing": "missing", "must not come, came": "unexpected", "must not come, did not come": "as_wanted", "repeated": "on_time",
            "event no longer in the flight": "no_event", "nothing came back": "missing"}
PRACTICE_PROJECTS = ("l2-generic-j", "l3-generic-m", "knsb-dual-deploy")
PRACTICE_EVENTS = ("drogue", "main")
TOLERANCE_S = 1.0                                   # the tolerance a new rule starts with
# F1
BAD_NAMES = ("socket://127.0.0.1:4000", "rfc2217://host:23", "loop://", "spy://COM3", "hwgrep://USB", "\\\\host\\pipe\\x", "\\\\.\\PhysicalDrive0", "/dev/sda", "/dev/tty/../sda", "C:\\file.txt", "COM", "COM0x3", "")
# S1 (PLAN 8.14)
SIDECAR_MB, INSTALLER_MB = 700.0, 300.0
NEW_PACKAGES = ["pyserial"]
API_FEATURES = ("state", "no_flight_said", "needs_6dof_said", "inputs_one_undo_step", "bad_inputs_refused", "port_list", "preview", "practice_run", "perfect_run", "wire_run", "live_since", "cancel", "one_at_a_time",
                "real_port_needs_the_word", "port_names_refused", "overfull_refused", "keep_and_undo", "kept_test_outdated", "csv", "log_file", "agent_cannot_reach_it", "saved_and_opened_again", "example_receiver")
OLD_EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model", "hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated",
                "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")
# the page
T30A_IDS = ("UX-HB1", "UX-HB2", "UX-HB3", "UX-HB4", "FLT-25")
NEW_TABS = ("bench/Test", "bench/Format")
WINDOWS = ("1280x720", "1536x864", "1920x1080")
THEMES = ("dark", "light", "hc-dark", "hc-light")
UI_FEATURES = ("no_flight_said", "needs_6dof_said", "connection_choice", "loopback_players", "port_list", "no_port_said", "port_settings", "word_needed", "format_choice", "columns_table", "column_unit_and_digits",
               "column_add_move_remove", "separator_and_check", "preview_lines", "line_load", "overfull_said", "wrong_entry_said", "pad_time", "wait_and_send_first", "stop_choice", "rules_table", "rule_ways",
               "rule_tolerance", "sensors_open", "run_progress", "timeline_bar", "events_land", "log_lines", "counts_and_timing", "cancel", "verdict_table", "missing_said", "late_said", "wire_said", "open_loop_said",
               "keep_test", "kept_table", "undo", "outdated_said", "csv", "log_file", "format_document", "example_receiver", "units", "badge", "hidden_in_simple_mode", "rest_usable_during_a_test")
PAGE_SWITCH_MS, LATER_VISITS_MIN = 150.0, 5
TEXT_CONTRAST, LINE_CONTRAST, CONTRAST_SAMPLES_MIN = 4.5, 3.0, 30
# repository
UNIT_FILES_MIN = 5
PLAN_ROWS = ("Sensor stream (FLT-25)", "Timing in loop-back", "Serial port", "Events back (FLT-25)", "No network (FLT-25)", "Pages (UX-HB1 to UX-HB4)")
NEW_CODE = ("bench/__init__.py", "bench/settings.py", "bench/trace.py", "bench/text.py", "bench/mavlink.py", "bench/ports.py", "bench/players.py", "bench/runner.py", "bench/compare.py", "bench/example.py", "api/t30a.py")
NEW_JS = ("pages/bench.js", "pages/bench_parts.js")
NET_MODULES = ("socket", "http", "urllib", "ssl", "requests", "ftplib", "smtplib", "asyncio", "socketserver", "serial.rfc2217", "serial.urlhandler", "multiprocessing")
SOURCES = ("cloud", "github-windows", "laptop")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
SIZE_SOURCES = ("github-windows", "laptop")
RUN_HINT = "tools/run_T30a.py"


def need(eng, part: str):
    if not eng:
        return None, f"results/T30a/engine.json not measured yet ({RUN_HINT} engine)"
    if eng.get("source") not in SOURCES:
        return None, f"engine.json from {eng.get('source')!r}, not one of {', '.join(SOURCES)}"
    p = eng.get(part)
    if not p:
        return None, f"part {part} not measured yet"
    if p.get("error"):
        return None, f"part {part} failed: {p['error']}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, "results/T30a/ui.json not measured yet (tools/t30a/e2e_T30a.cjs)"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    return ui, ""


# ----------------------------------------------------------------------------- the stream

def c1(eng):
    p, why = need(eng, "stream")
    if p is None:
        return False, why
    rows, probs, n = p.get("rows") or [], [], 0
    for project in STREAM_PROJECTS:
        for fmt in FORMATS:
            for receiver in RECEIVERS[fmt]:
                if not any(r.get("project") == project and r.get("format") == fmt and r.get("receiver") == receiver for r in rows):
                    probs.append(f"{project}, {fmt}: not read by {receiver}")
    for r in rows:
        name = f"{r.get('project')}, {r.get('format')}, {r.get('receiver')}"
        t = r.get("lines_of_the_trace")
        if not _num(t) >= 100 or any(r.get(k) != t for k in ("sent", "received")):
            probs.append(f"{name}: {t} lines in the trace, {r.get('sent')} sent, {r.get('received')} received")
        if r.get("twice") != 0 or r.get("out_of_order") != 0 or r.get("not_readable") != 0:
            probs.append(f"{name}: {r.get('twice')} twice, {r.get('out_of_order')} out of order, {r.get('not_readable')} not readable")
        for s in SENSORS:
            a = (r.get("samples") or {}).get(s) or {}
            if not _num(a.get("trace")) >= 5 or a.get("read") != a.get("trace"):
                probs.append(f"{name}, {s}: {a.get('trace')} samples in the trace, {a.get('read')} read as new")
            else:
                n += a["read"]
    return _fail(probs) if probs else (True, f"{len(rows)} streams: {n} samples sent once and in order, none missing, none twice")


def c2(eng):
    p, why = need(eng, "stream")
    if p is None:
        return False, why
    probs, worst, n = [], 0.0, 0
    for r in p.get("rows") or []:
        name = f"{r.get('project')}, {r.get('format')}, {r.get('receiver')}"
        if not _num(r.get("values")) >= 1000:
            probs.append(f"{name}: {r.get('values')} values compared (>= 1000)")
        elif r.get("format") == "text":
            if not _le(r.get("worst_last_digits"), LAST_DIGIT):
                probs.append(f"{name}: {r.get('worst_last_digits')} units of the last digit ({r.get('worst_at')})")
            else:
                worst = max(worst, _num(r["worst_last_digits"]))
        elif r.get("not_equal_32_bit") != 0:
            probs.append(f"{name}: {r.get('not_equal_32_bit')} values differ in 32-bit precision ({r.get('worst_at')})")
        n += r.get("values") or 0
    if not p.get("rows"):
        probs.append("no stream")
    return _fail(probs) if probs else (True, f"{n} values read back: text within {worst:.2f} of the last digit, MAVLink equal in 32 bits")


def _timing(rows, limit_99: float, name: str) -> tuple[list, list]:
    probs, text = [], []
    for r in rows:
        at = f"{name} {r.get('rate_hz')} Hz {r.get('format')}"
        period = 1000.0 / _num(r.get("rate_hz")) if _num(r.get("rate_hz")) > 0 else math.nan
        if not _num(r.get("seconds")) >= SECONDS_MIN or not _num(r.get("lines")) >= 0.99 * SECONDS_MIN * _num(r.get("rate_hz")):
            probs.append(f"{at}: {r.get('lines')} lines in {r.get('seconds')} s (>= {SECONDS_MIN:g} s)")
        elif not _le(r.get("late_99_ms"), limit_99) or not _le(r.get("late_999_ms"), period):
            probs.append(f"{at}: {r.get('late_99_ms')} ms for 99 % (<= {limit_99:g}), {r.get('late_999_ms')} ms for 99.9 % (<= {period:g})")
        elif not _num(r.get("drift_ms")) <= DRIFT_MS:
            probs.append(f"{at}: the last tenth {r.get('drift_ms')} ms later than the first (<= {DRIFT_MS:g})")
        else:
            text.append(f"{at} {_num(r['late_99_ms']):.2f} / {_num(r['late_999_ms']):.2f} / {_num(r.get('late_max_ms')):.2f} ms")
    return probs, text


def j1(eng):
    p, why = need(eng, "timing")
    if p is None:
        return False, why
    rows = p.get("rows") or []
    probs, text = _timing(rows, LATE_99_MS, "loop-back")
    probs += [f"{f} at {hz:g} Hz not measured" for f in FORMATS for hz in RATES if not any(r.get("format") == f and r.get("rate_hz") == hz for r in rows)]
    return _fail(probs) if probs else (True, "; ".join(text) + " (99 % / 99.9 % / largest)")


def j2(eng):
    p, why = need(eng, "serial")
    if p is None:
        return False, why
    rows = p.get("rows") or []
    probs, text = _timing(rows, SERIAL_99_MS, "port")
    if p.get("pair") not in PORT_PAIRS:
        probs.append(f"port pair {p.get('pair')!r}, not one of {', '.join(PORT_PAIRS)}")
    probs += [f"{f}: not sent over a port" for f in FORMATS if not any(r.get("format") == f for r in rows)]
    for r in rows:
        if not _num(r.get("lines")) > 0 or r.get("received") != r.get("lines") or r.get("wrong_lines") != 0:
            probs.append(f"{r.get('format')}: {r.get('lines')} lines sent, {r.get('received')} received, {r.get('wrong_lines')} not as sent")
    return _fail(probs) if probs else (True, f"{p['pair']}: " + "; ".join(text) + f" (99 % <= {SERIAL_99_MS:g} ms after the line's own time); every line as sent")


# ----------------------------------------------------------------------------- events

def e1(eng):
    p, why = need(eng, "injected")
    if p is None:
        return False, why
    rows, probs, text = {r.get("way"): r for r in p.get("rows") or []}, [], []
    for way in WAYS:
        r = rows.get(way) or {}
        d, period = [_num(x) for x in r.get("landed_minus_sample_ms") or []], _num(r.get("period_ms"))
        if len(d) < INJECTED_MIN or r.get("injected") != len(d):
            probs.append(f"{way}: {r.get('injected')} injected, {len(d)} landed (>= {INJECTED_MIN})")
        elif not all(abs(x) <= period for x in d):
            probs.append(f"{way}: {max(d, key=abs)} ms from its sample (<= {period:g})")
        else:
            text.append(f"{way} {max(abs(x) for x in d):.2f} ms")
    return _fail(probs) if probs else (True, "largest distance from the sample: " + ", ".join(text) + f" (<= one sample period, {_num(rows[WAYS[0]]['period_ms']):g} ms)")


def e2(eng):
    p, why = need(eng, "verdicts")
    if p is None:
        return False, why
    got = p.get("got") or {}
    probs = [f"{k}: {got.get(k)!r}, not {v!r}" for k, v in VERDICTS.items() if got.get(k) != v]
    if p.get("repeats_counted") != p.get("repeats_sent") or not _num(p.get("repeats_sent")) > 0:
        probs.append(f"repeats: {p.get('repeats_counted')} counted of {p.get('repeats_sent')}")
    return _fail(probs) if probs else (True, f"{len(VERDICTS)} cases as they should be")


def e3(eng):
    p, why = need(eng, "practice")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    for project in PRACTICE_PROJECTS:
        for fmt in FORMATS:
            r = next((r for r in rows if r.get("project") == project and r.get("format") == fmt), None)
            for ev in PRACTICE_EVENTS:
                e = ((r or {}).get("events") or {}).get(ev) or {}
                d = _num(e.get("found_s")) - _num(e.get("planned_s"))
                if e.get("verdict") != "on_time" or not _le(d, TOLERANCE_S):
                    probs.append(f"{project}, {fmt}, {ev}: {e.get('verdict')} {e.get('found_s')} s, planned {e.get('planned_s')} s")
                else:
                    worst = max(worst, abs(d))
    return _fail(probs) if probs else (True, f"{len(PRACTICE_PROJECTS)} flights in {len(FORMATS)} formats: drogue and main found, at most {worst:.2f} s from the plan (<= {TOLERANCE_S:g})")


# ----------------------------------------------------------------------------- no network, refusals, build

def n1(eng):
    p, why = need(eng, "sockets")
    if p is None:
        return False, why
    probs = []
    if not p.get("listening_before") or p.get("listening_during") != p.get("listening_before") or p.get("listening_after") != p.get("listening_before"):
        probs.append(f"listening before {p.get('listening_before')}, during {p.get('listening_during')}, after {p.get('listening_after')}")
    if p.get("to_other_machines") != []:
        probs.append(f"connections to {p.get('to_other_machines')}")
    if p.get("bench_process_sockets") != 0 or p.get("udp") != 0:
        probs.append(f"{p.get('bench_process_sockets')} sockets of the bench's process, {p.get('udp')} UDP sockets")
    if not _num(p.get("looks")) >= 50 or p.get("bench_process_seen") is not True:
        probs.append(f"{p.get('looks')} looks (>= 50), the bench's process {'seen' if p.get('bench_process_seen') else 'not seen'}")
    if p.get("control_seen") is not True:
        probs.append("a socket opened on purpose was not seen")
    return _fail(probs) if probs else (True, f"{p['looks']} looks during a test: the app's {len(p['listening_before'])} listening port as before, none of the bench's process, 0 connections to other machines")


def n2(cap):
    if not cap:
        return False, f"results/T30a/capture.json not measured yet ({RUN_HINT} capture)"
    if cap.get("source") not in SOURCES:
        return False, f"capture.json from {cap.get('source')!r}, not one of {', '.join(SOURCES)}"
    if cap.get("error"):
        return False, str(cap["error"])[:300]
    probs = _true(cap, ("control_packet_seen",), "capture")
    b = cap.get("bench") or {}
    if b.get("state") != "finished" or not _num(b.get("lines")) >= 500:
        probs.append(f"the bench did not run in the capture: {str(b)[:120]}")
    if cap.get("packets_off_machine") != 0:
        probs.append(f"{cap.get('packets_off_machine')} packets off the machine: {str(cap.get('first'))[:200]}")
    if cap.get("tour_errors"):
        probs.append(f"tour errors {str(cap['tour_errors'])[:200]}")
    return _fail(probs) if probs else (True, f"0 packets off the machine while the bench sent {b['lines']} lines ({cap['source']}); the control was seen")


def f1(eng):
    p, why = need(eng, "refusals")
    if p is None:
        return False, why
    names = p.get("names") or {}
    probs = [f"{n!r}: {names.get(n)}" for n in BAD_NAMES if names.get(n) != "BAD_PORT"]
    if p.get("overfull") != "LINE_FULL" or not _num(p.get("overfull_load_percent")) > 100:
        probs.append(f"a stream of {p.get('overfull_load_percent')} % of the line: {p.get('overfull')}")
    if p.get("without_the_word") != "NOT_CONFIRMED" or p.get("port_opened_without_the_word") is not False:
        probs.append(f"a real port without the word: {p.get('without_the_word')}, opened {p.get('port_opened_without_the_word')}")
    return _fail(probs) if probs else (True, f"{len(BAD_NAMES)} names that are no port's refused; {_num(p['overfull_load_percent']):.0f} % of the line refused; no port opened without the word")


def s1(sz):
    if not sz:
        return False, f"results/T30a/sizes.json not measured yet (the Windows build; {RUN_HINT} sizes)"
    if sz.get("source") not in SIZE_SOURCES:
        return False, f"sizes.json from {sz.get('source')!r}, not one of {', '.join(SIZE_SOURCES)}"
    side, inst, probs = _num(sz.get("sidecar_bytes")) / 1e6, _num(sz.get("installer_bytes")) / 1e6, []
    if not 0 < side <= SIDECAR_MB or not 0 < inst <= INSTALLER_MB:
        probs.append(f"sidecar {side:.0f} MB (<= {SIDECAR_MB:g}), installer {inst:.0f} MB (<= {INSTALLER_MB:g})")
    if sz.get("added") != NEW_PACKAGES or sz.get("gone") != []:
        probs.append(f"packages added {sz.get('added')}, gone {sz.get('gone')}")
    if sz.get("serial_network_modules") != []:
        probs.append(f"pySerial's network modules in the build: {sz.get('serial_network_modules')}")
    probs += _true(sz, ("bench_in_build", "ports_listed_in_build"), "build")
    return _fail(probs) if probs else (True, f"sidecar {side:.0f} MB (<= {SIDECAR_MB:g}), installer {inst:.0f} MB (<= {INSTALLER_MB:g}), one new package, a test in the packaged program ({sz['source']})")


def a1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    probs = _true(p, API_FEATURES, "api")
    return _fail(probs) if probs else (True, f"{len(API_FEATURES)} features answered as they should")


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    for c in OLD_EXAMPLES:
        probs += [f"{c} {k}: not compared" for k in ("input_hash", "file") if not any(r.get("case") == c and r.get("what") == k for r in rows)]
    if not any(r.get("what") == "sensor file" for r in rows):
        probs.append("FLT-21's sensor file not compared")
    probs += [f"{r.get('case')} {r.get('what')}: differs" for r in rows if not r.get("before") or r.get("before") != r.get("now")]
    return _fail(probs) if probs else (True, f"{len(OLD_EXAMPLES)} projects and the sensor file, {len(rows)} digests equal {p['before_commit'][:7]}")


# ----------------------------------------------------------------------------- the page run

def p1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, cov, feat = [], u.get("ids") or {}, u.get("features") or {}
    for i in T30A_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    probs += [f"feature {f}: {feat.get(f)}" for f in UI_FEATURES if feat.get(f) is not True]
    probs += [f"{u.get(k)} {k.replace('_', ' ')}" for k in ("console_errors", "external_requests", "stray_words") if u.get(k) != 0]
    return _fail(probs) if probs else (True, f"{len(T30A_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests")


def p2(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw, probs, worst = u.get("page_switch") or {}, [], 0.0
    for key in NEW_TABS:
        r = sw.get(key) or {}
        times = [_num(r.get("first_ms")), *(_num(x) for x in r.get("later_ms") or [])]
        if len(times) < LATER_VISITS_MIN + 1:
            probs.append(f"{key}: {len(times) - 1} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in times):
            probs.append(f"{key}: {[round(x, 1) for x in times]} ms (< {PAGE_SWITCH_MS:g})")
        else:
            worst = max(worst, *times)
    run = [_num(x) for x in (u.get("while_running") or {}).get("switch_ms") or []]
    if len(run) < LATER_VISITS_MIN or not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in run):
        probs.append(f"while a test runs: {[round(x, 1) for x in run]} ms ({LATER_VISITS_MIN} visits < {PAGE_SWITCH_MS:g})")
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms; during a test {max(run):.1f} ms (< {PAGE_SWITCH_MS:g})")


def p3(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, c = [], u.get("contrast") or {}
    for th in THEMES:
        t = c.get(th) or {}
        if not _num(t.get("samples")) >= CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {t.get('samples')} samples (>= {CONTRAST_SAMPLES_MIN})")
        if not _num(t.get("worst_text")) >= TEXT_CONTRAST:
            probs.append(f"{th}: text {t.get('worst_text')} ({t.get('worst_text_where')}) (>= {TEXT_CONTRAST})")
        if not _num(t.get("worst_line")) >= LINE_CONTRAST:
            probs.append(f"{th}: lines {t.get('worst_line')} ({t.get('worst_line_where')}) (>= {LINE_CONTRAST})")
        if missing := set(NEW_TABS) - set(t.get("tabs") or []):
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    return _fail(probs) if probs else (True, f"{len(THEMES)} themes on {len(NEW_TABS)} tabs: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}")


def p4(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, tabs = [], (u.get("keyboard") or {}).get("tabs") or {}
    for key in NEW_TABS:
        r = tabs.get(key) or {}
        if not (_num(r.get("focusable")) > 0 and r.get("reached") == r.get("focusable")):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs: every control reached by Tab")


def p5(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, w = [], u.get("windows") or {}
    for size in WINDOWS:
        for key in NEW_TABS:
            r = (w.get(size) or {}).get(key)
            if not r:
                probs.append(f"{size} {key}: not looked at")
            elif r.get("sideways_px") != 0 or r.get("cut_off") != []:
                probs.append(f"{size} {key}: {r.get('sideways_px')} px sideways, cut off {str(r.get('cut_off'))[:100]}")
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs in {len(WINDOWS)} window sizes: nothing cut off")


# ----------------------------------------------------------------------------- repository checks

def _imports(tree) -> list[str]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out += [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
    return out


def k1(root: Path = ROOT):
    probs, pkg, js = [], root / "engine" / "rocketstudio", root / "app" / "ui" / "shell" / "js"
    for rel in NEW_CODE:
        f = pkg / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"))
        probs += [f"{rel} imports {nm}" for nm in _imports(tree) if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES)]
        probs += [f"{rel} uses {n}" for n in {getattr(x, "attr", None) or getattr(x, "id", None) for x in ast.walk(tree)} & {"serial_for_url", "__import__", "import_module"}]
    for rel in NEW_JS:
        f = js / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        probs += [f"{rel} names {m}" for m in re.findall(r"https?://[^\s\"'`)]+", f.read_text(encoding="utf-8")) if not m.startswith("http://www.w3.org/")]
    return _fail(probs) if probs else (True, f"{len(NEW_CODE)} engine files open no connection; {len(NEW_JS)} page files name no address")


def q1(root: Path = ROOT):
    probs = []
    plan, spec = ((root / f).read_text(encoding="utf-8") for f in ("PLAN.md", "UI_SPEC.md"))
    for row in PLAN_ROWS:
        if "frozen at T30a" not in next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), ""):
            probs.append(f"PLAN row '{row}' is not frozen at T30a")
    if "RQ22 is answered" not in plan:
        probs.append("PLAN does not say that RQ22 is answered")
    probs += [f"UI_SPEC has no change row for {i}" for i in T30A_IDS[:4] if not any(i in ln and "T30a" in ln for ln in spec.splitlines() if ln.startswith("|"))]
    if not list((root / "docs" / "adr").glob("ADR-035*.md")):
        probs.append("ADR-035 missing")
    if not (root / "docs" / "flight_computer_bench.md").is_file():
        probs.append("docs/flight_computer_bench.md missing")
    for f in ("NOTICE.md", "docs/licences.md", "engine/requirements.txt"):
        if "pyserial" not in (root / f).read_text(encoding="utf-8").lower():
            probs.append(f"{f} does not name pySerial")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T30a"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    return _fail(probs) if probs else (True, f"{len(PLAN_ROWS)} PLAN rows frozen at T30a, RQ22 answered; 4 UI_SPEC rows; ADR-035; the format's document; pySerial's licence")


def u1():
    tests = sorted(str(p) for p in (ROOT / "engine" / "tests" / "unit").glob("test_t30a_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T30a test files (>= {UNIT_FILES_MIN})"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t30a" / "test_verify_T30a.py")],
                       capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")), cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t30a.txt").write_text((p.stdout + p.stderr).replace(str(Path.home()), "~"), encoding="utf-8")
    tail = pytest_summary(p.stdout)
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h1(m):
    if not m:
        return False, f"results/T30a/metrics.json missing ({RUN_HINT} report)"
    from run_T30a import code_hash
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, cap, sz, ui, m):
    return [
        ("C1 sample counts against the trace (FLT-25)", lambda: c1(eng)),
        ("C2 values against the trace (FLT-25)", lambda: c2(eng)),
        ("J1 timing in loop-back", lambda: j1(eng)),
        ("J2 over a virtual serial port pair", lambda: j2(eng)),
        ("E1 injected events within one sample period", lambda: e1(eng)),
        ("E2 verdicts", lambda: e2(eng)),
        ("E3 the practice computer", lambda: e3(eng)),
        ("N1 no new listening port", lambda: n1(eng)),
        ("N2 capture with the bench", lambda: n2(cap)),
        ("F1 refused ports and streams", lambda: f1(eng)),
        ("S1 sizes of the build (PLAN 8.14)", lambda: s1(sz)),
        ("A1 API", lambda: a1(eng)),
        ("Z1 projects as before T30a, bit for bit", lambda: z1(eng)),
        ("P1 page run: IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard", lambda: p4(ui)),
        ("P5 window sizes", lambda: p5(ui)),
        ("K1 nothing reaches out", k1),
        ("Q1 frozen rows, RQ22, ADR-035, licence", q1),
        ("U1 T30a unit tests", u1),
        ("H1 results current", lambda: h1(m)),
    ]


def load(name: str):
    try:
        return json.loads((OUT / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main() -> int:
    eng, cap, sz, ui, m = (load(f"{n}.json") for n in ("engine", "capture", "sizes", "ui", "metrics"))
    failed = 0
    for label, fn in checks(eng, cap, sz, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        failed += ok is not True
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T30a: FAIL ({failed} failed)" if failed else f"verify_T30a: PASS (engine: {eng['source']}, capture: {cap['source']}, build: {sz['source']}, page: {ui['source']})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
