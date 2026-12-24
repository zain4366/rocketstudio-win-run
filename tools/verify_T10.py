"""verify_T10: Motor library and the ThrustCurve download (PLAN 11.0 rule 4; T10 "Checks first";
MOT-01..04, SET-06, UX-ML1..ML3, QA-02; ADR-003, ADR-010; PLAN 8.2, 8.11, 8.13).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T10.ps1). Reads what tools/run_T10.py measured on the
laptop (results/T10/engine.json, library.json, installer.json: source "laptop"), what
tools/t10/e2e_T10.cjs measured in the installed app (results/T10/ui/e2e.json, source "webview2") and the
two captures of tools/offline_check.ps1 (results/T10/logs/offline/offline_check_app.json with the
master switch OFF, offline_check_download.json with it ON for the download stage only), and runs the
code checks and the unit tests itself. Cloud dry runs carry other source names and never count.
Thresholds are written here before any T10 code exists and are never loosened.

Download and library (T10 prompt "Checks first")
  L1  parse 50 downloaded files: >= 50 files of the real download (dataUrl on www.thrustcurve.org,
      origin the Download button, not a fixture) parsed by the library reader without error, both
      formats present; |It ours - It ThrustCurve| / It ThrustCurve <= 0.5 % on every one, where It
      ThrustCurve is the integral of ThrustCurve's own parsed points of the same file (data "both";
      ADR-010 decision 7, owner 2026-11-14). The catalogue total impulse of the motor is recorded per
      file (shown in the inspector) and not gated
  C1  licence present for every downloaded file: every manifest entry has a licence class (PD, free,
      other, unknown), a data source (cert, mfr, user, unknown), SHA-256, size and dataUrl; the
      library record the inspector shows carries the same licence and source; count = files cached
  F1  fuzz (QA-02, T10 prompt): >= 1,000 mutated inputs for each of .eng (library reader), .rse and
      ThrustCurve download items (JSON + Base64), 0 crashes (exceptions other than the importer's
      typed error), 0 inputs over 2 s; a library import of >= 200 mutated files leaves a consistent
      index (0 crashes)
  O1  offline with the master switch OFF (T10 prompt): capture while the app as shipped tours every
      page including the Motor Library and presses Download: 0 app network events and 0 DNS queries
      outside the named exceptions (EX-01), loopback control seen, the switch was off at the start,
      the Download attempt was refused with ONLINE_OFF and rocketstudio.net logged 0 requests
  O2  what a download sends with the switch ON (recorded): capture of the download stage: the only
      non-excepted DNS name is www.thrustcurve.org, every non-excepted connection belongs to the
      sidecar process, the download was started by the button, the switch was turned off again
      after; the request count and bytes sent and received are reported
  N1  one network choke point (ADR-003, ADR-010): no module outside rocketstudio/net imports
      urllib.request, http.client, socket, ssl, requests, httpx, urllib3 or aiohttp; only the
      Download route of api/t10.py asks rocketstudio.net for a grant; the master switch defaults OFF
      on a new data folder; refusals measured: switch off, no grant, unknown button, foreign host,
      plain http, a redirect to another host, the switch turned off during a job; 0 requests sent
      while refusing
  A1  API use as decided in ADR-010 (fixture transport): metadata, search, download in that order;
      >= 1.0 s between requests; <= 20 motor IDs per download request; data "both"; at most 3
      attempts with Retry-After honoured; a User-Agent naming the app; no personal fields in any
      request body
  I1  nothing third-party in the installer (T10 prompt): the built sidecar bundle holds no
      ThrustCurve cache folder or file and no .eng/.rse outside data/motors/generic; the sidecar spec
      bundles data/motors (carry-over a); docs/licences.md row "Downloaded at runtime, not bundled";
      ADR-010 accepted. The one exception (owner's decision 2026-11-28, ADR-010 amendment 2): the
      ThrustCurve.org snapshot shipped with ThrustCurve.org's written permission, in exactly
      data/motors/thrustcurve, passing tools/packaging/thrustcurve_bundle.py --check in full (every file
      against its licence manifest by sha256, every record with its licence class, the permission text
      present and hashed, no e-mail address); the licences row then reads "Bundled with ThrustCurve.org's
      written permission". Any ThrustCurve file, cache or marker outside that folder still fails, except
      About's licence text for it (licenses/data/thrustcurve holding only LICENSE.txt that names
      ThrustCurve.org's permission), and that only beside a snapshot that passes its check
Motors
  G1  three generic solved motors (T10 prompt): H, J and M class by units.motor_class of the shipped
      curve, each labelled "generic - not a real product" in its file and library record, ESTIMATE
      with the thermo source named; solved by our solid engine from inputs kept in the repo, and a
      fresh solve reproduces the shipped .eng and .rse (header values and every point within the
      printed resolution, total impulse within 0.1 %)
  M1  our solved motors appear automatically (MOT-04, carry-over): the project's solid result is in
      the library with the numbers of rocketstudio.solid (export.eng_motor and the result values,
      equal, not recomputed), ESTIMATE and the thermo source; a stale solid result shows as stale;
      no solid result, no entry
  K1  motor configurations (MOT-04): one place in the project (modules.motor_library.inputs); per
      stage with clusters (cluster impulse = count x motor, class from units.motor_class of the
      cluster), ejection delays in seconds or "plugged"; a negative delay refused, a delay the motor
      does not list warned; changing a configuration marks its dependents stale (a flight that uses
      the motor library), changing the solid motor marks a configuration that uses it stale; undo
      clears
  E1  classes and overlay (MOT-03): every library record's class letter and designation equal
      units.motor_class / units.motor_designation of its own curve (0 mismatches); the compare tray
      takes 6 motors and refuses a 7th
  J1  jobs (carry-over): the download, re-index and many-file import run as jobs; each finishes;
      cancel reaches "cancelled" within 200 ms (worst of >= 5 each) and leaves the library and cache
      exactly as before (same index and manifest hash, no staging folder left)
UI (installed app, WebView2)
  U1  UX-ML1, UX-ML2, UX-ML3 and SET-06 each have >= 1 e2e assertion and none failed
  S2  screenshots: Motor Library Browse, Compare, Inspector and Settings Online data in Dark and Light
      at 1536x864 (8 files), 0 console errors, no horizontal overflow, 0 external requests
  P2  page switch during a running library job < 150 ms (worst of >= 6); UI cancel of import and
      re-index <= 200 ms; the overlay draws through the shared uPlot component with <= 6 series
  T1  stale in the UI: change a configuration -> the Motor Library and the module that uses it show
      Stale; solving again clears it
  B1  badges: ESTIMATE and the thermo source on our solved motors, "generic - not a real product" on
      the generic motors, licence and source in the inspector of a downloaded and an imported motor
Code
  K2  page built from pageFrame and shared components; line plots through the uPlot component; 0
      colour literals outside tokens.css; no fetch outside api.js; no impulse or class arithmetic in
      the page code
  D1  docs: ADR-010 accepted with the API, politeness, cache and licence decisions; open data issues
      1 to 7 still listed open; PLAN's named exceptions unchanged unless a STATUS decision says so
  W1  laptop script (carry-over c): run_T10.ps1's push step does not use --autostash and handles
      local changes to tracked files explicitly; carry-over b in the e2e (" (n)" suffix, "~")
  T2  T10 unit tests (test_motors_*.py, test_net_*.py, test_api_t10_*.py, test_api_t9_packaging.py,
      tools/t10/test_verify_T10.py): 0 failed, 0 skipped
  H1  results current: results/T10/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T10: PASS" only if all pass.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T10"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (T10 prompt, PLAN 8.11, carry-overs; never loosened, PLAN 11.0 rule 4)
PARSE_FILES_MIN = 50             # T10 prompt
IMPULSE_TOL = 0.005              # T10 prompt: total impulse <= 0.5 %
FUZZ_MIN = 1000                  # T10 prompt: 1,000 mutated files
FUZZ_KINDS = ("eng", "rse", "tc")
FUZZ_TIME_S = 2.0
FUZZ_IMPORT_MIN = 200
LICENCE_CLASSES = ("PD", "free", "other", "unknown")
DATA_SOURCES = ("cert", "mfr", "user", "unknown")
TC_HOST = "www.thrustcurve.org"
REQ_GAP_S = 1.0                  # ADR-010
IDS_PER_REQUEST = 20             # ADR-010
MAX_ATTEMPTS = 3                 # ADR-010
CANCEL_MS = 200.0                # carry-over
CANCEL_SAMPLES_MIN = 5
PAGE_SWITCH_MS = 150.0           # PLAN 8.11, carry-over
SWITCH_SAMPLES_MIN = 6
OVERLAY_MAX = 6                  # MOT-03
GENERIC_CLASSES = ("H", "J", "M")
GENERIC_LABEL = "generic - not a real product"
GENERIC_IMPULSE_TOL = 0.001
JOB_KINDS = ("thrustcurve.download", "motors.reindex", "motors.import")
UI_JOB_KINDS = ("motors.import", "motors.reindex")
NET_REFUSALS = {"switch_off": "ONLINE_OFF", "no_grant": "NO_GRANT", "unknown_button": "UNKNOWN_BUTTON",
                "foreign_host": "HOST_NOT_ALLOWED", "plain_http": "TLS_REQUIRED", "redirect": "REDIRECT_REFUSED",
                "switch_off_mid_job": "ONLINE_OFF"}
NET_MODULES = ("urllib.request", "http.client", "socket", "ssl", "requests", "httpx", "urllib3", "aiohttp")
# ADR-003 rule 2 forbids sockets to non-loopback addresses, not the loopback server itself: these
# modules may import socket (and nothing else of NET_MODULES), each for the reason given
SOCKET_LOOPBACK_ONLY = {"api/server.py": "the sidecar's HTTP server on 127.0.0.1 (T2)",
                        "api/ws.py": "the sidecar's WebSocket on 127.0.0.1 (T6)",
                        "flight/rocketpy_adapter.py": "blocks and counts outbound connections during RocketPy calls (T3, verify_T3 F10)"}
PERSONAL_FIELDS = ("email", "password", "user", "username", "name", "path", "project", "machine", "host")
ENGINE_SOURCE = "laptop"
UI_SOURCE = "webview2"
UX_IDS = ("UX-ML1", "UX-ML2", "UX-ML3", "SET-06")
SHOTS = [(p, t, th) for p, t in (("motor-library", "Browse"), ("motor-library", "Compare"), ("motor-library", "Inspector"),
                                 ("settings", "Online data")) for th in ("dark", "light")]
PAGE_FILES = ("motor_library.js", "motor_library_browse.js", "motor_library_compare.js", "motor_library_configs.js")
COLOUR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
ENGINE_MATH_RE = re.compile(r"total_impulse_Ns\s*=|impulse\s*\+=|\btrapz\b|0\.5\s*\*\s*\(\s*\w+\[i\s*\+\s*1\]|Math\.log2\(|\bmotorClass\(|2\.5\s*\*\s*2\s*\*\*")
OPEN_ISSUES = ("KNSB", "KNDX", "sigma_p", "Mukunda", "Shigley", "Landsbaum", "Rao")
RUN_HINT = "laptop: tools\\run_T10.ps1 -Stage all"


def load(rel: str):
    p = OUT / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(d, source: str, what: str):
    if not d:
        return False, f"{what} not measured yet ({RUN_HINT})"
    if not counts(d, source):
        return False, f"{what} measured in {d.get('source')!r}, needs {source!r}"
    return True, ""


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _int(x) -> int:
    v = _num(x)
    return int(v) if math.isfinite(v) else -1


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v <= tol


def _rel(ours, ref) -> float:
    a, b = _num(ours), _num(ref)
    return abs(a - b) / abs(b) if math.isfinite(a) and math.isfinite(b) and b != 0 else math.nan


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n])


# ----------------------------------------------------------------------------- download and library

def l1(lib):
    ok, why = need(lib, ENGINE_SOURCE, "download and parse")
    if not ok:
        return False, why
    probs = []
    if lib.get("fixture") is not False:
        probs.append("the parsed files are fixtures, not a real download")
    if lib.get("origin") != "button:thrustcurve.download":
        probs.append(f"download origin {lib.get('origin')!r}, not the Download button")
    rows = [r for r in lib.get("sample") or [] if isinstance(r, dict)]
    if len(rows) < PARSE_FILES_MIN:
        probs.append(f"{len(rows)} files parsed (need >= {PARSE_FILES_MIN})")
    if lib.get("parse_errors"):
        probs.append(f"{len(lib['parse_errors'])} files did not parse: {str(lib['parse_errors'][0])[:80]}")
    fmts = {r.get("format") for r in rows}
    if not {"RASP", "RockSim"} <= fmts:
        probs.append(f"formats parsed {sorted(map(str, fmts))} (need RASP and RockSim)")
    bad, worst = [], 0.0
    for r in rows:
        if not str(r.get("data_url", "")).startswith(f"https://{TC_HOST}/"):
            bad.append(f"{r.get('simfile_id')}: dataUrl {str(r.get('data_url'))[:40]!r}")
            continue
        if not (_num(r.get("tc_samples")) >= 2):
            bad.append(f"{r.get('simfile_id')}: no ThrustCurve points to compare with")
            continue
        rel = _rel(r.get("our_impulse_Ns"), r.get("tc_impulse_Ns"))
        if not math.isfinite(rel) or abs(_rel(r.get("our_impulse_Ns"), r.get("tc_impulse_Ns")) - _num(r.get("rel"))) > 1e-9:
            bad.append(f"{r.get('simfile_id')}: relative difference not as recorded")
            continue
        worst = max(worst, rel)
        if rel > IMPULSE_TOL:
            bad.append(f"{r.get('simfile_id')} ({r.get('format')}): {rel:.3%} > {IMPULSE_TOL:.1%}")
        if "catalogue_impulse_Ns" not in r:
            bad.append(f"{r.get('simfile_id')}: catalogue impulse not recorded")
    probs += bad
    if probs:
        return _fail(probs)
    cat = [abs(_rel(r.get("our_impulse_Ns"), r.get("catalogue_impulse_Ns"))) for r in rows if _num(r.get("catalogue_impulse_Ns")) > 0]
    cat = [c for c in cat if math.isfinite(c)]
    within = sum(1 for c in cat if c <= IMPULSE_TOL)
    return True, (f"{len(rows)} files ({', '.join(sorted(fmts))}): worst {worst:.3%} vs <= {IMPULSE_TOL:.1%} against ThrustCurve's parse of "
                  f"the same file; catalogue (not gated): {within} of {len(cat)} within 0.5 %, worst {max(cat) if cat else math.nan:.1%}")


def c1(lib):
    ok, why = need(lib, ENGINE_SOURCE, "licence fields")
    if not ok:
        return False, why
    man = lib.get("manifest") or {}
    files = [f for f in man.get("files") or [] if isinstance(f, dict)]
    probs = []
    if not files:
        probs.append("manifest lists no files")
    if _int(man.get("cached_files")) != len(files):
        probs.append(f"{man.get('cached_files')} files in the cache folder, {len(files)} in the manifest")
    for f in files:
        sid = f.get("simfile_id")
        if f.get("licence") not in LICENCE_CLASSES:
            probs.append(f"{sid}: licence {f.get('licence')!r}")
        if f.get("data_source") not in DATA_SOURCES:
            probs.append(f"{sid}: data source {f.get('data_source')!r}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(f.get("sha256", ""))) or not _num(f.get("size")) > 0:
            probs.append(f"{sid}: SHA-256 or size missing")
        if not str(f.get("data_url", "")).startswith(f"https://{TC_HOST}/"):
            probs.append(f"{sid}: dataUrl missing")
        if f.get("inspector_licence") != f.get("licence") or f.get("inspector_source") != f.get("data_source"):
            probs.append(f"{sid}: inspector shows {f.get('inspector_licence')!r}/{f.get('inspector_source')!r}")
    if probs:
        return _fail(probs, 3)
    counts = {}
    for f in files:
        counts[f["licence"]] = counts.get(f["licence"], 0) + 1
    return True, f"{len(files)} files, each with licence and source (inspector the same): " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))


def f1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "fuzz")
    if not ok:
        return False, why
    fz = eng.get("fuzz") or {}
    probs, parts = [], []
    for kind in FUZZ_KINDS:
        r = fz.get(kind) or {}
        n = _int(r.get("inputs"))
        if n < FUZZ_MIN:
            probs.append(f"{kind}: {n} inputs (need >= {FUZZ_MIN})")
        if r.get("other_exceptions") != 0:
            probs.append(f"{kind}: {r.get('other_exceptions')} crashes ({str(r.get('example'))[:80]})")
        if r.get("timeouts") != 0 or not _le(r.get("slowest_s"), FUZZ_TIME_S):
            probs.append(f"{kind}: {r.get('timeouts')} inputs over {FUZZ_TIME_S:g} s (slowest {r.get('slowest_s')})")
        if _int(r.get("accepted")) + _int(r.get("typed_errors")) != n:
            probs.append(f"{kind}: accepted + typed errors != inputs")
        parts.append(f"{kind} {n}")
    li = fz.get("library_import") or {}
    if _int(li.get("inputs")) < FUZZ_IMPORT_MIN or li.get("crashed") != 0 or li.get("index_consistent") is not True:
        probs.append(f"library import of mutated files: {li}")
    if probs:
        return _fail(probs)
    return True, f"{', '.join(parts)} mutated inputs, 0 crashes, 0 over {FUZZ_TIME_S:g} s; library import of {li.get('inputs')} files consistent"


def _excepted_only(cap: dict) -> tuple[int, int]:
    return _int(cap.get("app_events_not_excepted")), _int(cap.get("app_dns_not_excepted"))


def o1(cap, tour):
    probs = []
    if not cap:
        return False, f"capture with the switch off not run ({RUN_HINT})"
    if cap.get("task") != "T10" or cap.get("mode") != "app":
        probs.append(f"capture {cap.get('task')}/{cap.get('mode')}, not T10/app")
    if cap.get("etw_ok") is not True:
        probs.append("ETW capture did not run")
    ev, dns = _excepted_only(cap)
    if ev != 0 or dns != 0:
        probs.append(f"{ev} app network events and {dns} DNS queries outside the named exceptions: "
                     + str([a.get("address") for a in cap.get("app_remote_addresses") or []][:3]))
    if not _int(cap.get("app_events_loopback")) > 0:
        probs.append("no loopback traffic seen (attribution unproven)")
    if _int(cap.get("network", {}).get("default_routes")) < 1:
        probs.append("no default route during the capture (Wi-Fi off proves little)")
    t = (tour or {}).get("tour") or {}
    if "motor-library" not in (t.get("pages") or []):
        probs.append("the tour did not visit the Motor Library")
    if t.get("online_enabled_at_start") is not False:
        probs.append(f"master switch at the start: {t.get('online_enabled_at_start')!r}")
    att = t.get("download_attempt") or {}
    if att.get("code") != "ONLINE_OFF":
        probs.append(f"Download attempt with the switch off answered {att}")
    if t.get("net_requests") != 0:
        probs.append(f"rocketstudio.net logged {t.get('net_requests')} requests")
    if probs:
        return _fail(probs)
    exc = ", ".join(f"{x.get('id')} {x.get('events')}/{x.get('dns')}" for x in cap.get("exceptions_applied") or []) or "none"
    return True, (f"0 events and 0 DNS queries outside named exceptions (excepted: {exc}); {cap.get('app_events_loopback')} loopback events; "
                  f"switch off, Download refused (ONLINE_OFF), 0 requests")


def o2(cap, rep):
    if not cap or not rep:
        return False, f"capture of the download with the switch on not run ({RUN_HINT})"
    probs = []
    if cap.get("task") != "T10" or cap.get("mode") != "download":
        probs.append(f"capture {cap.get('task')}/{cap.get('mode')}, not T10/download")
    if cap.get("etw_ok") is not True:
        probs.append("ETW capture did not run")
    names = [str(d.get("name", "")) for d in cap.get("app_dns_names") or []]
    other = [n for n in names if not n.startswith(TC_HOST + " ") and "[EX-" not in n]
    if other:
        probs.append(f"DNS names other than {TC_HOST}: {other[:3]}")
    rem = [str(a.get("address", "")) for a in cap.get("app_remote_addresses") or []]
    not_sidecar = [a for a in rem if "[EX-" not in a and "rocketstudio-sidecar" not in a]
    if not_sidecar:
        probs.append(f"connections not from the sidecar: {not_sidecar[:3]}")
    d = rep.get("download") or {}
    if d.get("origin") != "button:thrustcurve.download" or d.get("state") != "done":
        probs.append(f"download {d.get('origin')!r} ended {d.get('state')!r}")
    if rep.get("online_enabled_during") is not True or rep.get("online_enabled_after") is not False:
        probs.append(f"switch during {rep.get('online_enabled_during')!r}, after {rep.get('online_enabled_after')!r}")
    if rep.get("errors"):                 # round 3: a status route error (500) stopped the tour following the job
        probs.append(f"download tour errors: {[str(e)[:120] for e in rep['errors'][:3]]}")
    nl = rep.get("net_log") or {}
    hosts = set(nl.get("hosts") or [])
    if hosts != {TC_HOST} or not _int(nl.get("requests")) > 0:
        probs.append(f"net log: {nl.get('requests')} requests to {sorted(hosts)}")
    if probs:
        return _fail(probs)
    return True, (f"{nl.get('requests')} requests to {TC_HOST} only, {nl.get('bytes_sent')} B sent, {nl.get('bytes_received')} B received; "
                  f"DNS {sorted(set(n.split(' ')[0] for n in names))}; sidecar only; started by the button, switch off afterwards")


def n1(eng, root: Path = ROOT):
    probs = choke_point_problems(root)
    ok, why = need(eng, ENGINE_SOURCE, "network refusals")
    if not ok:
        probs.append(why)
    else:
        net = eng.get("net") or {}
        if net.get("default_off") is not True:
            probs.append("master switch not OFF on a new data folder")
        ref = net.get("refusals") or {}
        for k, code in NET_REFUSALS.items():
            if ref.get(k) != code:
                probs.append(f"{k}: {ref.get(k)!r} (expected {code})")
        if net.get("requests_while_refused") != 0:
            probs.append(f"{net.get('requests_while_refused')} requests sent while refusing")
    if probs:
        return _fail(probs)
    return True, f"only rocketstudio.net touches the network; only the Download route asks for a grant; {len(NET_REFUSALS)} refusals, 0 requests"


def choke_point_problems(root: Path) -> list[str]:
    probs = []
    pkg = root / "engine" / "rocketstudio"
    imp = re.compile(r"^\s*(?:import\s+([\w.]+)|from\s+([\w.]+)\s+import\s+([\w, ]+))", re.M)
    for f in sorted(pkg.rglob("*.py")):
        rel = f.relative_to(pkg).as_posix()
        if rel.startswith("net/"):
            continue
        src = f.read_text(encoding="utf-8")
        for m in imp.finditer(src):
            mod = m.group(1) or m.group(2) or ""
            names = [n.strip() for n in (m.group(3) or "").split(",")]
            full = [mod] + [f"{mod}.{n}" for n in names if n]
            for bad in NET_MODULES:
                if bad == "socket" and rel in SOCKET_LOOPBACK_ONLY:
                    continue
                if any(x == bad or x.startswith(bad + ".") for x in full):
                    probs.append(f"{rel} imports {bad}")
    callers = []
    for f in sorted(pkg.rglob("*.py")):
        rel = f.relative_to(pkg).as_posix()
        if rel.startswith("net/"):
            continue
        if re.search(r"\bgrant_for_button\(", f.read_text(encoding="utf-8")):
            callers.append(rel)
    if callers != ["api/t10.py"]:
        probs.append(f"grant_for_button called from {callers} (only api/t10.py)")
    return probs


def a1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "API use")
    if not ok:
        return False, why
    c = eng.get("client") or {}
    reqs = [r for r in c.get("requests") or [] if isinstance(r, dict)]
    probs = []
    paths = [r.get("path") for r in reqs]
    if not paths or paths[0] != "/api/v1/metadata.json" or "/api/v1/search.json" not in paths or "/api/v1/download.json" not in paths:
        probs.append(f"request order {paths[:4]}")
    else:
        first_dl = paths.index("/api/v1/download.json")
        if any(p != "/api/v1/download.json" for p in paths[first_dl:]) or any(p != "/api/v1/search.json" for p in paths[1:first_dl]):
            probs.append("searches and downloads interleave")
    gaps = [_num(r.get("gap_s")) for r in reqs[1:]]
    if not gaps or min(gaps) < REQ_GAP_S:
        probs.append(f"smallest gap between requests {min(gaps) if gaps else None} s (>= {REQ_GAP_S:g})")
    dl = [r for r in reqs if r.get("path") == "/api/v1/download.json"]
    if any(_int(r.get("ids")) < 1 or _int(r.get("ids")) > IDS_PER_REQUEST for r in dl):
        probs.append(f"download requests with {[r.get('ids') for r in dl]} IDs (<= {IDS_PER_REQUEST})")
    if any(r.get("data") != "both" for r in dl):
        probs.append("a download request without data 'both'")
    keys = {k.lower() for r in reqs for k in r.get("body_keys") or []}
    bad = sorted(k for k in keys if k in PERSONAL_FIELDS)
    if bad:
        probs.append(f"personal fields sent: {bad}")
    rt = c.get("retry") or {}
    if _int(rt.get("max_attempts")) != MAX_ATTEMPTS or rt.get("retry_after_honoured") is not True or rt.get("gave_up_cleanly") is not True:
        probs.append(f"retry behaviour {rt}")
    ua = str(c.get("user_agent", ""))
    if "<APP_NAME>" not in ua and not re.search(r"\w+/\d", ua):
        probs.append(f"User-Agent {ua!r}")
    if probs:
        return _fail(probs)
    return True, (f"{len(reqs)} requests (metadata, {paths.count('/api/v1/search.json')} searches, {len(dl)} downloads <= {IDS_PER_REQUEST} IDs, data both); "
                  f"smallest gap {min(gaps):.2f} s; {MAX_ATTEMPTS} attempts with Retry-After; body keys {sorted(keys)}")


def i1(inst, root: Path = ROOT):
    probs = []
    ok, why = need(inst, ENGINE_SOURCE, "installer scan")
    if not ok:
        probs.append(why)
    else:
        if not _int(inst.get("files_scanned")) > 100:
            probs.append(f"{inst.get('files_scanned')} files scanned in the bundle")
        for k in ("thrustcurve_markers", "cache_dirs", "foreign_motor_files"):
            if inst.get(k):
                probs.append(f"{k}: {inst[k][:3]}")
        if inst.get("generic_motor_files") is None or len(inst.get("generic_motor_files")) < 3:
            probs.append(f"generic motor files in the bundle: {inst.get('generic_motor_files')}")
    spec = (root / "app/sidecar/rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    if not re.search(r"data[/\\\\]+motors|['\"]motors['\"]", spec):
        probs.append("the sidecar spec does not bundle data/motors")
    lic = (root / "docs/licences.md").read_text(encoding="utf-8")
    row = next((ln for ln in lic.splitlines() if ln.startswith("| ThrustCurve")), "")
    snap = (inst or {}).get("bundled_snapshot")
    if (inst or {}).get("licence_text_dirs") and not (snap and snap.get("ok") is True):
        probs.append(f"ThrustCurve licence folder {inst['licence_text_dirs'][:1]} without a checked snapshot")
    if snap:
        if not (snap.get("ok") is True and str(snap.get("dir", "")).endswith("data/motors/thrustcurve")):
            probs.append(f"the ThrustCurve.org snapshot in the bundle fails its check: {(snap.get('problems') or ['not checked'])[:3]}")
        if "Bundled with ThrustCurve.org's written permission" not in row:
            probs.append("docs/licences.md ThrustCurve row does not say 'Bundled with ThrustCurve.org's written permission'")
    elif "Downloaded at runtime, not bundled" not in row and "Bundled with ThrustCurve.org's written permission" not in row:
        probs.append("docs/licences.md ThrustCurve row says neither 'Downloaded at runtime, not bundled' nor 'Bundled with ThrustCurve.org's written permission'")
    if probs:
        return _fail(probs)
    if snap:
        return True, (f"{inst.get('files_scanned')} bundle files: no ThrustCurve cache or marker outside the permitted snapshot, no other "
                      f"third-party .eng/.rse; snapshot {snap.get('files')} files / {snap.get('records')} motors ({str(snap.get('snapshot_utc'))[:10]}) "
                      f"checked against its licence manifest and permission; {len(inst.get('generic_motor_files'))} generic motor files; spec and licence row agree")
    return True, (f"{inst.get('files_scanned')} bundle files: no ThrustCurve cache or marker, no third-party .eng/.rse; "
                  f"{len(inst.get('generic_motor_files'))} generic motor files; spec and licence row agree")


# ----------------------------------------------------------------------------- motors

def g1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "generic motors")
    if not ok:
        return False, why
    rows = [r for r in eng.get("generic") or [] if isinstance(r, dict)]
    probs = []
    classes = sorted(str(r.get("class")) for r in rows)
    if classes != sorted(GENERIC_CLASSES):
        probs.append(f"classes {classes} (need {list(GENERIC_CLASSES)})")
    for r in rows:
        n = r.get("name")
        if r.get("class") != r.get("class_from_curve"):
            probs.append(f"{n}: class {r.get('class')} vs units.motor_class {r.get('class_from_curve')}")
        if r.get("label_in_file") is not True or r.get("label_in_record") is not True:
            probs.append(f"{n}: '{GENERIC_LABEL}' missing from the file or the record")
        if r.get("badge") != "ESTIMATE" or not str(r.get("thermo_source", "")).strip():
            probs.append(f"{n}: badge {r.get('badge')!r}, thermo source {r.get('thermo_source')!r}")
        if not str(r.get("inputs_file", "")).startswith("data/motors/generic/"):
            probs.append(f"{n}: inputs not kept in data/motors/generic ({r.get('inputs_file')})")
        fr = r.get("fresh") or {}
        for kind in ("eng", "rse"):
            k = fr.get(kind) or {}
            if k.get("header_ok") is not True or k.get("points_ok") is not True:
                probs.append(f"{n}: fresh {kind} differs from the shipped file ({k.get('detail')})")
        if not _le(fr.get("impulse_rel"), GENERIC_IMPULSE_TOL):
            probs.append(f"{n}: fresh impulse differs by {fr.get('impulse_rel')}")
    if probs:
        return _fail(probs)
    return True, ("; ".join(f"{r['name']} {r['designation']}" for r in rows)
                  + f": labelled, ESTIMATE with the thermo source; fresh solve reproduces the shipped .eng and .rse")


def m1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "solved motors")
    if not ok:
        return False, why
    s = eng.get("solved_motor") or {}
    want = {"appears": True, "from_values_equal": True, "estimate": True, "stale_shown": True, "absent_hidden": True,
            "not_recomputed": True}
    probs = [f"{k}: {s.get(k)!r}" for k, v in want.items() if s.get(k) is not v]
    if not str(s.get("thermo_source", "")).strip():
        probs.append("thermo source not named")
    if probs:
        return _fail(probs)
    return True, f"project motor {s.get('designation')} appears with the solid result's numbers, ESTIMATE, {s.get('thermo_source')}; stale shown; absent hidden"


def k1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "motor configurations")
    if not ok:
        return False, why
    c = eng.get("configs") or {}
    probs = []
    if c.get("one_place") != "modules.motor_library.inputs.configurations":
        probs.append(f"configurations kept in {c.get('one_place')!r}")
    if not _le(c.get("cluster_impulse_rel"), 1e-12):
        probs.append(f"cluster impulse vs count x motor: {c.get('cluster_impulse_rel')}")
    for k in ("cluster_class_ok", "plugged_ok", "negative_delay_refused", "unlisted_delay_warned", "per_stage_ok",
              "stale_dependent", "stale_from_solid", "undo_clears"):
        if c.get(k) is not True:
            probs.append(f"{k}: {c.get(k)!r}")
    if probs:
        return _fail(probs)
    return True, "one place in the project; clusters, per-stage, delays incl. plugged; stale to dependents and from the solid motor; undo clears"


def e1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "classes")
    if not ok:
        return False, why
    c = eng.get("classes") or {}
    probs = []
    if not _int(c.get("records")) >= 3 or c.get("mismatches") != 0:
        probs.append(f"{c.get('mismatches')} class mismatches in {c.get('records')} records")
    if c.get("implementation") != "rocketstudio.units.format.motor_class":
        probs.append(f"class from {c.get('implementation')!r}")
    ov = c.get("overlay") or {}
    if _int(ov.get("max")) != OVERLAY_MAX or ov.get("six_ok") is not True or ov.get("seventh_refused") is not True:
        probs.append(f"compare tray {ov}")
    if probs:
        return _fail(probs)
    return True, f"{c.get('records')} records, 0 class mismatches (units.motor_class); compare tray 6, 7th refused"


def j1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "jobs")
    if not ok:
        return False, why
    j = eng.get("jobs") or {}
    probs, parts = [], []
    if j.get("through") != "sidecar job system":
        probs.append(f"measured through {j.get('through')!r}")
    for kind in JOB_KINDS:
        k = j.get(kind) or {}
        if (k.get("finished") or {}).get("state") != "done":
            probs.append(f"{kind}: run to the end gave {k.get('finished')}")
        ms = [x for x in k.get("cancel_ms") or [] if isinstance(x, (int, float))]
        if len(ms) < CANCEL_SAMPLES_MIN:
            probs.append(f"{kind}: {len(ms)} cancel samples (need >= {CANCEL_SAMPLES_MIN})")
            continue
        if max(ms) > CANCEL_MS:
            probs.append(f"{kind}: cancel worst {max(ms):.0f} ms > {CANCEL_MS:g}")
        if k.get("ended") != "cancelled" or k.get("unchanged_after_cancel") is not True or k.get("staging_left") != 0:
            probs.append(f"{kind}: ended {k.get('ended')!r}, unchanged {k.get('unchanged_after_cancel')!r}, staging left {k.get('staging_left')!r}")
        parts.append(f"{kind} {max(ms):.0f} ms")
    if probs:
        return _fail(probs)
    return True, "; ".join(parts) + f" (worst of >= {CANCEL_SAMPLES_MIN}) vs <= {CANCEL_MS:g} ms; nothing stored after a cancel"


# ----------------------------------------------------------------------------- UI

def u1(ui):
    ok, why = need(ui, UI_SOURCE, "page run")
    if not ok:
        return False, why
    cov = ui.get("coverage") or {}
    probs = []
    for i in UX_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(not x.get("ok") for x in a):
            probs.append(f"{i}: " + "; ".join(str(x.get("name"))[:60] for x in a if not x.get("ok"))[:120])
    if probs:
        return _fail(probs)
    return True, f"{len(UX_IDS)} IDs, {sum(len(cov[i]) for i in UX_IDS)} assertions, 0 failed"


def s2(ui):
    ok, why = need(ui, UI_SOURCE, "screenshots")
    if not ok:
        return False, why
    shots = {(s.get("page"), s.get("tab"), s.get("theme")): s for s in ui.get("screenshots") or []}
    probs = []
    for key in SHOTS:
        s = shots.get(key)
        if not s:
            probs.append(f"missing {key[0]} {key[1]} {key[2]}")
            continue
        f = OUT / "ui" / str(s.get("file"))
        if not (f.is_file() and f.stat().st_size > 5000):
            probs.append(f"{s.get('file')} not on disk")
        if (s.get("w"), s.get("h")) != (1536, 864):
            probs.append(f"{s.get('file')}: {s.get('w')}x{s.get('h')}")
        if s.get("console_errors") or s.get("overflow_x"):
            probs.append(f"{s.get('file')}: {len(s.get('console_errors') or [])} console errors, overflow {s.get('overflow_x')}")
    if ui.get("all_console_errors"):
        probs.append(f"{len(ui['all_console_errors'])} console errors in the run: {str(ui['all_console_errors'][0])[:80]}")
    ext = (ui.get("requests") or {}).get("external")
    if ext is None or ext:
        probs.append(f"external requests: {ext}")
    if probs:
        return _fail(probs)
    return True, f"{len(SHOTS)} screenshots at 1536x864, 0 console errors, no overflow, 0 external requests"


def p2(ui):
    ok, why = need(ui, UI_SOURCE, "page switch and cancel")
    if not ok:
        return False, why
    perf = ui.get("perf") or {}
    probs = []
    sw = [x for x in perf.get("page_switch_during_job_ms") or [] if isinstance(x, (int, float))]
    if len(sw) < SWITCH_SAMPLES_MIN:
        probs.append(f"{len(sw)} page switches during a job (need >= {SWITCH_SAMPLES_MIN})")
    elif not max(sw) < PAGE_SWITCH_MS:
        probs.append(f"page switch during a job worst {max(sw):.0f} ms >= {PAGE_SWITCH_MS:g}")
    canc = perf.get("ui_cancel_ms") or {}
    for kind in UI_JOB_KINDS:
        v = [x for x in canc.get(kind) or [] if isinstance(x, (int, float))]
        if not v:
            probs.append(f"no UI cancel of {kind}")
        elif max(v) > CANCEL_MS:
            probs.append(f"UI cancel of {kind} {max(v):.0f} ms > {CANCEL_MS:g}")
    ov = perf.get("overlay") or {}
    if ov.get("component") != "uPlot" or not (1 <= _int(ov.get("series")) <= OVERLAY_MAX):
        probs.append(f"overlay {ov}")
    if probs:
        return _fail(probs)
    return True, (f"page switch during a job worst {max(sw):.0f} ms vs < {PAGE_SWITCH_MS:g}; UI cancel "
                  + ", ".join(f"{k} {max(canc[k]):.0f} ms" for k in UI_JOB_KINDS) + f"; overlay uPlot {ov.get('series')} series")


def t1(ui):
    ok, why = need(ui, UI_SOURCE, "stale test")
    if not ok:
        return False, why
    s = ui.get("stale") or {}
    probs = [f"{k}: {s.get(k)!r}" for k in ("library_stale_after_change", "dependent_stale_after_change", "cleared_after_solve") if s.get(k) is not True]
    if probs:
        return _fail(probs)
    return True, "configuration change -> Motor Library and its dependent Stale; solve clears"


def b1(ui):
    ok, why = need(ui, UI_SOURCE, "badges")
    if not ok:
        return False, why
    b = ui.get("badges") or {}
    probs = [f"{k}: {b.get(k)!r}" for k in ("solved_estimate", "solved_thermo_source", "generic_label", "downloaded_licence",
                                            "downloaded_source", "imported_licence") if b.get(k) is not True]
    if probs:
        return _fail(probs)
    return True, "ESTIMATE and thermo source on solved motors; generic label; licence and source in the inspector"


# ----------------------------------------------------------------------------- code

def page_problems(pages_dir: Path, css_dir: Path) -> list[str]:
    probs = []
    for name in PAGE_FILES:
        f = pages_dir / name
        if not f.is_file():
            probs.append(f"{name} missing")
            continue
        code = "\n".join(ln for ln in f.read_text(encoding="utf-8").splitlines() if not ln.strip().startswith("//"))
        if COLOUR_RE.search(code):
            probs.append(f"{name}: colour literal in the page code")
        if re.search(r"\bfetch\(|XMLHttpRequest|new WebSocket", code):
            probs.append(f"{name}: network call outside api.js")
        if ENGINE_MATH_RE.search(code):
            probs.append(f"{name}: impulse or class arithmetic in the page")
    main = pages_dir / "motor_library.js"
    if main.is_file() and "pageFrame(" not in main.read_text(encoding="utf-8"):
        probs.append("motor_library.js: not built on pageFrame")
    used = "\n".join((pages_dir / n).read_text(encoding="utf-8") for n in PAGE_FILES if (pages_dir / n).is_file())
    if "components/plot.js" not in used:
        probs.append("line plots do not use the shared uPlot component")
    if re.search(r"uPlot\(|Plotly\.", used):
        probs.append("a chart library is called directly from a page")
    for css in sorted(css_dir.glob("*.css")):
        if css.name == "tokens.css":
            continue
        for n, ln in enumerate(css.read_text(encoding="utf-8").splitlines(), 1):
            if COLOUR_RE.search(ln.split("/*")[0]):
                probs.append(f"{css.name}:{n} colour literal outside tokens.css")
    return probs


def k2(root: Path = ROOT):
    probs = page_problems(root / "app/ui/shell/js/pages", root / "app/ui/shell/css")
    if probs:
        return _fail(probs)
    return True, "pageFrame + shared components; uPlot component for lines; 0 colour literals outside tokens.css; no engine arithmetic"


def doc_problems(root: Path) -> list[str]:
    probs = []
    adr = sorted((root / "docs/adr").glob("ADR-010-*.md"))
    text = adr[0].read_text(encoding="utf-8") if adr else ""
    if "Status: Accepted" not in text:
        probs.append("ADR-010 missing or not accepted")
    for word in ("metadata.json", "search.json", "download.json", "1.0 s", "manifest.json", "licence", "Retry-After", "never bundled"):
        if word.lower() not in text.lower():
            probs.append(f"ADR-010 does not state {word!r}")
    issues = root / "docs/open_data_issues.md"
    itext = issues.read_text(encoding="utf-8") if issues.is_file() else ""
    for word in OPEN_ISSUES:
        if word not in itext:
            probs.append(f"open data issue not listed: {word}")
    for n in range(1, 8):
        if not re.search(rf"^\|\s*{n}\s*\|", itext, re.M):
            probs.append(f"open data issue {n} no longer in the table")
    ex = json.loads((root / "shared/offline_exceptions.json").read_text(encoding="utf-8"))
    ids = [e.get("id") for e in ex.get("exceptions") or []]
    if ids != ["EX-01"]:
        status = (root / "STATUS.md").read_text(encoding="utf-8")
        plan = (root / "PLAN.md").read_text(encoding="utf-8") if (root / "PLAN.md").is_file() else ""
        for i in ids[1:]:
            if not re.search(rf"Decision.*{i}|{i}.*owner", status):
                probs.append(f"named exception {i} has no STATUS decision line")
            if i not in plan:                                  # PLAN's exception list first, never silently
                probs.append(f"named exception {i} is not in PLAN.md")
    return probs


def exception_ids(root: Path = ROOT) -> list[str]:
    ex = json.loads((root / "shared/offline_exceptions.json").read_text(encoding="utf-8"))
    return [str(e.get("id")) for e in ex.get("exceptions") or []]


def d1(root: Path = ROOT):
    probs = doc_problems(root)
    if probs:
        return _fail(probs)
    ids = exception_ids(root)
    return True, (f"ADR-010 accepted (API, politeness, cache, licence, never bundled); open data issues 1-7 open; "
                  f"named exceptions {', '.join(ids)} (each in PLAN and a STATUS decision line)")


def script_problems(root: Path) -> list[str]:
    probs = []
    ps = root / "tools/run_T10.ps1"
    src = ps.read_text(encoding="utf-8") if ps.is_file() else ""
    if not src:
        return ["tools/run_T10.ps1 missing"]
    body = src.split("function Stage-Push", 1)[1].split("\nfunction ", 1)[0] if "function Stage-Push" in src else ""
    if not body:
        probs.append("run_T10.ps1 has no Stage-Push")
    if "--autostash" in body:
        probs.append("the push step still uses git rebase --autostash")
    if "git status --porcelain" not in body or "git stash" in body.replace("git stash list", ""):
        probs.append("the push step does not list local changes with git status --porcelain, or stashes them")
    if "$ErrorActionPreference = 'Continue'" not in body:
        probs.append("the push step does not keep git's stderr from aborting under PowerShell 5.1")
    e2e = root / "tools/t10/e2e_T10.cjs"
    es = e2e.read_text(encoding="utf-8") if e2e.is_file() else ""
    if not es:
        probs.append("tools/t10/e2e_T10.cjs missing")
    else:
        if "( \\\\(\\\\d+\\\\))?" not in es:
            probs.append("e2e does not accept the sidecar's ' (n)' file-name suffix")
        if "homedir()" not in es or '"~"' not in es:
            probs.append("e2e does not keep the home folder out of results")
    return probs


def w1(root: Path = ROOT):
    probs = script_problems(root)
    if probs:
        return _fail(probs)
    return True, "push step without autostash, local changes listed and committed or reported; e2e accepts ' (n)' and writes '~'"


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def t2():
    unit = ROOT / "engine/tests/unit"
    tests = sorted(str(p) for pat in ("test_motors_*.py", "test_net_*.py", "test_api_t10_*.py", "test_api_t9_packaging.py")
                   for p in unit.glob(pat))
    if len(tests) < 5:
        return False, f"only {len(tests)} T10 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t10/test_verify_T10.py")], "t10")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T10 import code_hash
    if not m:
        return False, f"results/T10/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def main() -> int:
    eng, lib, inst, ui, m = load("engine.json"), load("library.json"), load("installer.json"), load("ui/e2e.json"), load("metrics.json")
    cap_off, tour = load("logs/offline/offline_check_app.json"), load("logs/offline/tour_report.json")
    cap_on, dl = load("logs/offline/offline_check_download.json"), load("logs/offline/download_report.json")
    checks = [
        ("L1 parse 50 downloaded files, total impulse vs ThrustCurve (<= 0.5 %)", lambda: l1(lib)),
        ("C1 licence and source for every downloaded file", lambda: c1(lib)),
        ("F1 fuzz 1,000 mutated motor files per format, 0 crashes", lambda: f1(eng)),
        ("O1 0 packets with the master switch off", lambda: o1(cap_off, tour)),
        ("O2 what a download sends with the switch on (recorded)", lambda: o2(cap_on, dl)),
        ("N1 one network choke point, switch default OFF, refusals", lambda: n1(eng)),
        ("A1 ThrustCurve API use as in ADR-010", lambda: a1(eng)),
        ("I1 nothing third-party in the installer", lambda: i1(inst)),
        ("G1 three generic solved motors H, J, M", lambda: g1(eng)),
        ("M1 our solved motors appear automatically (MOT-04)", lambda: m1(eng)),
        ("K1 motor configurations: stages, clusters, delays, stale", lambda: k1(eng)),
        ("E1 class from units.motor_class; compare tray of 6", lambda: e1(eng)),
        ("J1 download, re-index and import jobs: cancel <= 200 ms, nothing stored", lambda: j1(eng)),
        ("U1 UX IDs covered by e2e assertions", lambda: u1(ui)),
        ("S2 screenshots Dark and Light, 0 errors, 0 external requests", lambda: s2(ui)),
        ("P2 page switch during a job, UI cancel, uPlot overlay", lambda: p2(ui)),
        ("T1 stale test in the UI", lambda: t1(ui)),
        ("B1 badges and licence in the UI", lambda: b1(ui)),
        ("K2 shared components, tokens only, no engine arithmetic in pages", k2),
        ("D1 ADR-010, open data issues, named exceptions", d1),
        ("W1 laptop script: push without autostash; e2e names", w1),
        ("T2 T10 unit tests", t2),
        ("H1 results current", lambda: h1(m)),
    ]
    ok_all = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T10: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
