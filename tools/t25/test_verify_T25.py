"""Negative and positive tests of verify_T25 (T25 "Checks first"): every measured check passes data that meets its threshold, refuses data that
misses it by a little, refuses a missing part and a source nobody named, and an open check is never called a pass. Made-up inputs only."""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))

import verify_T25 as V  # noqa: E402


def yes(*keys) -> dict:
    return {k: True for k in keys}


def good_eng() -> dict:
    return {
        "source": "cloud",
        "plugin_trust": {**yes("off_by_default", "trusted_runs", "trust_survives_restart"),
                         "refused": {k: {"refused": True, "code": "X", "ran": False} for k in V.TRUST_REFUSED}},
        "plugin_guard": {"kinds": {k: {"failed": True, "logged": True} for k in V.GUARD_KINDS}, "packets": 0, "capture_sees_a_control_packet": True,
                         "own_folder_written": True},
        "plugin_limit": {"rows": [{"id": k, "code": "PLUGIN_TIMEOUT", "names_plugin": True, "limit_s": 1.0, "stopped_after_s": 1.5, "pings": 5,
                                   "slowest_answer_ms": 20.0} for k in V.LOOPS], "next_flight_equal": True},
        "plugin_parity": {"rows": [{"law": k, "summary_rel": 1e-12, "series_rel": 0.0, "deployment_rel": 0.0, "numbers": 25, "max_deployment": 0.4}
                                   for k in V.LAWS]},
        "plugin_marks": {"reports": [{"kind": k, **yes("pdf_first_page", "pdf_every_page", "html")} for k in V.MARKED],
                         **yes("cards", "badge", "csv_export", "monte_carlo_refused", "clean_flight_unmarked", "project_reopened_still_marked")},
        "plugin_hooks": {"rows": [{"hook": h, **yes("example", "documented", "flown", "effect_as_described")} for h in V.HOOKS], "undocumented_hooks": []},
        "mcp_access": {**yes("off_by_default", "loopback_only", "stops_with_the_switch", "current_protocol", "older_protocol"),
                       "refused": {k: {"refused": True, "tool_ran": False} for k in V.MCP_REFUSED}, "listening": ["127.0.0.1:50123"]},
        "mcp_writes": {"rows": [{"tool": t, **yes("asked", "refused_changes_nothing", "unanswered_changes_nothing", "allowed_does_it", "question_names_it")}
                                for t in V.MCP_WRITES], "write_tools_without_a_question": []},
        "mcp_same": {"rows": [{"example": "a", "numbers": 300, "different": 0}], "formulation_fields": [], "planted_formulation_found": True},
        "irec": {"rows": [{"rule": k, "failing_flagged": True, "passing_passes": True, "near_miss": True} for k in V.IREC_RULES],
                 "source": {"edition": "IREC 2027 guide", "date": "2026-10-15", "url": "https://example.org/x.pdf"},
                 **yes("edited_limit_used", "check_current_rules_shown")},
        "static_csv": {"rows": [{"id": "a", "header": V.CSV_HEADER, "samples": 50, "samples_in": 50, "time_rel": 0.0, "pressure_rel": 0.0, "thrust_rel": 0.0}]},
        "packs": {"rows": [{"pack": k, "example": "a", "unaccounted": [], "missing_without_link": [], "contents_wrong": 0, "contents_lines": 5,
                            "page_numbers_right": True} for k in ("l1", "l2", "l3", "competition")], **yes("template_edit_kept", "template_text_in_pdf")},
        "fmea": {"rows": [{"example": c, "not_seeded": [], "rpn_wrong": 0, "modes": 12} for c in V.EXAMPLES],
                 **yes("note_printed", "edits_kept", "planted_warning_seeds_a_row")},
        "autosave": {"interval_s": 60.0, "edits": 8, "oldest_lost_edit_s": 40.0,
                     **yes("killed_hard", "offered", "recovered_equals_autosave", "file_untouched", "none_after_clean_exit", "none_after_save", "discard_removes",
                           "damaged_copy_skipped", "other_window_not_offered")},
        "html": {"rows": [{"kind": k, "files": 1, "addresses": [], "scripts": 0, "policy": True, "numbers": 50, "numbers_missing": 0, "mb": 0.4}
                          for k in V.REPORT_KINDS], "hostile_text_escaped": True},
        "full_review": {"rows": [{"example": c, "modules_without_section": [], "solved_modules": 7, "numbers": 300, "numbers_not_on_page": 0,
                                  **yes("title_block", "page_numbers", "input_sources", "assumptions")} for c in V.EXAMPLES]},
        "settings": {"settings": V.SETTINGS_MIN, "different": [], "not_changed_before": [], "never_imported": yes(*V.NEVER_IMPORTED),
                     "refused": {k: {"refused": True, "changed": False} for k in V.SETTINGS_FILES_REFUSED}},
        "defaults": {"rows": [{"setting": s, **yes("in_new_project", "old_project_unchanged")} for s in
                              ("thermo_model", "flight_tolerance", "flight_time_step", "mc_runs", "mc_seed", "launch_site", "atmosphere", "report")]},
        "batch": {"rows": [{"row": i, "equal": True, "numbers": 5} for i in range(V.BATCH_ROWS_MIN)],
                  **yes("failing_row_reported", "rows_after_it_run", "units_in_header", "unknown_column_refused", "same_order", "project_unchanged")},
        "notebook": {"notebooks": [{"name": f"n{i}", "ran": True, "cells": 5} for i in range(V.NOTEBOOKS_MIN)], "table_values": 1000,
                     "table_values_different": 0},
        "search": {"counts": {k: 5 for k in V.SEARCH_KINDS}, "not_found": [], "tried": 30, "features_not_listed": []},
        "unchanged": {"before_commit": "0" * 40, "rows": [{"case": c, "what": k, "before": "a", "now": "a"} for c in V.EXAMPLES
                                                          for k in ("file", "input_hashes", "flight")]},
        "api": yes(*V.API_FEATURES),
    }


def good_cap() -> dict:
    return {"source": "cloud", **yes("control_packet_seen", "plugin_tried_to_connect", "mcp_server_on"), "packets_off_machine": 0,
            "pages": V.CAPTURE_PAGES_MIN, "packets_seen": 1000}


def good_ui() -> dict:
    return {
        "source": "chrome-cloud", "ids": {i: [{"name": "x", "ok": True}] for i in V.T25_IDS}, "features": yes(*V.UI_FEATURES),
        "console_errors": 0, "external_requests": 0, "stray_words": 0,
        "page_switch": {t: {"first_ms": 100.0, "later_ms": [50.0] * V.LATER_VISITS_MIN} for t in V.NEW_TABS},
        "contrast": {th: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS), "accents": {f"a{i}": 4.7 for i in range(5)}}
                     for th in V.THEMES},
        "keyboard": {"tabs": {t: {"focusable": 5, "reached": 5} for t in V.NEW_TABS}, **yes(*V.PALETTE_KEYS)},
    }


PARTS = {"p1": "plugin_trust", "p2": "plugin_guard", "p3": "plugin_limit", "p4": "plugin_parity", "p5": "plugin_marks", "p6": "plugin_hooks",
         "m1": "mcp_access", "m2": "mcp_writes", "m3": "mcp_same", "c1": "irec", "c2": "static_csv", "c3": "packs", "c4": "fmea", "a1": "autosave",
         "r1": "html", "r2": "full_review", "s1": "settings", "s2": "defaults", "b1": "batch", "n1": "notebook", "x1": "search", "z1": "unchanged",
         "a2": "api"}
UI = ("p7", "p8", "p9", "k1")


@pytest.mark.parametrize("name", list(PARTS))
def test_good_engine_numbers_pass(name):
    ok, msg = getattr(V, name)(good_eng())
    assert ok is True, msg


@pytest.mark.parametrize("name", list(PARTS))
def test_missing_failed_or_foreign_numbers_fail(name):
    fn = getattr(V, name)
    assert fn(None)[0] is False
    e = good_eng()
    e["source"] = "somewhere"
    assert fn(e)[0] is False
    for bad in (None, {}, {"error": "crashed"}, {"x": 1}):
        e = good_eng()
        e[PARTS[name]] = bad
        assert fn(e)[0] is False, bad


def _set(doc, path, value):
    cur = doc
    for p in path[:-1]:
        cur = cur[p]
    if value is KeyError:
        del cur[path[-1]]
    else:
        cur[path[-1]] = value


BAD = [
    ("p1", ("plugin_trust", "off_by_default"), False), ("p1", ("plugin_trust", "refused", "changed_byte", "ran"), True),
    ("p1", ("plugin_trust", "refused", "link_outside"), KeyError), ("p1", ("plugin_trust", "refused", "off", "code"), ""),
    ("p2", ("plugin_guard", "packets"), 1), ("p2", ("plugin_guard", "packets"), None), ("p2", ("plugin_guard", "kinds", "dns", "logged"), False),
    ("p2", ("plugin_guard", "capture_sees_a_control_packet"), False),
    ("p3", ("plugin_limit", "rows", 0, "stopped_after_s"), 6.1), ("p3", ("plugin_limit", "rows", 1, "code"), "ENGINE_CRASHED"),
    ("p3", ("plugin_limit", "rows", 0, "stopped_after_s"), 0.5), ("p3", ("plugin_limit", "rows", 2, "slowest_answer_ms"), 251.0),
    ("p3", ("plugin_limit", "rows", 2, "pings"), 0), ("p3", ("plugin_limit", "next_flight_equal"), False),
    ("p4", ("plugin_parity", "rows", 0, "summary_rel"), 1.1e-9), ("p4", ("plugin_parity", "rows", 1, "series_rel"), None),
    ("p4", ("plugin_parity", "rows", 2, "max_deployment"), 0.0), ("p4", ("plugin_parity", "rows", 2, "numbers"), 19),
    ("p5", ("plugin_marks", "reports", 0, "pdf_every_page"), False), ("p5", ("plugin_marks", "badge"), False), ("p5", ("plugin_marks", "clean_flight_unmarked"), False),
    ("p6", ("plugin_hooks", "rows", 0, "example"), False), ("p6", ("plugin_hooks", "undocumented_hooks"), ["x"]),
    ("m1", ("mcp_access", "refused", "foreign_origin", "tool_ran"), True), ("m1", ("mcp_access", "listening"), ["0.0.0.0:5000"]),
    ("m1", ("mcp_access", "listening"), []), ("m1", ("mcp_access", "off_by_default"), False),
    ("m2", ("mcp_writes", "rows", 0, "refused_changes_nothing"), False), ("m2", ("mcp_writes", "write_tools_without_a_question"), ["x"]),
    ("m3", ("mcp_same", "rows", 0, "different"), 1), ("m3", ("mcp_same", "rows", 0, "numbers"), 199), ("m3", ("mcp_same", "formulation_fields"), ["wt_percent"]),
    ("m3", ("mcp_same", "planted_formulation_found"), False), ("m3", ("mcp_same", "rows"), []),
    ("c1", ("irec", "rows", 0, "failing_flagged"), False), ("c1", ("irec", "rows", 3, "passing_passes"), False), ("c1", ("irec", "rows", 3, "near_miss"), False),
    ("c1", ("irec", "source", "date"), "2027"), ("c1", ("irec", "edited_limit_used"), False),
    ("c2", ("static_csv", "rows", 0, "header"), "time,thrust,pressure"), ("c2", ("static_csv", "rows", 0, "samples"), 49),
    ("c2", ("static_csv", "rows", 0, "thrust_rel"), 1.1e-9),
    ("c3", ("packs", "rows", 0, "unaccounted"), ["flight_card"]), ("c3", ("packs", "rows", 0, "contents_wrong"), 1), ("c3", ("packs", "rows"), []),
    ("c3", ("packs", "rows", 2, "missing_without_link"), ["x"]), ("c3", ("packs", "template_edit_kept"), False),
    ("c4", ("fmea", "rows", 0, "not_seeded"), ["stability"]), ("c4", ("fmea", "rows", 0, "rpn_wrong"), 1), ("c4", ("fmea", "note_printed"), False),
    ("a1", ("autosave", "oldest_lost_edit_s"), 60.1), ("a1", ("autosave", "interval_s"), 61.0), ("a1", ("autosave", "offered"), False),
    ("a1", ("autosave", "oldest_lost_edit_s"), None), ("a1", ("autosave", "other_window_not_offered"), False),
    ("r1", ("html", "rows", 0, "addresses"), ["https://x"]), ("r1", ("html", "rows", 0, "scripts"), 1), ("r1", ("html", "rows", 0, "numbers_missing"), 1),
    ("r1", ("html", "rows", 0, "mb"), 10.1), ("r1", ("html", "hostile_text_escaped"), False), ("r1", ("html", "rows", 0, "files"), 2),
    ("r2", ("full_review", "rows", 0, "modules_without_section"), ["hybrid"]), ("r2", ("full_review", "rows", 0, "numbers_not_on_page"), 1),
    ("r2", ("full_review", "rows"), []),
    ("s1", ("settings", "different"), ["zoom"]), ("s1", ("settings", "never_imported", "mcp_on"), False), ("s1", ("settings", "settings"), V.SETTINGS_MIN - 1),
    ("s1", ("settings", "refused", "bad_value", "changed"), True), ("s1", ("settings", "not_changed_before"), ["zoom"]),
    ("s2", ("defaults", "rows", 0, "in_new_project"), False), ("s2", ("defaults", "rows", 0, "old_project_unchanged"), False), ("s2", ("defaults", "rows"), []),
    ("b1", ("batch", "rows", 0, "equal"), False), ("b1", ("batch", "failing_row_reported"), False), ("b1", ("batch", "rows"), []),
    ("n1", ("notebook", "notebooks", 0, "ran"), False), ("n1", ("notebook", "table_values_different"), 1), ("n1", ("notebook", "notebooks"), []),
    ("x1", ("search", "counts", "term"), 0), ("x1", ("search", "not_found"), ["nose cone"]), ("x1", ("search", "tried"), 29),
    ("x1", ("search", "features_not_listed"), ["SH-07"]),
    ("z1", ("unchanged", "rows", 0, "now"), "b"), ("z1", ("unchanged", "before_commit"), "main"),
    ("a2", ("api", "folders"), False), ("a2", ("api", "home"), KeyError),
]


@pytest.mark.parametrize("name,path,value", BAD, ids=[f"{n}-{'-'.join(map(str, p))}-{str(v)[:12]}" for n, p, v in BAD])
def test_a_near_miss_fails(name, path, value):
    e = copy.deepcopy(good_eng())
    _set(e, path, value)
    assert getattr(V, name)(e)[0] is False


def test_every_engine_check_has_a_near_miss():
    assert {b[0] for b in BAD} == set(PARTS)


def test_the_capture():
    assert V.o1(good_cap())[0] is True
    assert V.o1(None)[0] is False
    for k, v in (("packets_off_machine", 1), ("packets_off_machine", None), ("control_packet_seen", False), ("plugin_tried_to_connect", False), ("mcp_server_on", False),
                 ("pages", 3), ("packets_seen", 0), ("source", "unknown"), ("error", "no rights")):
        assert V.o1({**good_cap(), k: v})[0] is False, k


@pytest.mark.parametrize("name", UI)
def test_page_checks(name):
    fn = getattr(V, name)
    ok, msg = fn(good_ui())
    assert ok is True, msg
    assert fn(None)[0] is False
    for k, v in (("source", "unknown"), ("error", "crashed")):
        assert fn({**good_ui(), k: v})[0] is False


BAD_UI = [
    ("p7", ("ids", "FLT-16"), []), ("p7", ("ids", "SH-08", 0, "ok"), False), ("p7", ("features", "mcp_confirm_refuse"), False), ("p7", ("console_errors",), 1),
    ("p7", ("external_requests",), 1), ("p7", ("stray_words",), 1), ("p8", ("page_switch", "home", "first_ms"), 150.0),
    ("p8", ("page_switch", "settings/Plugins", "later_ms"), [1.0]), ("p9", ("contrast", "light", "worst_text"), 4.4), ("p9", ("contrast", "dark", "tabs"), []),
    ("p9", ("contrast", "dark", "accents", "a1"), 4.4), ("p9", ("contrast", "dark", "accents"), {"blue": 5.0}), ("p9", ("contrast", "hc-dark", "worst_line"), 2.9),
    ("k1", ("keyboard", "palette_runs"), False), ("k1", ("keyboard", "tabs", "home", "reached"), 4),
]


@pytest.mark.parametrize("name,path,value", BAD_UI, ids=[f"{n}-{'-'.join(map(str, p))}" for n, p, _ in BAD_UI])
def test_a_page_near_miss_fails(name, path, value):
    u = copy.deepcopy(good_ui())
    _set(u, path, value)
    assert getattr(V, name)(u)[0] is False


def test_an_open_check_is_not_a_pass():
    rows = [("R1 a", True, ""), ("P2 b", V.OPEN, "")]
    text, code = V.verdict(rows, {"source": "cloud"}, {"source": "chrome-cloud"})
    assert code == 0 and "1 checks open: P2" in text and "cloud" in text
    assert V.verdict(rows + [("R2 c", False, "")], None, None) == ("verify_T25: FAIL (1 failed)", 1)
    assert V.verdict([("R2 c", None, "")], None, None)[1] == 1                      # neither passed nor open: failed


def test_every_check_is_listed_once():
    labels = [x[0].split()[0] for x in V.checks(None, None, None, None)]
    assert len(labels) == len(set(labels)) == 32
    assert set(re.findall(r"^  ([A-Z]\d) ", V.__doc__, re.M)) == set(labels)


def test_the_switched_off_server_is_asked_with_no_other_server_beside_it():
    """Every part that switches an agent server on wants the same port first. Beside another one, its neighbour can take the freed port and answer."""
    import t25.parts as parts
    assert "mcp_access" in parts.ALONE and set(parts.ALONE) <= {n for n, _ in parts.PARTS}


def test_a_neighbour_on_the_freed_port_answers_but_the_stopped_server_does_not(tmp_path):
    """Why mcp_access runs alone: the answer after "off" came from another server, which refuses the key; the stopped one is not asked again."""
    import t25_helpers as H
    from rocketstudio.mcp.server import AgentServer, Keys

    class Echo:
        def handle(self, headers, body):
            return 200, {"jsonrpc": "2.0", "id": 1, "result": {}}
    first, second = AgentServer(Echo(), Keys(tmp_path / "a")), AgentServer(Echo(), Keys(tmp_path / "b"))
    first.start()
    client = H.AgentClient(first.url, first.keys.key)
    assert client.rpc("tools/list")[0] == 200
    first.stop()
    with pytest.raises(OSError):
        client.rpc("tools/list")
    second.keys.port = client.port
    second.start()
    try:
        if second.port == client.port:                             # else a program of this computer took it in between
            assert client.rpc("tools/list")[0] == 401
        assert first.calls == 1 and second.calls == 0
    finally:
        second.stop()
