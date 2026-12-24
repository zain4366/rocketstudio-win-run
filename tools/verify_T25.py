"""verify_T25: workspace and v0.5 (PLAN 11 T25 "Checks first"; PLAN 8.11, 8.12, 8.15; ADR-025).

Run with the engine venv's Python (tools/verify_T25.ps1). Reads what tools/run_T25.py measured (results/T25/engine.json, capture.json) and
the page run tools/t25/e2e_T25.cjs (results/T25/ui.json); runs the repository checks and the unit tests itself.

Where the numbers may come from. The owner asked for T25's tests to run in the cloud or on GitHub Actions, so the sources in ENGINE_SOURCES
and UI_SOURCES count here, and the last line names the ones used. The release itself (tag v0.5.0, gate G3) is not a check of this script: it
waits for T21a, T23a and T24a, which the plan puts before T25 (ADR-025 decision 1).

Every threshold below was written in the commit "T25: checks", before any engine code (ADR-025). Never loosened (PLAN 11.0 rule 4).

Checks
  P1  plugin trust (FLT-16): off by default; only .py files directly in the plugins folder; run only with the user's trust in exactly these
      bytes (SHA-256); refused after one changed byte; a project that names an untrusted plugin does not fly
  P2  plugin guard: a plugin's connection attempt fails, is logged and puts 0 packets on the wire; no process started, nothing written
      outside its own folder
  P3  time limit: a looping plugin, also one that never lets go of the interpreter, stops the flight with PLUGIN_TIMEOUT within STOP_MARGIN_S
      of the limit; the app answers every request meanwhile within ALIVE_MS; the next flight without plugins equals the one before
  P4  a plugin air-brake controller equals the built-in air brakes: every summary number and series within PARITY_REL, for every law
  P5  "modified by plugin <name> <hash>" on every report kind (PDF text and HTML), on the cards, the badges and the exports
  P6  hook API: every hook has a documented example that flies and does what its text says
  M1  MCP server (API-04): off by default; bound to loopback only; no token, a foreign Origin or a foreign Host is refused
  M2  MCP writes: every write tool waits for the user; refused or unanswered writes change nothing, on disk and in memory
  M3  MCP numbers: a scripted agent session solves and flies an example to the same numbers as the command line, bit for bit; no answer holds
      a formulation field (PRP-07)
  C1  IREC checks (CERT-09): every threshold flags its crafted failing design and passes its crafted passing design; the data names its
      edition, date and link
  C2  static-fire CSV (CERT-09): the guide's columns, order and units; every sample read back within CSV_REL
  C3  packs (CERT-02, CERT-03, UX-CE3): every document asked for is there or listed as missing with a link; the contents' page numbers are right
  C4  FMEA (CERT-10): every failing check and warning of the project seeds a row; the priority number is S x O x D; the note is printed
  A1  autosave (SH-08): the sidecar killed mid-edit; recovery offered; nothing older than AUTOSAVE_S lost; none offered after a clean exit or a save
  R1  HTML report (RPT-05): one file, no address, no script, a policy that forbids loading; the same numbers as the PDF
  R2  combined report (RPT-01): a section for every solved module, every printed number from the document's manifest and on its page
  S1  settings file (SET-05): export, reset, import gives back every setting; an import never turns on Online data, plugins, trust or the MCP
      server; damaged files are refused and change nothing
  S2  defaults (SET-03, SET-04, SET-08): a new project starts with them; an existing project does not change
  B1  batch (API-03): every row equals a single solve of the same case, bit for bit; a failing row is reported and the rest run
  N1  notebook helpers (API-02): the tables equal the results; every example notebook runs to its end
  X1  one search index (SH-07, A16): actions, pages, settings, components, glossary terms and feature IDs are all found by it
  Z1  projects from before T25: input hashes and flight numbers equal the code before T25, bit for bit
  A2  every route in API_FEATURES answered as it should
  O1  offline: a tour through every page with a plugin that tries to connect and the MCP server on: 0 packets off the machine
  P7  page run: every T25 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests
  P8  page switch < PAGE_SWITCH_MS on every new page and tab, first and later visits
  P9  contrast as T18 in four themes and with each of the five accents
  K1  keyboard: every control on the new pages reachable by Tab; palette, menus and the tree's multi-selection work from the keyboard
  K2  no network module outside rocketstudio.net but the loopback server named here; nothing fetched from outside
  Q2  PLAN rows frozen at T25; ADR-025 present; no product name in results/T25
  U1  T25 unit tests: 0 failed, 0 skipped
  H2  results current: the code hash in results/T25/metrics.json equals the hash of the code now

Prints one line per check and "verify_T25: PASS" only if all pass.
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
OUT = ROOT / "results" / "T25"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

# ---- thresholds (written in "T25: checks", before any engine code; ADR-025; never loosened, PLAN 11.0 rule 4)
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
HOOKS = ("air_brakes", "drag", "thrust", "wind", "results")
LAWS = ("deploy_at", "target_apogee", "expression")
TRUST_REFUSED = ("off", "not_trusted", "changed_byte", "not_py", "outside_folder", "link_outside", "project_names_untrusted")
GUARD_KINDS = ("connect", "dns", "udp", "process", "write_outside")
LOOPS = ("python_loop", "holds_interpreter", "sleep")
STOP_MARGIN_S = 5.0               # from the limit to the error in the app
ALIVE_MS = 250.0                  # the slowest answer of /v1/status while a plugin hangs
PARITY_REL = 1e-9                 # T25 prompt
SUMMARY_NUMBERS_MIN = 20
REPORT_KINDS = ("solid_motor", "flight", "design_review", "flight_card", "design_diff", "full_review", "l3_package", "competition_pack", "fmea")
MARKED = ("flight", "design_review", "flight_card", "full_review", "l3_package", "competition_pack", "fmea")     # these quote the flight
MCP_REFUSED = ("no_token", "wrong_token", "foreign_origin", "foreign_host", "off")
MCP_WRITES = ("set_inputs", "save_project", "show_in_app", "save_report")
MCP_SAME_MIN = 200                # numbers compared between the agent's session and the command line
IREC_RULES = ("stability_min_subsonic", "stability_min_supersonic", "stability_max_launch", "stability_max_flight", "rail_departure",
              "drogue_descent", "landing_descent", "main_altitude", "dual_deployment", "fin_span", "ascent_graph", "static_fire_csv")
CSV_REL = 1e-9
CSV_HEADER = "Time (sec),Pressure (pascals),Thrust (newtons)"
AUTOSAVE_S = 60.0                 # SH-08, PLAN 8.12
HTML_MAX_MB = 10.0
SETTINGS_MIN = 40                 # settings compared one by one after the round trip
SETTINGS_FILES_REFUSED = ("not_json", "other_format", "newer_version", "unknown_key", "bad_value", "too_large")
NEVER_IMPORTED = ("online_data", "plugins_on", "plugin_trust", "mcp_on")
BATCH_ROWS_MIN = 12
NOTEBOOKS_MIN = 3
SEARCH_KINDS = ("action", "page", "setting", "component", "term", "feature")
API_FEATURES = ("home", "thumbnail", "section_view", "prefs_new_keys", "settings_export", "settings_import", "settings_reset_section", "search_index",
                "autosave_status", "recovery_offer", "recovery_open", "recovery_discard", "plugins_list", "plugins_trust", "plugins_untrust",
                "plugins_examples", "plugins_limit", "mcp_state", "mcp_start_stop", "mcp_answer", "report_html", "report_full_review", "packs_list",
                "packs_missing_linked", "packs_build", "fmea_edit_undo", "irec_checks", "irec_limits_editable", "static_fire_csv", "multi_edit_one_undo",
                "folders", "gpu_list")
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 200
THEMES = ("dark", "light", "hc-dark", "hc-light")
ACCENTS_MIN = 5                   # UI-02: blue and four others
SECTIONS = ("Appearance", "Units", "Solvers", "Launch site defaults", "Libraries & data folder", "Online data", "GPU", "Reports", "Safety checks", "Plugins",
            "AI agents", "Shortcuts", "Advanced")
NEW_TABS = ("home", "certification/Document packs", "certification/FMEA", "certification/IREC checks") + tuple(f"settings/{s}" for s in SECTIONS)
T25_IDS = ("HOME-01", "HOME-02", "HOME-03", "UX-H1", "UX-H2", "UX-H3", "UX-H4", "SET-01", "SET-02", "SET-03", "SET-04", "SET-05", "SET-06", "SET-07",
           "SET-08", "SET-09", "UX-SE1", "SH-07", "SH-08", "UI-02", "CERT-02", "CERT-03", "CERT-09", "CERT-10", "UX-CE3", "RPT-01", "RPT-05",
           "API-04", "FLT-16")
UI_FEATURES = ("home_hero", "home_offline_badge", "home_project_strip", "home_motor_view", "home_rocket_view", "home_kpis", "home_lanes", "home_recent",
               "home_examples_pictures", "settings_search", "settings_reset_section", "settings_export", "settings_import", "settings_preview", "accents",
               "decimals", "font_size", "plot_style", "solver_defaults_new_project", "report_defaults_used", "folders_shown", "gpu_choice", "palette_actions",
               "palette_pages", "palette_settings", "palette_components", "palette_terms", "palette_features", "shortcuts_list", "tree_context_menu",
               "tree_multi_select", "tree_multi_edit_one_undo", "autosave_status", "recovery_prompt", "recovery_opens", "pack_choose", "pack_missing_links",
               "pack_pdf", "l3_template_edit", "fmea_rows", "fmea_edit", "irec_flags", "irec_limit_edit", "irec_csv", "report_html", "report_full_review",
               "plugin_off_by_default", "plugin_trust", "plugin_flight_marked_cards", "plugin_flight_marked_badges", "plugin_changed_refused",
               "plugin_timeout_message", "mcp_off_by_default", "mcp_confirm_allow", "mcp_confirm_refuse", "units")
PALETTE_KEYS = ("palette_opens", "palette_arrows", "palette_runs", "menu_opens", "menu_arrows", "menu_closes", "tree_extends_selection")
CAPTURE_PAGES_MIN = 20
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx", "http.server", "socketserver")
MAY_LISTEN = {"mcp/server.py": ("http.server", "socketserver", "socket")}
NEW_CODE = ("plugins/__init__.py", "plugins/api.py", "plugins/trust.py", "plugins/host.py", "plugins/guard.py", "mcp/__init__.py", "mcp/protocol.py",
            "mcp/tools.py", "mcp/server.py", "core/autosave.py", "core/settings_file.py", "cert/irec.py", "cert/fmea.py", "cert/packs.py", "reports/html.py",
            "reports/full.py", "batch.py", "notebook.py", "help/search.py", "api/t25.py")
NEW_JS = ("pages/home.js", "pages/settings.js", "pages/settings_more.js", "pages/packs.js", "components/context_menu.js", "search.js", "recovery.js", "agent.js")
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
RUN_HINT = "tools/run_T25.py all"
PLAN_ROWS = ("Plugins (FLT-16)", "MCP server (API-04)", "IREC checks (CERT-09)", "Autosave and recovery (SH-08)", "HTML and combined reports (RPT-01, RPT-05)",
             "Batch and notebooks (API-02, API-03)")
OPEN = "open"


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _num(x) -> float:
    try:
        return float(x) if not isinstance(x, bool) else math.nan
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    """x is a finite number with |x| <= tol (a missing number is not)."""
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def _true(d: dict, keys, what: str) -> list[str]:
    """One line per key that is not exactly True."""
    return [f"{what} {k}: {(d or {}).get(k)}" for k in keys if (d or {}).get(k) is not True]


def need(eng, part: str):
    if not eng:
        return None, f"results/T25/engine.json not measured yet ({RUN_HINT})"
    if eng.get("source") not in ENGINE_SOURCES:
        return None, f"engine.json measured in {eng.get('source')!r}, not one of {', '.join(ENGINE_SOURCES)}"
    p = eng.get(part)
    if not p:
        return None, f"engine.json has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T25/ui.json not measured yet ({RUN_HINT})"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- plugins

def p1(eng):
    p, why = need(eng, "plugin_trust")
    if p is None:
        return False, why
    probs, ref = _true(p, ("off_by_default", "trusted_runs", "trust_survives_restart"), "trust"), p.get("refused") or {}
    for k in TRUST_REFUSED:
        r = ref.get(k) or {}
        if r.get("refused") is not True or not r.get("code") or r.get("ran") is not False:
            probs.append(f"{k}: {'ran' if r.get('ran') else 'not refused with a reason'}")
    if probs:
        return _fail(probs)
    return True, f"off by default; {len(TRUST_REFUSED)} ways to run an untrusted file refused, none of its code ran"


def p2(eng):
    p, why = need(eng, "plugin_guard")
    if p is None:
        return False, why
    probs, kinds = [], p.get("kinds") or {}
    for k in GUARD_KINDS:
        r = kinds.get(k) or {}
        if r.get("failed") is not True or r.get("logged") is not True:
            probs.append(f"{k}: failed {r.get('failed')}, logged {r.get('logged')}")
    if p.get("packets") != 0 or p.get("capture_sees_a_control_packet") is not True:
        probs.append(f"capture: {p.get('packets')} packets, control seen: {p.get('capture_sees_a_control_packet')}")
    if p.get("own_folder_written") is not True:
        probs.append("a plugin cannot write into its own folder")
    if probs:
        return _fail(probs)
    return True, f"{len(GUARD_KINDS)} kinds of escape failed and were logged; 0 packets (the capture sees a control packet)"


def p3(eng):
    p, why = need(eng, "plugin_limit")
    if p is None:
        return False, why
    probs, rows = [], {r.get("id"): r for r in p.get("rows") or []}
    worst = 0.0
    for k in LOOPS:
        r = rows.get(k) or {}
        if r.get("code") != "PLUGIN_TIMEOUT" or not r.get("names_plugin"):
            probs.append(f"{k}: ended with {r.get('code')}")
        late = _num(r.get("stopped_after_s")) - _num(r.get("limit_s"))
        if not (math.isfinite(late) and -0.05 <= late <= STOP_MARGIN_S):
            probs.append(f"{k}: stopped {late:.2f} s after its limit (<= {STOP_MARGIN_S:g})")
        else:
            worst = max(worst, late)
        if not (_num(r.get("pings")) >= 3 and _le(r.get("slowest_answer_ms"), ALIVE_MS)):
            probs.append(f"{k}: the app answered in {r.get('slowest_answer_ms')} ms ({r.get('pings')} tries; <= {ALIVE_MS:g})")
    if p.get("next_flight_equal") is not True:
        probs.append("the next flight without plugins differs from the one before")
    if probs:
        return _fail(probs)
    return True, f"{len(LOOPS)} kinds of hang stopped at most {worst:.2f} s after the limit; the app kept answering; the next flight is unchanged"


def p4(eng):
    p, why = need(eng, "plugin_parity")
    if p is None:
        return False, why
    probs, rows, worst = [], {r.get("law"): r for r in p.get("rows") or []}, 0.0
    for k in LAWS:
        r = rows.get(k)
        if not r:
            probs.append(f"{k}: not flown")
            continue
        for f in ("summary_rel", "series_rel", "deployment_rel"):
            if not _le(r.get(f), PARITY_REL):
                probs.append(f"{k}: {f} {r.get(f)} (<= {PARITY_REL})")
            else:
                worst = max(worst, abs(_num(r[f])))
        if not _num(r.get("numbers")) >= SUMMARY_NUMBERS_MIN:
            probs.append(f"{k}: {r.get('numbers')} numbers compared (>= {SUMMARY_NUMBERS_MIN})")
        if not _num(r.get("max_deployment")) > 0:
            probs.append(f"{k}: the brakes never opened")
    if probs:
        return _fail(probs)
    return True, f"{len(LAWS)} laws written as plugins fly as the built-in brakes: worst {worst:.1e} relative (<= {PARITY_REL})"


def p5(eng):
    p, why = need(eng, "plugin_marks")
    if p is None:
        return False, why
    probs, rows = [], {r.get("kind"): r for r in p.get("reports") or []}
    for k in MARKED:
        r = rows.get(k) or {}
        for f in ("pdf_first_page", "pdf_every_page", "html"):
            if r.get(f) is not True:
                probs.append(f"{k}: {f} {r.get(f)}")
    probs += _true(p, ("cards", "badge", "csv_export", "monte_carlo_refused", "clean_flight_unmarked", "project_reopened_still_marked"), "mark on")
    if probs:
        return _fail(probs)
    return True, f"the mark is on every page of {len(MARKED)} report kinds, on the cards, the badge and the exports; an ordinary flight has none"


def p6(eng):
    p, why = need(eng, "plugin_hooks")
    if p is None:
        return False, why
    probs, rows = [], {r.get("hook"): r for r in p.get("rows") or []}
    for h in HOOKS:
        r = rows.get(h) or {}
        for f in ("example", "documented", "flown", "effect_as_described"):
            if r.get(f) is not True:
                probs.append(f"{h}: {f} {r.get(f)}")
    if p.get("undocumented_hooks") != []:
        probs.append(f"hooks without documentation: {p.get('undocumented_hooks')}")
    if probs:
        return _fail(probs)
    return True, f"{len(HOOKS)} hooks, each with a documented example that flies"


# ----------------------------------------------------------------------------- MCP server

def m1(eng):
    p, why = need(eng, "mcp_access")
    if p is None:
        return False, why
    probs = _true(p, ("off_by_default", "loopback_only", "stops_with_the_switch", "current_protocol", "older_protocol"), "server")
    for k in MCP_REFUSED:
        r = (p.get("refused") or {}).get(k) or {}
        if r.get("refused") is not True or r.get("tool_ran") is not False:
            probs.append(f"{k}: not refused")
    if any(not re.fullmatch(r"127\.0\.0\.1:\d+", str(a)) for a in p.get("listening") or ["none"]):
        probs.append(f"listens on {p.get('listening')}")
    if probs:
        return _fail(probs)
    return True, f"off by default; listens on {p['listening'][0].split(':')[0]} only; {len(MCP_REFUSED)} kinds of foreign call refused"


def m2(eng):
    p, why = need(eng, "mcp_writes")
    if p is None:
        return False, why
    probs, rows = [], {r.get("tool"): r for r in p.get("rows") or []}
    for t in MCP_WRITES:
        r = rows.get(t) or {}
        for f in ("asked", "refused_changes_nothing", "unanswered_changes_nothing", "allowed_does_it", "question_names_it"):
            if r.get(f) is not True:
                probs.append(f"{t}: {f} {r.get(f)}")
    if p.get("write_tools_without_a_question") != []:
        probs.append(f"write without asking: {p.get('write_tools_without_a_question')}")
    if probs:
        return _fail(probs)
    return True, f"{len(MCP_WRITES)} write tools wait for the user; refused or unanswered they change nothing"


def m3(eng):
    p, why = need(eng, "mcp_same")
    if p is None:
        return False, why
    probs, rows = [], p.get("rows") or []
    if not rows:
        probs.append("no session")
    for r in rows:
        if not _num(r.get("numbers")) >= MCP_SAME_MIN or r.get("different") != 0:
            probs.append(f"{r.get('example')}: {r.get('different')} of {r.get('numbers')} numbers differ ({r.get('first')})")
    if p.get("formulation_fields") != [] or p.get("planted_formulation_found") is not True:
        probs.append(f"formulation fields: {p.get('formulation_fields')}, the planted one found: {p.get('planted_formulation_found')}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} agent sessions: {sum(int(r['numbers']) for r in rows)} numbers equal the command line's, none differs"


# ----------------------------------------------------------------------------- certification and packs

def c1(eng):
    p, why = need(eng, "irec")
    if p is None:
        return False, why
    probs, rows = [], {r.get("rule"): r for r in p.get("rows") or []}
    for k in IREC_RULES:
        r = rows.get(k) or {}
        if r.get("failing_flagged") is not True or r.get("passing_passes") is not True:
            probs.append(f"{k}: failing flagged {r.get('failing_flagged')}, passing passes {r.get('passing_passes')}")
        if r.get("near_miss") is False:
            probs.append(f"{k}: a value just past the limit is not flagged")
    s = p.get("source") or {}
    if not (re.search(r"20\d\d", str(s.get("edition"))) and re.fullmatch(r"\d{4}-\d\d-\d\d", str(s.get("date"))) and str(s.get("url")).startswith("https://")):
        probs.append(f"source not named: {s}")
    probs += _true(p, ("edited_limit_used", "check_current_rules_shown"), "irec")
    if probs:
        return _fail(probs)
    return True, f"{len(IREC_RULES)} rules of {s['edition']} flag the failing and pass the passing design"


def c2(eng):
    p, why = need(eng, "static_csv")
    if p is None:
        return False, why
    probs, rows = [], p.get("rows") or []
    if not rows:
        probs.append("no file written")
    for r in rows:
        if r.get("header") != CSV_HEADER:
            probs.append(f"{r.get('id')}: header {r.get('header')!r}")
        if not (_num(r.get("samples")) > 10 and r.get("samples") == r.get("samples_in")):
            probs.append(f"{r.get('id')}: {r.get('samples')} of {r.get('samples_in')} samples")
        for f in ("time_rel", "pressure_rel", "thrust_rel"):
            if not _le(r.get(f), CSV_REL):
                probs.append(f"{r.get('id')}: {f} {r.get(f)}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} files: columns {CSV_HEADER}; every sample kept"


def c3(eng):
    p, why = need(eng, "packs")
    if p is None:
        return False, why
    probs, rows = [], p.get("rows") or []
    kinds = {r.get("pack") for r in rows}
    if not {"l1", "l2", "l3", "competition"} <= kinds:
        probs.append(f"packs built: {sorted(map(str, kinds))}")
    for r in rows:
        n = f"{r.get('pack')} {r.get('example')}"
        if r.get("unaccounted") != []:
            probs.append(f"{n}: neither in the pack nor listed as missing: {r.get('unaccounted')}")
        if r.get("missing_without_link") != []:
            probs.append(f"{n}: missing without a link: {r.get('missing_without_link')}")
        if r.get("contents_wrong") != 0 or not _num(r.get("contents_lines")) > 0:
            probs.append(f"{n}: {r.get('contents_wrong')} of {r.get('contents_lines')} contents lines name the wrong page")
        if r.get("page_numbers_right") is not True:
            probs.append(f"{n}: page numbers wrong")
    probs += _true(p, ("template_edit_kept", "template_text_in_pdf"), "packs")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} packs: every document in it or listed as missing with its link; contents right"


def c4(eng):
    p, why = need(eng, "fmea")
    if p is None:
        return False, why
    probs, rows = [], p.get("rows") or []
    if len(rows) < len(EXAMPLES):
        probs.append(f"{len(rows)} tables (>= {len(EXAMPLES)})")
    for r in rows:
        if r.get("not_seeded") != []:
            probs.append(f"{r.get('example')}: not in the table: {r.get('not_seeded')}")
        if r.get("rpn_wrong") != 0 or not _num(r.get("modes")) > 0:
            probs.append(f"{r.get('example')}: {r.get('rpn_wrong')} of {r.get('modes')} priority numbers wrong")
    probs += _true(p, ("note_printed", "edits_kept", "planted_warning_seeds_a_row"), "fmea")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} tables hold every failing check and warning of their project; S x O x D right"


# ----------------------------------------------------------------------------- workspace

def a1(eng):
    p, why = need(eng, "autosave")
    if p is None:
        return False, why
    probs = []
    if not _le(p.get("interval_s"), AUTOSAVE_S) or not _num(p.get("interval_s")) > 0:
        probs.append(f"interval {p.get('interval_s')} s (<= {AUTOSAVE_S:g})")
    if not (_num(p.get("edits")) >= 5 and _le(p.get("oldest_lost_edit_s"), AUTOSAVE_S)):
        probs.append(f"an edit {p.get('oldest_lost_edit_s')} s before the kill was lost ({p.get('edits')} edits; <= {AUTOSAVE_S:g} s)")
    probs += _true(p, ("killed_hard", "offered", "recovered_equals_autosave", "file_untouched", "none_after_clean_exit", "none_after_save", "discard_removes",
                       "damaged_copy_skipped", "other_window_not_offered"), "recovery")
    if probs:
        return _fail(probs)
    return True, f"killed after {p['edits']} edits: recovery offered; the oldest edit lost was {_num(p['oldest_lost_edit_s']):.1f} s old (<= {AUTOSAVE_S:g} s)"


def r1(eng):
    p, why = need(eng, "html")
    if p is None:
        return False, why
    probs, rows = [], {r.get("kind"): r for r in p.get("rows") or []}
    for k in REPORT_KINDS:
        r = rows.get(k) or {}
        if r.get("files") != 1 or r.get("addresses") != [] or r.get("scripts") != 0 or r.get("policy") is not True:
            probs.append(f"{k}: files {r.get('files')}, addresses {r.get('addresses')}, scripts {r.get('scripts')}, policy {r.get('policy')}")
        if r.get("numbers_missing") != 0 or not _num(r.get("numbers")) > 0:
            probs.append(f"{k}: {r.get('numbers_missing')} of {r.get('numbers')} numbers of the PDF missing")
        if not 0 < _num(r.get("mb")) <= HTML_MAX_MB:
            probs.append(f"{k}: {r.get('mb')} MB (<= {HTML_MAX_MB:g})")
    if p.get("hostile_text_escaped") is not True:
        probs.append("a hostile project name reaches the page as markup")
    if probs:
        return _fail(probs)
    return True, f"{len(REPORT_KINDS)} kinds, one file each: no address, no script; {sum(int(r['numbers']) for r in rows.values())} numbers as in the PDFs"


def r2(eng):
    p, why = need(eng, "full_review")
    if p is None:
        return False, why
    probs, rows = [], p.get("rows") or []
    if {r.get("example") for r in rows} != set(EXAMPLES):
        probs.append("not every example has a combined report")
    for r in rows:
        if r.get("modules_without_section") != [] or not _num(r.get("solved_modules")) > 0:
            probs.append(f"{r.get('example')}: no section for {r.get('modules_without_section')} ({r.get('solved_modules')} solved)")
        if r.get("numbers_not_on_page") != 0 or not _num(r.get("numbers")) > 0:
            probs.append(f"{r.get('example')}: {r.get('numbers_not_on_page')} of {r.get('numbers')} numbers not on their page")
        for f in ("title_block", "page_numbers", "input_sources", "assumptions"):
            if r.get(f) is not True:
                probs.append(f"{r.get('example')}: {f} {r.get(f)}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} combined reports: a section per solved module; {sum(int(r['numbers']) for r in rows)} numbers traced to their page"


def s1(eng):
    p, why = need(eng, "settings")
    if p is None:
        return False, why
    probs = []
    if not (_num(p.get("settings")) >= SETTINGS_MIN and p.get("different") == []):
        probs.append(f"{p.get('different')} differ after the round trip ({p.get('settings')} settings, >= {SETTINGS_MIN})")
    if p.get("not_changed_before") != []:
        probs.append(f"not tried with a value of their own: {p.get('not_changed_before')}")
    for k in NEVER_IMPORTED:
        if (p.get("never_imported") or {}).get(k) is not True:
            probs.append(f"an import turned on: {k}")
    for k in SETTINGS_FILES_REFUSED:
        r = (p.get("refused") or {}).get(k) or {}
        if r.get("refused") is not True or r.get("changed") is not False:
            probs.append(f"{k}: refused {r.get('refused')}, changed {r.get('changed')}")
    if probs:
        return _fail(probs)
    return True, f"{p['settings']} settings come back; {len(NEVER_IMPORTED)} switches are never imported; {len(SETTINGS_FILES_REFUSED)} bad files refused"


def s2(eng):
    p, why = need(eng, "defaults")
    if p is None:
        return False, why
    probs, rows = [], p.get("rows") or []
    if not {"thermo_model", "flight_tolerance", "flight_time_step", "mc_runs", "mc_seed", "launch_site", "atmosphere", "report"} <= {r.get("setting") for r in rows}:
        probs.append(f"tried: {sorted(str(r.get('setting')) for r in rows)}")
    for r in rows:
        if r.get("in_new_project") is not True or r.get("old_project_unchanged") is not True:
            probs.append(f"{r.get('setting')}: new project {r.get('in_new_project')}, old project unchanged {r.get('old_project_unchanged')}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} defaults reach a new project and change no existing one"


def b1(eng):
    p, why = need(eng, "batch")
    if p is None:
        return False, why
    probs, rows = [], p.get("rows") or []
    if len(rows) < BATCH_ROWS_MIN:
        probs.append(f"{len(rows)} rows (>= {BATCH_ROWS_MIN})")
    for r in rows:
        if r.get("equal") is not True or not _num(r.get("numbers")) > 0:
            probs.append(f"row {r.get('row')}: {r.get('first')}")
    probs += _true(p, ("failing_row_reported", "rows_after_it_run", "units_in_header", "unknown_column_refused", "same_order", "project_unchanged"), "batch")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} cases equal single solves bit for bit; a failing row is reported and the rest run"


def n1(eng):
    p, why = need(eng, "notebook")
    if p is None:
        return False, why
    probs, nb = [], p.get("notebooks") or []
    if len(nb) < NOTEBOOKS_MIN:
        probs.append(f"{len(nb)} notebooks (>= {NOTEBOOKS_MIN})")
    probs += [f"{r.get('name')}: {r.get('error') or 'did not run'}" for r in nb if r.get("ran") is not True or not _num(r.get("cells")) > 0]
    if p.get("table_values_different") != 0 or not _num(p.get("table_values")) > 0:
        probs.append(f"{p.get('table_values_different')} of {p.get('table_values')} table values differ")
    if probs:
        return _fail(probs)
    return True, f"{len(nb)} notebooks run; {p['table_values']} table values equal the results"


def x1(eng):
    p, why = need(eng, "search")
    if p is None:
        return False, why
    probs, by = [], p.get("counts") or {}
    probs += [f"no {k} in the index" for k in SEARCH_KINDS if not _num(by.get(k)) > 0]
    probs += [f"not found: {m}" for m in p.get("not_found") or []]
    if not _num(p.get("tried")) >= 30:
        probs.append(f"{p.get('tried')} searches tried (>= 30)")
    if p.get("features_not_listed") != []:
        probs.append(f"feature IDs not listed: {p.get('features_not_listed')}")
    if probs:
        return _fail(probs)
    return True, f"{sum(int(by[k]) for k in SEARCH_KINDS)} entries of {len(SEARCH_KINDS)} kinds; {p['tried']} searches find what they should"


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    for c in EXAMPLES:
        for k in ("file", "input_hashes", "flight"):
            r = next((x for x in rows if x.get("case") == c and x.get("what") == k), None)
            if not r or not r.get("before") or r.get("before") != r.get("now"):
                probs.append(f"{c} {k}: {'differs' if r else 'not compared'}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} digests equal {p['before_commit'][:7]}"


def a2(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    probs = [f"{f}: {p.get(f)}" for f in API_FEATURES if p.get(f) is not True]
    if probs:
        return _fail(probs)
    return True, f"{len(API_FEATURES)} features answered"


def o1(cap):
    if not cap:
        return False, f"results/T25/capture.json not measured yet ({RUN_HINT})"
    if cap.get("source") not in ENGINE_SOURCES:
        return False, f"capture.json from {cap.get('source')!r}, not one of {', '.join(ENGINE_SOURCES)}"
    if cap.get("error"):
        return False, f"capture failed: {str(cap['error'])[:200]}"
    probs = _true(cap, ("control_packet_seen", "plugin_tried_to_connect", "mcp_server_on"), "capture")
    if cap.get("packets_off_machine") != 0:
        probs.append(f"{cap.get('packets_off_machine')} packets off the machine ({cap.get('first')})")
    if not _num(cap.get("pages")) >= CAPTURE_PAGES_MIN:
        probs.append(f"{cap.get('pages')} pages visited (>= {CAPTURE_PAGES_MIN})")
    if not _num(cap.get("packets_seen")) > 0:
        probs.append("the capture saw nothing at all")
    if probs:
        return _fail(probs)
    return True, f"{cap['pages']} pages, a plugin that tries to connect and the MCP server on: 0 packets off the machine"


# ----------------------------------------------------------------------------- page checks

def p7(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, cov, feat = [], u.get("ids") or {}, u.get("features") or {}
    for i in T25_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    probs += [f"feature {f}: {feat.get(f)}" for f in UI_FEATURES if feat.get(f) is not True]
    for k in ("console_errors", "external_requests", "stray_words"):
        if u.get(k) != 0:
            probs.append(f"{u.get(k)} {k.replace('_', ' ')}")
    if probs:
        return _fail(probs)
    return True, f"{len(T25_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p8(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw, probs, worst = u.get("page_switch") or {}, [], 0.0
    for key in NEW_TABS:
        r = sw.get(key) or {}
        first, rest = _num(r.get("first_ms")), [_num(x) for x in r.get("later_ms") or []]
        if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
            probs.append(f"{key}: first visit {r.get('first_ms')} ms (< {PAGE_SWITCH_MS:g})")
        if len(rest) < LATER_VISITS_MIN:
            probs.append(f"{key}: {len(rest)} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
            probs.append(f"{key}: later worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
        else:
            worst = max(worst, first, *rest)
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} pages and sections, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms (< {PAGE_SWITCH_MS:g})"


def p9(ui):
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
        missing = set(NEW_TABS) - set(t.get("tabs") or [])
        if missing:
            probs.append(f"{th}: not sampled on {sorted(missing)}")
        acc = t.get("accents") or {}
        if len(acc) < ACCENTS_MIN:
            probs.append(f"{th}: {len(acc)} accents tried (>= {ACCENTS_MIN})")
        probs += [f"{th}, accent {a}: {v}" for a, v in acc.items() if not _num(v) >= TEXT_CONTRAST]
    if probs:
        return _fail(probs)
    return True, f"{len(THEMES)} themes, {ACCENTS_MIN} accents, every new page: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


def k1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    k, probs = u.get("keyboard") or {}, []
    for key in NEW_TABS:
        r = (k.get("tabs") or {}).get(key)
        if not r:
            probs.append(f"{key}: not walked")
        elif not (_num(r.get("focusable")) > 0 and r.get("reached") == r.get("focusable")):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    probs += [f"{f}: {k.get(f)}" for f in PALETTE_KEYS if k.get(f) is not True]
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} pages and sections: every control reached by Tab; palette, menus and multi-selection from the keyboard"


# ----------------------------------------------------------------------------- repository checks

def k2(root: Path = ROOT):
    probs, pkg, js = [], root / "engine" / "rocketstudio", root / "app" / "ui" / "shell" / "js"
    for rel in NEW_CODE:
        f = pkg / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else [])
            probs += [f"{rel} imports {nm}" for nm in names
                      if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES) and nm not in MAY_LISTEN.get(rel, ())]
    for rel in NEW_JS:
        f = js / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for m in re.findall(r"https?://[^\s\"'`)]+", f.read_text(encoding="utf-8")):
            if not m.startswith("http://www.w3.org/"):                     # an XML namespace is a name, not an address
                probs.append(f"{rel} names {m}")
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_CODE)} engine files: only the loopback server opens a socket; {len(NEW_JS)} page files name no address"


def q2(root: Path = ROOT):
    probs = []
    plan = (root / "PLAN.md").read_text(encoding="utf-8")
    for row in PLAN_ROWS:
        line = next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), "")
        if "frozen at T25" not in line:
            probs.append(f"PLAN row '{row}' is not frozen at T25")
    if not list((root / "docs" / "adr").glob("ADR-025*.md")):
        probs.append("ADR-025 missing")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T25"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, f"{len(PLAN_ROWS)} PLAN rows frozen at T25; ADR-025 present"


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t25_*.py"))
    if len(tests) < 8:
        return False, f"only {len(tests)} T25 test files"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t25" / "test_verify_T25.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t25.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h2(m):
    from run_T25 import code_hash
    if not m:
        return False, f"results/T25/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, ui, cap, m):
    return [
        ("P1 plugin trust (FLT-16)", lambda: p1(eng)),
        ("P2 plugin guard (FLT-16)", lambda: p2(eng)),
        ("P3 plugin time limit (FLT-16)", lambda: p3(eng)),
        ("P4 plugin air brakes equal the built-in ones (FLT-16, FLT-07)", lambda: p4(eng)),
        ("P5 'modified by plugin' everywhere (FLT-16)", lambda: p5(eng)),
        ("P6 hook API, an example per hook (FLT-16)", lambda: p6(eng)),
        ("M1 MCP server on loopback only (API-04)", lambda: m1(eng)),
        ("M2 every MCP write asks the user (API-04)", lambda: m2(eng)),
        ("M3 MCP numbers equal the command line's (API-04, PRP-07)", lambda: m3(eng)),
        ("C1 IREC checks (CERT-09)", lambda: c1(eng)),
        ("C2 static-fire CSV (CERT-09)", lambda: c2(eng)),
        ("C3 document packs (CERT-02, CERT-03, UX-CE3)", lambda: c3(eng)),
        ("C4 FMEA (CERT-10)", lambda: c4(eng)),
        ("A1 autosave and recovery (SH-08)", lambda: a1(eng)),
        ("R1 HTML report (RPT-05)", lambda: r1(eng)),
        ("R2 combined report (RPT-01)", lambda: r2(eng)),
        ("S1 settings file (SET-05)", lambda: s1(eng)),
        ("S2 defaults for new projects (SET-03, SET-04, SET-08)", lambda: s2(eng)),
        ("B1 batch (API-03)", lambda: b1(eng)),
        ("N1 notebook helpers (API-02)", lambda: n1(eng)),
        ("X1 one search index (SH-07, A16)", lambda: x1(eng)),
        ("Z1 projects as before T25, bit for bit", lambda: z1(eng)),
        ("A2 API", lambda: a2(eng)),
        ("O1 offline capture", lambda: o1(cap)),
        ("P7 page run: T25 IDs and features, 0 console errors", lambda: p7(ui)),
        ("P8 page switch < 150 ms on every new page", lambda: p8(ui)),
        ("P9 contrast in four themes and five accents", lambda: p9(ui)),
        ("K1 keyboard", lambda: k1(ui)),
        ("K2 nothing reaches out", k2),
        ("Q2 frozen rows, ADR-025", q2),
        ("U1 T25 unit tests", u1),
        ("H2 results current", lambda: h2(m)),
    ]


def verdict(rows: list[tuple[str, object, str]], eng, ui) -> tuple[str, int]:
    """The last line and the exit code: 1 as soon as one check failed; an open check is counted, never called a pass."""
    failed, waiting = [r[0] for r in rows if r[1] is not True and r[1] is not OPEN], [r[0].split()[0] for r in rows if r[1] is OPEN]
    where = f" (engine: {(eng or {}).get('source')}, page: {(ui or {}).get('source')})"
    if failed:
        return f"verify_T25: FAIL ({len(failed)} failed)", 1
    if waiting:
        return f"verify_T25: PASS, {len(waiting)} checks open: {', '.join(waiting)}{where}", 0
    return f"verify_T25: PASS{where}", 0


def main() -> int:
    eng, ui, cap, m = load("engine.json"), load("ui.json"), load("capture.json"), load("metrics.json")
    rows = []
    for label, fn in checks(eng, ui, cap, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        rows.append((label, ok, msg))
        print(f"[{'PASS' if ok is True else 'OPEN' if ok is OPEN else 'FAIL'}] {label}: {msg}", flush=True)
    text, code = verdict(rows, eng, ui)
    print(text)
    return code


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
