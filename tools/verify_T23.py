"""verify_T23: flight extensions (PLAN 11 T23 "Checks first"; PLAN 8.7, 8.11; ADR-023).

Run with the engine venv's Python (tools/verify_T23.ps1). Reads what tools/run_T23.py measured (results/T23/engine.json), the live
downloads (results/T23/online.json) and the page run tools/t23/e2e_T23.cjs (results/T23/ui.json); runs the repository checks and the
unit tests itself. Only source "laptop" (engine.json), "laptop-online" (online.json) and "webview2" (ui.json, the installed app)
count. Runs on Linux carry other source names and never count.
The same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision 2026-12-24,
ADR-020 decision 20; tools/measured_on.py). No limit changed.

Every threshold below was written in the commit "T23: checks", before any engine code (ADR-023). Never loosened (PLAN 11.0 rule 4).

Checks
  B1  RocketPy's published air-brake example (V-FLT-30, FLT-07): our apogee within AIRBRAKE_TOL of the printed value; the same flight
      with the brakes shut goes higher, so the brakes are what is tested
  B2  control laws (FLT-07): the target-apogee law ends within TARGET_TOL of its target; every law in LAWS keeps the deployment within
      0 to 1 and its change within the stated speed limit at every step
  S1  staging against the closed form (FLT-05): >= STAGING_CASES_MIN drag-free multi-stage flights (2 and 3 stages, with and without a
      delay, parallel boosters): apogee and every burnout speed within ANALYTIC_TOL
  S2  staging bookkeeping (FLT-05): at every separation mass within MASS_TOL (relative), position within POS_TOL_M and velocity within
      VEL_TOL_M_S; no stage separates after the next one lights; every dropped part has a track that ends on the ground
  S3  OpenRocket's own three-stage example flown here (dev-only): apogee within OR_TOL of OpenRocket's, >= OR_CONFIGS_MIN configurations
  Z1  designs without stages, pods or boosters: >= UNSTAGED_MIN flights equal the code before T23 bit for bit (both engines)
  D1  pods and boosters (DES-01): mass, centre of mass and motors of a design with pods equal the same parts placed by hand; pod fins count
      once per instance
  G1  KML (FLT-11): >= KML_FILES_MIN exported files valid against the OGC KML 2.2 schema, and a broken file refused by the same validator;
      reading back gives the track within KML_DEG_TOL and KML_ALT_TOL_M
  L1  real altimeter logs (FLT-22, RQ16): every file in validation/flight_ext/logs/sources.json, all MAKERS among them, parsed with its
      maker recognised and no row lost; maximum height within LOG_APOGEE_TOL of what the unit itself states, where it states one
  L2  the same files saved again with semicolons, with decimal commas, with both, and without a header: identical traces, bit for bit
  L3  paired files: the time offset between a low-rate and a high-rate file recovered within half a low-rate sample; rows of both kept
  L4  tracker tracks: GPX and KML landing point within LANDING_TOL_M
  W1  HRRR (FLT-02, RQ24): at >= HRRR_LEVELS_MIN levels temperature within TEMP_TOL_K and wind within WIND_TOL_M_S of an independent decoder
      at the nearest grid point (live file); cached; the flight with it runs with the network blocked
  W2  the same for GFS and ERA5; a sounding and the terrain height arrive, are cached and are flown; the terrain tile equals an
      independent reader within DEM_TOL_M
  W3  refusals: a site outside the HRRR domain gets OUTSIDE_CODE and 0 requests; Online data off gives 0 requests for every button; each
      button's requests go to its own host in BUTTON_HOSTS only (the sounding service has two, hosts_of)
  E1  WMM2025 (FLT-20): all NCEI test values within DECL_TOL_DEG and FIELD_TOL_NT
  E2  Earth model (FLT-08): eastward drift of a drop within CORIOLIS_TOL of the closed form, 0 with it switched off; WGS84 distances within
      GEODESIC_TOL
  A1  avionics export (FLT-21): noise-free traces within SENSOR_TOL of RocketPy's own sensors; noise within NOISE_TOL of its setting; the
      same seed gives the same file
  C1  comparison (FLT-13): a flight against itself differs by 0; a log shifted by a known time is put back within one sample
  T2  simulation table (FLT-14): every row equals the single flight bit for bit; up to date, outdated and aborted set as ADR-023 says;
      the CSV reads back equal
  Q1  sequence of events (FLT-19): all EVENTS_REQUIRED present for a staged flight, in time order, equal to the flight's own times
  M1  module and API: every route in API_FEATURES answered as it should
  X2  the three-stage example (SH-09) opens, solves, has a golden and flies to the ground
  P1  page run: every T23 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests
  P2  page switch < PAGE_SWITCH_MS on every new tab, first and later visits
  P3  contrast as T18 in four themes on every new tab
  P4  keyboard: every control on the new tabs reachable by Tab; the 3-D view turns from the keyboard
  O1  offline capture of the T23 page run on the laptop: 0 packets outside the named exceptions with Online data off
  X1  V-FLT-30: case.yaml and source.md complete, its files as pinned; every log in the repository MIT and as pinned; WMM files present
  K1  network: only rocketstudio.net reaches out, only api/t10.py asks for a grant; the button list equals ADR-003 amendment 3
  Q2  carry-overs: known failures exactly KNOWN_FAILURES; PLAN 8.7 rows frozen at T23; no result in results/T23 from a computer that doesn't count
  U1  T23 unit tests: 0 failed, 0 skipped
  T1  only laptop measurements count
  H2  results current: the code hash in results/T23/metrics.json equals the hash of the code now

Prints one line per check and "verify_T23: PASS" only if all pass.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T23"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import GITHUB, counts  # noqa: E402

# ---- thresholds (written in "T23: checks", before any engine code; ADR-023; never loosened, PLAN 11.0 rule 4)
AIRBRAKE_TOL = 0.01               # T23 prompt: apogee <= 1 %
AIRBRAKE_PUBLISHED_M = 3013.504
TARGET_TOL = 0.02
LAWS = ("deploy_at", "target_apogee", "expression")
STAGING_CASES_MIN = 4
ANALYTIC_TOL = 0.001              # PLAN 8.7 analytic flights
MASS_TOL = 1e-9
POS_TOL_M = 1e-6
VEL_TOL_M_S = 1e-6
OR_TOL = 0.10
OR_CONFIGS_MIN = 3
UNSTAGED_MIN = 6
KML_FILES_MIN = 3
KML_DEG_TOL = 1e-6
KML_ALT_TOL_M = 0.01
MAKERS = ("Altus Metrum", "Eggtimer", "Featherweight", "Missile Works", "PerfectFlite")
VARIANTS = ("semicolon", "decimal_comma", "semicolon_decimal_comma", "no_header")
LOG_APOGEE_TOL = 0.001
LANDING_TOL_M = 1.0
HRRR_LEVELS_MIN = 3
TEMP_TOL_K = 0.01
WIND_TOL_M_S = 0.01
DEM_TOL_M = 0.001
OUTSIDE_CODE = "OUTSIDE_HRRR_DOMAIN"
BUTTON_HOSTS = {"weather.hrrr": "noaa-hrrr-bdp-pds.s3.amazonaws.com", "weather.gfs": "noaa-gfs-bdp-pds.s3.amazonaws.com",
                "weather.era5": "storage.googleapis.com", "weather.sounding": "mesonet.agron.iastate.edu",
                "terrain.dem": "copernicus-dem-30m.s3.amazonaws.com"}
# T32 (ADR-003 amendment 4, put to the owner on 2027-01-01): the sounding service answers at two addresses of its own, and the button may reach both
SECOND_HOST = {"weather.sounding": "iem.weather.im"}


def hosts_of(button: str) -> tuple[str, ...]:
    return (BUTTON_HOSTS[button], *([SECOND_HOST[button]] if button in SECOND_HOST else []))


WMM_VALUES_MIN = 100
DECL_TOL_DEG = 0.01
FIELD_TOL_NT = 0.1
CORIOLIS_TOL = 0.01
GEODESIC_TOL = 1e-6
SENSOR_TOL = 0.001
NOISE_TOL = 0.05
SENSORS = ("accelerometer", "gyroscope", "barometer", "gnss")
STATES = ("up_to_date", "outdated", "aborted")
EVENTS_REQUIRED = ("ignition", "rail_exit", "burnout", "separation", "apogee", "deployment", "landing")
API_FEATURES = ("sites_library", "declination", "kml", "avionics_csv", "logs_import", "logs_mapping", "compare", "simtable", "timeline",
                "track3d", "weather_status", "weather_apply_one_undo", "airbrakes_input", "staged_flight")
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 200
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("flight/Summary", "flight/Trajectory", "flight/Simulations", "flight/Compare", "designer/Rocket")
T23_IDS = ("FLT-02", "FLT-05", "FLT-07", "FLT-08", "FLT-11", "FLT-13", "FLT-14", "FLT-19", "FLT-20", "FLT-21", "FLT-22", "DES-01", "SH-09",
           "UX-F6", "UX-F7")
UI_FEATURES = ("units", "stale_badge", "timeline_bar", "track3d_orbit", "kml_export", "avionics_export", "site_library", "declination_shown",
               "download_buttons_greyed_offline", "hrrr_outside_domain_message", "airbrakes_card", "earth_card", "simtable_status",
               "simtable_run_selected", "simtable_csv", "compare_overlay", "compare_difference", "log_wizard", "log_wizard_mapping",
               "stage_events_editable", "pods_added", "boosters_added", "example_three_stage")
CASES = ("V-FLT-30",)
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
NETWORK_GUARD = "flight/rocketpy_adapter.py"      # imports socket to block and count outbound calls (T3; verify_T10 N1 excepts it too)
SOURCE = "laptop"
ONLINE_SOURCE = "laptop-online"
UI_SOURCE = "webview2"
RUN_HINT = "laptop: tools\\run_T23.ps1 -Stage all"
# exactly what run_T21.ps1 accepts on the commit T23 stands on (ADR-021 decision 12)
KNOWN_FAILURES = {"verify_T15": ["B1"], "verify_T17": ["S2"], "verify_T19": ["A1", "B1"], "verify_T20": ["R1"]}
LOGS_DIR = "validation/flight_ext/logs"
PLAN_ROWS = ("Air-brake example (FLT-07)", "Staging (FLT-05)", "Weather and terrain downloads (FLT-02)", "Altimeter logs (FLT-22)",
             "KML (FLT-11)", "Declination, Coriolis (FLT-08, FLT-20)", "Avionics export (FLT-21)")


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
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def need(eng, part: str, source: str = SOURCE, what: str = "engine.json"):
    if not eng:
        return None, f"results/T23/{what} not measured yet ({RUN_HINT})"
    if not counts(eng, source):
        return None, f"{what} measured in {eng.get('source')!r}, only {source!r} counts"
    p = eng.get(part) if part else eng
    if not p:
        return None, f"{what} has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T23/ui.json not measured yet ({RUN_HINT})"
    if not counts(ui, UI_SOURCE):
        return None, f"ui.json from {ui.get('source')!r}, only {UI_SOURCE!r} (the installed app) counts"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


def _case(root: Path, cid: str):
    try:
        return json.loads((root / "validation" / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ----------------------------------------------------------------------------- engine checks

def _rel(a, b) -> float:
    a, b = _num(a), _num(b)
    return abs(a - b) / abs(b) if math.isfinite(a) and math.isfinite(b) and b != 0 else math.nan


def _gt(x, tol: float) -> bool:
    """True unless x is a finite number in 0..tol: a missing number fails."""
    return not _le(x, tol)


def b1(eng):
    p, why = need(eng, "airbrakes")
    if p is None:
        return False, why
    probs = []
    r = _rel(p.get("apogee_agl_m"), AIRBRAKE_PUBLISHED_M)
    if _gt(r, AIRBRAKE_TOL):
        probs.append(f"apogee {p.get('apogee_agl_m')} m against {AIRBRAKE_PUBLISHED_M} m: {r * 100:.3f} % (<= {AIRBRAKE_TOL * 100:g} %)")
    if not _num(p.get("apogee_shut_m")) > _num(p.get("apogee_agl_m")):
        probs.append(f"brakes shut give {p.get('apogee_shut_m')} m, not higher than with brakes")
    if not 0.0 < _num(p.get("max_deployment")) <= 1.0:
        probs.append(f"largest deployment {p.get('max_deployment')}")
    if probs:
        return _fail(probs)
    return True, f"apogee {_num(p['apogee_agl_m']):.2f} m against {AIRBRAKE_PUBLISHED_M} m: {r * 100:.3f} % (<= {AIRBRAKE_TOL * 100:g} %)"


def b2(eng):
    p, why = need(eng, "control_laws")
    if p is None:
        return False, why
    probs, by = [], {x.get("law"): x for x in p.get("rows") or []}
    for law in LAWS:
        x = by.get(law)
        if not x:
            probs.append(f"{law}: not flown")
            continue
        if not (_num(x.get("min_deployment")) >= 0.0 and _num(x.get("max_deployment")) <= 1.0):
            probs.append(f"{law}: deployment {x.get('min_deployment')} to {x.get('max_deployment')}")
        if not _num(x.get("max_step")) <= _num(x.get("step_limit")) * (1 + 1e-9):
            probs.append(f"{law}: step {x.get('max_step')} over its limit {x.get('step_limit')}")
        if not _num(x.get("max_deployment")) > 0.0:
            probs.append(f"{law}: the brakes never opened")
    t = by.get("target_apogee") or {}
    r = _rel(t.get("apogee_m"), t.get("target_m"))
    if _gt(r, TARGET_TOL):
        probs.append(f"target_apogee: {t.get('apogee_m')} m for a target of {t.get('target_m')} m (<= {TARGET_TOL * 100:g} %)")
    if probs:
        return _fail(probs)
    return True, f"{len(LAWS)} laws inside their limits; target apogee met within {r * 100:.2f} % (<= {TARGET_TOL * 100:g} %)"


def s1(eng):
    p, why = need(eng, "staging_analytic")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < STAGING_CASES_MIN:
        probs.append(f"{len(rows)} cases (>= {STAGING_CASES_MIN})")
    for need_ in ("two_stage", "three_stage", "delay", "boosters"):
        if not any(need_ in (r.get("features") or []) for r in rows):
            probs.append(f"no case with {need_}")
    for r in rows:
        qs = r.get("quantities") or []
        if not any(q.get("name") == "apogee" for q in qs) or not any(str(q.get("name")).startswith("burnout_speed") for q in qs):
            probs.append(f"{r.get('id')}: apogee or burnout speeds missing")
        for q in qs:
            e = _rel(q.get("ours"), q.get("exact"))
            if _gt(e, ANALYTIC_TOL):
                probs.append(f"{r.get('id')} {q.get('name')}: {q.get('ours')} against {q.get('exact')}")
            else:
                worst = max(worst, e)
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} flights: worst {worst * 100:.4f} % (<= {ANALYTIC_TOL * 100:g} %)"


def s2(eng):
    p, why = need(eng, "staging_bookkeeping")
    if p is None:
        return False, why
    seps, probs = p.get("separations") or [], []
    if len(seps) < 3:
        probs.append(f"{len(seps)} separations (>= 3)")
    for s in seps:
        n = s.get("id")
        if _gt(_rel(s.get("mass_after_kg"), s.get("mass_before_kg")), MASS_TOL):
            probs.append(f"{n}: mass {s.get('mass_before_kg')} -> {s.get('mass_after_kg')} kg")
        if _gt(s.get("position_jump_m"), POS_TOL_M):
            probs.append(f"{n}: position jump {s.get('position_jump_m')} m")
        if _gt(s.get("velocity_jump_m_s"), VEL_TOL_M_S):
            probs.append(f"{n}: velocity jump {s.get('velocity_jump_m_s')} m/s")
        if not _num(s.get("t_separation_s")) <= _num(s.get("t_upper_ignition_s")) + 1e-9:
            probs.append(f"{n}: separates at {s.get('t_separation_s')} s, after the next ignition at {s.get('t_upper_ignition_s')} s")
    parts = p.get("dropped") or []
    if len(parts) < len(seps):
        probs.append(f"{len(parts)} dropped parts tracked for {len(seps)} separations")
    for d in parts:
        if _gt(abs(_num(d.get("end_height_m"))), 0.5) or not _num(d.get("points")) >= 2:
            probs.append(f"{d.get('id')}: track ends at {d.get('end_height_m')} m")
    if probs:
        return _fail(probs)
    return True, f"{len(seps)} separations continuous, mass kept; {len(parts)} dropped parts followed to the ground"


def s3(eng):
    p, why = need(eng, "openrocket_three_stage")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < OR_CONFIGS_MIN:
        probs.append(f"{len(rows)} configurations (>= {OR_CONFIGS_MIN})")
    for r in rows:
        e = _rel(r.get("ours_m"), r.get("openrocket_m"))
        if _gt(e, OR_TOL):
            probs.append(f"{r.get('name')}: {r.get('ours_m')} m against {r.get('openrocket_m')} m (<= {OR_TOL * 100:g} %)")
        else:
            worst = max(worst, e)
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} configurations: worst {worst * 100:.1f} % (<= {OR_TOL * 100:g} %)"


def z1(eng):
    p, why = need(eng, "unstaged_identical")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if len(rows) < UNSTAGED_MIN:
        probs.append(f"{len(rows)} flights (>= {UNSTAGED_MIN})")
    if {r.get("engine") for r in rows} != {"6dof", "3dof"}:
        probs.append(f"engines {sorted({str(r.get('engine')) for r in rows})}")
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    probs += [f"{r.get('id')} {r.get('engine')}: differs from before T23" for r in rows if not r.get("now") or r.get("now") != r.get("before")]
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} flights identical to {p['before_commit'][:7]}, bit for bit"


def d1(eng):
    p, why = need(eng, "pods")
    if p is None:
        return False, why
    probs = []
    for k in ("mass_kg", "cg_m", "cna", "total_impulse_ns"):
        r = p.get(k) or {}
        if _gt(_rel(r.get("ours"), r.get("by_hand")), 1e-9):
            probs.append(f"{k}: {r.get('ours')} against {r.get('by_hand')} by hand")
    if not int(_num(p.get("instances")) if math.isfinite(_num(p.get("instances"))) else 0) >= 2:
        probs.append(f"instances {p.get('instances')}")
    if probs:
        return _fail(probs)
    return True, f"{p['instances']} instances: mass, centre of mass, normal force and impulse as placed by hand"


def g1(eng):
    p, why = need(eng, "kml")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if len(rows) < KML_FILES_MIN:
        probs.append(f"{len(rows)} files (>= {KML_FILES_MIN})")
    for r in rows:
        if r.get("schema_errors") != 0:
            probs.append(f"{r.get('id')}: {r.get('schema_errors')} schema errors")
        if _gt(r.get("max_deg"), KML_DEG_TOL) or _gt(r.get("max_alt_m"), KML_ALT_TOL_M):
            probs.append(f"{r.get('id')}: read back {r.get('max_deg')} degree, {r.get('max_alt_m')} m")
    if not _num(p.get("broken_file_errors")) >= 1:
        probs.append("the validator accepted a broken file")
    if not p.get("validator"):
        probs.append("validator not named")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} files valid ({p['validator']}); a broken file refused; read back within the digits written"


def _sources(root: Path) -> list[dict]:
    try:
        return json.loads((root / LOGS_DIR / "sources.json").read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        return []


def l1(eng, root: Path = ROOT):
    p, why = need(eng, "logs")
    if p is None:
        return False, why
    want, by, probs = _sources(root), {r.get("id"): r for r in p.get("rows") or []}, []
    if not want or not set(MAKERS) <= {w["maker"] for w in want}:
        probs.append("sources.json does not hold a real file of every maker")
    stated = 0
    for w in want:
        r = by.get(w["id"])
        if not r or r.get("error"):
            probs.append(f"{w['id']}: {(r or {}).get('error') or 'not parsed'}")
            continue
        if r.get("sha256") != w["sha256"]:
            probs.append(f"{w['id']}: not the pinned file")
        if r.get("maker") != w["maker"]:
            probs.append(f"{w['id']}: recognised as {r.get('maker')!r}, is {w['maker']!r}")
        if not (r.get("rows_in_file") and r.get("rows_in_file") == r.get("rows_read")):
            probs.append(f"{w['id']}: {r.get('rows_read')} of {r.get('rows_in_file')} rows")
        if r.get("stated_apogee_m") is not None:
            stated += 1
            if _gt(_rel(r.get("max_height_m"), r["stated_apogee_m"]), LOG_APOGEE_TOL):
                probs.append(f"{w['id']}: maximum {r.get('max_height_m')} m, the unit states {r['stated_apogee_m']} m")
    if stated < 2:
        probs.append(f"{stated} files compared with the unit's own apogee (>= 2)")
    if probs:
        return _fail(probs)
    return True, f"{len(want)} real files of {len({w['maker'] for w in want})} makers, all rows read; {stated} agree with the unit's own apogee"


def l2(eng, root: Path = ROOT):
    p, why = need(eng, "log_variants")
    if p is None:
        return False, why
    rows, probs, auto = p.get("rows") or [], [], set()
    for w in _sources(root):
        for v in VARIANTS:
            r = next((x for x in rows if x.get("id") == w["id"] and x.get("variant") == v), None)
            if not r:
                probs.append(f"{w['id']} {v}: not tried")
            elif not r.get("digest") or r.get("digest") != r.get("original_digest"):
                probs.append(f"{w['id']} {v}: traces differ")
            elif v == "no_header" and r.get("mapping") == "automatic":
                auto.add(w["maker"])
    if set(MAKERS) - auto:
        probs.append(f"without a header not recognised for {sorted(set(MAKERS) - auto)}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} re-saved files give identical traces; every maker recognised without a header"


def l3(eng):
    p, why = need(eng, "log_pairs")
    if p is None:
        return False, why
    rows = p.get("rows") or []
    probs = [] if rows else ["no pair merged"]
    for r in rows:
        if _gt(abs(_num(r.get("offset_found_s")) - _num(r.get("offset_true_s"))), 0.5 * _num(r.get("low_step_s"))):
            probs.append(f"{r.get('id')}: offset {r.get('offset_found_s')} s, true {r.get('offset_true_s')} s")
        if r.get("rows_low_kept") != r.get("rows_low") or r.get("rows_high_kept") != r.get("rows_high"):
            probs.append(f"{r.get('id')}: rows lost")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} pairs: offset within half a low-rate sample, no rows lost"


def l4(eng):
    p, why = need(eng, "trackers")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if {r.get("format") for r in rows} != {"gpx", "kml"}:
        probs.append(f"formats {sorted({str(r.get('format')) for r in rows})}")
    probs += [f"{r.get('id')}: {r.get('error_m')} m off" for r in rows if _gt(r.get("error_m"), LANDING_TOL_M)]
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} tracks: landing point within {LANDING_TOL_M:g} m"


def _levels(name: str, r: dict, n_min: int, probs: list[str]) -> None:
    lv = r.get("levels") or []
    if len(lv) < n_min:
        probs.append(f"{name}: {len(lv)} levels compared (>= {n_min})")
    for x in lv:
        if _gt(abs(_num(x.get("t_k")) - _num(x.get("ref_t_k"))), TEMP_TOL_K):
            probs.append(f"{name} {x.get('hpa')} hPa: {x.get('t_k')} K against {x.get('ref_t_k')} K")
        for c in ("u", "v"):
            if _gt(abs(_num(x.get(f"{c}_m_s")) - _num(x.get(f"ref_{c}_m_s"))), WIND_TOL_M_S):
                probs.append(f"{name} {x.get('hpa')} hPa: {c} {x.get(f'{c}_m_s')} against {x.get(f'ref_{c}_m_s')} m/s")
    if not r.get("reference"):
        probs.append(f"{name}: independent decoder not named")
    _flown(name, r, probs)


def _flown(name: str, r: dict, probs: list[str]) -> None:
    f = r.get("offline_flight") or {}
    if not (_num(f.get("apogee_m")) > 0 and f.get("network_attempts") == 0 and f.get("network_blocked") is True):
        probs.append(f"{name}: not flown with the network blocked")
    if r.get("cached") is not True:
        probs.append(f"{name}: not in the cache")


def w1(online):
    p, why = need(online, "hrrr", ONLINE_SOURCE, "online.json")
    if p is None:
        return False, why
    probs: list[str] = []
    _levels("HRRR", p, HRRR_LEVELS_MIN, probs)
    if not _num(p.get("grid_distance_m")) <= 2200.0:
        probs.append(f"grid point {p.get('grid_distance_m')} m away (the grid is 3 km, so <= 2200 m)")
    if probs:
        return _fail(probs)
    return True, f"{len(p['levels'])} levels equal {p['reference']} at the nearest grid point; flown with the network blocked"


def w2(online):
    probs: list[str] = []
    for part, name in (("gfs", "GFS"), ("era5", "ERA5")):
        p, why = need(online, part, ONLINE_SOURCE, "online.json")
        if p is None:
            return False, why
        _levels(name, p, HRRR_LEVELS_MIN, probs)
    p, why = need(online, "sounding", ONLINE_SOURCE, "online.json")
    if p is None:
        return False, why
    _flown("sounding", p, probs)
    p, why = need(online, "terrain", ONLINE_SOURCE, "online.json")
    if p is None:
        return False, why
    if _gt(p.get("tile_max_difference_m"), DEM_TOL_M) or not p.get("reference"):
        probs.append(f"terrain tile differs by {p.get('tile_max_difference_m')} m from {p.get('reference')}")
    if p.get("cached") is not True:
        probs.append("terrain: not in the cache")
    if probs:
        return _fail(probs)
    return True, "GFS and ERA5 equal their independent readers; sounding flown; terrain tile equal"


def w3(eng, online):
    p, why = need(eng, "refusals")
    if p is None:
        return False, why
    probs = []
    o = p.get("outside_domain") or {}
    if o.get("code") != OUTSIDE_CODE or o.get("requests") != 0 or not o.get("message"):
        probs.append(f"outside the domain: {o.get('code')!r}, {o.get('requests')} requests")
    off = p.get("switch_off") or {}
    for b in BUTTON_HOSTS:
        r = off.get(b) or {}
        if r.get("code") != "ONLINE_OFF" or r.get("requests") != 0:
            probs.append(f"{b} with Online data off: {r.get('code')!r}, {r.get('requests')} requests")
    q, why = need(online, "requests", ONLINE_SOURCE, "online.json")
    if q is None:
        return False, why
    for b in BUTTON_HOSTS:
        if not (got := (q.get(b) or {}).get("hosts")) or got != sorted(got) or not set(got) <= set(hosts_of(b)):
            probs.append(f"{b} contacted {(q.get(b) or {}).get('hosts')} (only {' or '.join(hosts_of(b))})")
    if probs:
        return _fail(probs)
    return True, f"outside the domain: {OUTSIDE_CODE}, 0 requests; switch off: 0 requests; {len(BUTTON_HOSTS)} buttons, each at its own service only"


def e1(eng):
    p, why = need(eng, "wmm")
    if p is None:
        return False, why
    probs = []
    if not _num(p.get("values")) >= WMM_VALUES_MIN:
        probs.append(f"{p.get('values')} test points (>= {WMM_VALUES_MIN})")
    if _gt(p.get("max_declination_deg"), DECL_TOL_DEG):
        probs.append(f"declination off by {p.get('max_declination_deg')} degree (<= {DECL_TOL_DEG})")
    if _gt(p.get("max_field_nt"), FIELD_TOL_NT):
        probs.append(f"field off by {p.get('max_field_nt')} nT (<= {FIELD_TOL_NT})")
    if probs:
        return _fail(probs)
    return True, f"{p['values']} NCEI test points: {_num(p['max_declination_deg']):.4f} degree, {_num(p['max_field_nt']):.3f} nT"


def e2(eng):
    p, why = need(eng, "earth")
    if p is None:
        return False, why
    probs, c = [], p.get("coriolis") or {}
    if _gt(_rel(c.get("east_m"), c.get("exact_east_m")), CORIOLIS_TOL):
        probs.append(f"eastward drift {c.get('east_m')} m against {c.get('exact_east_m')} m")
    if _gt(abs(_num(c.get("east_off_m"))), 1e-6):
        probs.append(f"drift {c.get('east_off_m')} m with the Earth's rotation off")
    g = p.get("geodesic") or []
    if len(g) < 3:
        probs.append(f"{len(g)} geodesics (>= 3)")
    probs += [f"{x.get('id')}: {x.get('ours_m')} against {x.get('published_m')} m" for x in g if _gt(_rel(x.get("ours_m"), x.get("published_m")), GEODESIC_TOL)]
    if probs:
        return _fail(probs)
    return True, f"Coriolis drift within {_rel(c['east_m'], c['exact_east_m']) * 100:.2f} %; {len(g)} WGS84 distances"


def a1(eng):
    p, why = need(eng, "avionics")
    if p is None:
        return False, why
    probs, by = [], {r.get("sensor"): r for r in p.get("rows") or []}
    for s in SENSORS:
        r = by.get(s)
        if not r:
            probs.append(f"{s}: no trace")
            continue
        if _gt(r.get("rms_vs_rocketpy_rel"), SENSOR_TOL):
            probs.append(f"{s}: {r.get('rms_vs_rocketpy_rel')} of the peak from RocketPy's sensor (<= {SENSOR_TOL})")
        if _gt(_rel(r.get("noise_sd"), r.get("noise_sd_set")), NOISE_TOL):
            probs.append(f"{s}: noise {r.get('noise_sd')} for a setting of {r.get('noise_sd_set')}")
    if not p.get("digest") or p.get("digest") != p.get("repeat_digest"):
        probs.append("the same seed gives another file")
    if p.get("digest") == p.get("other_seed_digest"):
        probs.append("another seed gives the same file")
    if probs:
        return _fail(probs)
    return True, f"{len(SENSORS)} sensors as RocketPy's own; noise as set; repeatable"


def c1(eng):
    p, why = need(eng, "compare")
    if p is None:
        return False, why
    probs = []
    if p.get("self_max_difference") != 0:
        probs.append(f"a flight differs from itself by {p.get('self_max_difference')}")
    if _gt(abs(_num(p.get("shift_found_s")) - _num(p.get("shift_true_s"))), _num(p.get("step_s"))):
        probs.append(f"shift {p.get('shift_found_s')} s found, {p.get('shift_true_s')} s true")
    if not _num(p.get("curves")) >= 3:
        probs.append(f"{p.get('curves')} curves overlaid (>= 3, a real log among them)")
    if probs:
        return _fail(probs)
    return True, "no difference from itself; a shifted log put back within one sample"


def t2(eng):
    p, why = need(eng, "simtable")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if len(rows) < 4:
        probs.append(f"{len(rows)} rows (>= 4)")
    probs += [f"{r.get('id')}: differs from the single flight" for r in rows if not r.get("digest") or r.get("digest") != r.get("single_digest")]
    st = p.get("states") or {}
    for s in STATES:
        if st.get(s) is not True:
            probs.append(f"state {s} not set as it should be")
    if p.get("csv_equal") is not True:
        probs.append("the CSV does not read back equal")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} rows equal the single flights; {len(STATES)} states right; CSV reads back equal"


def q1(eng):
    p, why = need(eng, "timeline")
    if p is None:
        return False, why
    ev, probs = p.get("events") or [], []
    probs += [f"no {k}" for k in EVENTS_REQUIRED if not any(e.get("kind") == k for e in ev)]
    ts = [_num(e.get("t_s")) for e in ev]
    if any(not math.isfinite(t) for t in ts) or ts != sorted(ts):
        probs.append("events are not in time order")
    probs += [f"{e.get('kind')}: {e.get('t_s')} s, the flight has {e.get('flight_t_s')} s" for e in ev if e.get("t_s") != e.get("flight_t_s")]
    if probs:
        return _fail(probs)
    return True, f"{len(ev)} events in order, equal to the flight's own"


def m1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    miss = [k for k in API_FEATURES if p.get(k) is not True]
    if miss:
        return False, "; ".join(f"{k}: {p.get(k)}" for k in miss[:6])
    return True, f"{len(API_FEATURES)} API features answered as they should"


def x2(eng, root: Path = ROOT):
    p, why = need(eng, "example")
    if p is None:
        return False, why
    probs = []
    try:
        idx = json.loads((root / "examples" / "index.json").read_text(encoding="utf-8"))["examples"]
    except (OSError, ValueError, KeyError):
        idx = []
    e = next((x for x in idx if x.get("id") == p.get("id")), None)
    if e is None or not (root / "examples" / str(e.get("file"))).is_file():
        probs.append("the three-stage example is not in examples/")
    if p.get("stages") != 3 or p.get("solved") is not True or p.get("landed_parts") != 3:
        probs.append(f"stages {p.get('stages')}, solved {p.get('solved')}, parts landed {p.get('landed_parts')}")
    if p.get("golden") != "pass":
        probs.append(f"golden: {p.get('golden')}")
    if probs:
        return _fail(probs)
    return True, f"{p['id']}: three stages flown, every part lands, golden equal"


# ----------------------------------------------------------------------------- page run


def p1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs = []
    cov = u.get("ids") or {}
    for i in T23_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    feat = u.get("features") or {}
    for f in UI_FEATURES:
        if feat.get(f) is not True:
            probs.append(f"feature {f}: {feat.get(f)}")
    if u.get("console_errors") != 0:
        probs.append(f"{u.get('console_errors')} console errors")
    if u.get("external_requests") != 0:
        probs.append(f"{u.get('external_requests')} external requests")
    if probs:
        return _fail(probs)
    return True, f"{len(T23_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p2(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw = u.get("page_switch") or {}
    probs, worst = [], 0.0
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
    return True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms (< {PAGE_SWITCH_MS:g})"


def p3(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs = []
    c = u.get("contrast") or {}
    for th in THEMES:
        t = c.get(th) or {}
        n = int(_num(t.get("samples")) if math.isfinite(_num(t.get("samples"))) else 0)
        if n < CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {n} samples (>= {CONTRAST_SAMPLES_MIN})")
        if not (_num(t.get("worst_text")) >= TEXT_CONTRAST):
            probs.append(f"{th}: text {t.get('worst_text')} ({t.get('worst_text_where')}) (>= {TEXT_CONTRAST})")
        if not (_num(t.get("worst_line")) >= LINE_CONTRAST):
            probs.append(f"{th}: lines {t.get('worst_line')} ({t.get('worst_line_where')}) (>= {LINE_CONTRAST})")
        missing = set(NEW_TABS) - set(t.get("tabs") or [])
        if missing:
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    if probs:
        return _fail(probs)
    return True, f"{len(THEMES)} themes on every new tab: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


def p4(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    k = u.get("keyboard") or {}
    probs = []
    for key, r in (k.get("tabs") or {}).items():
        n = _num(r.get("focusable"))
        if not (n > 0 and _num(r.get("reached")) == n):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    missing = set(NEW_TABS) - set((k.get("tabs") or {}).keys())
    if missing:
        probs.append(f"not walked: {sorted(missing)}")
    if k.get("track3d_keyboard") is not True:
        probs.append("the 3-D view does not turn from the keyboard")
    if probs:
        return _fail(probs)
    return True, f"{len(k.get('tabs') or {})} tabs: every control reached by Tab; the 3-D view turns from the keyboard"


def o1(cap, tour):
    probs = []
    if not cap:
        return False, f"capture of the page run not made ({RUN_HINT})"
    if cap.get("task") != "T23" or cap.get("mode") != "app":
        probs.append(f"capture {cap.get('task')}/{cap.get('mode')}, not T23/app")
    if cap.get("etw_ok") is not True:
        probs.append("ETW capture did not run")
    if _num(cap.get("app_events_not_excepted")) != 0 or _num(cap.get("app_dns_not_excepted")) != 0:
        probs.append(f"{cap.get('app_events_not_excepted')} app network events and {cap.get('app_dns_not_excepted')} DNS queries outside "
                     "the named exceptions")
    if not _num(cap.get("app_events_loopback")) > 0:
        probs.append("no loopback traffic seen (attribution unproven)")
    if not _num((cap.get("network") or {}).get("default_routes")) >= 1:
        probs.append("no default route during the capture (Wi-Fi off proves little)")
    t = (tour or {}).get("tour") or {}
    if "flight" not in (t.get("pages") or []) or t.get("flight_status") != "solved":
        probs.append(f"tour: pages {t.get('pages')}, flight {t.get('flight_status')!r}")
    if t.get("errors"):
        probs.append(f"tour errors: {t['errors'][:2]}")
    if probs:
        return _fail(probs)
    return True, "0 app network events and 0 DNS queries outside the named exceptions while the T23 tabs were used"


# ----------------------------------------------------------------------------- repository checks

def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def x1(root: Path = ROOT):
    import gzip
    probs = []
    for cid in CASES:
        d = root / "validation" / "cases" / cid
        case = _case(root, cid)
        if case is None or not (d / "source.md").is_file():
            probs.append(f"{cid}: case.yaml (JSON) or source.md missing")
            continue
        src = (d / "source.md").read_text(encoding="utf-8")
        for k in ("Citation:", "Table or figure:", "How the numbers were read:"):
            if k not in src:
                probs.append(f"{cid}: source.md has no '{k}' line")
        pub = json.loads((d / "published.json").read_text(encoding="utf-8")) if (d / "published.json").is_file() else {}
        if str(AIRBRAKE_PUBLISHED_M) not in json.dumps(pub):
            probs.append(f"{cid}: published.json does not hold {AIRBRAKE_PUBLISHED_M} m")
    want = _sources(root)
    if not want:
        probs.append(f"{LOGS_DIR}/sources.json missing")
    known = {"sources.json", "README.md", "LICENSE-RocketPy.txt"}
    for w in want:
        f = root / LOGS_DIR / w["file"]
        if w.get("in_repository"):
            known.add(w["file"])
            if w.get("licence") != "MIT":
                probs.append(f"{w['id']}: {w.get('licence')} file in the repository")
            if not f.is_file():
                probs.append(f"{w['id']}: {w['file']} missing")
            else:
                raw = f.read_bytes()
                if _sha(gzip.decompress(raw) if f.suffix == ".gz" else raw) != w["sha256"]:
                    probs.append(f"{w['id']}: SHA-256 differs")
        elif f.is_file():
            probs.append(f"{w['id']}: {w.get('licence')} file must not be in the repository")
    d = root / LOGS_DIR
    probs += [f"{LOGS_DIR}: unlisted file {f.name}" for f in (d.iterdir() if d.is_dir() else []) if f.name not in known]
    for n in ("WMM2025.COF", "WMM2025_TestValues.txt"):
        if not (root / "validation" / "flight_ext" / "wmm2025" / n).is_file():
            probs.append(f"wmm2025/{n} missing")
    if probs:
        return _fail(probs)
    return True, f"{len(CASES)} case, {len(want)} pinned logs ({sum(1 for w in want if w.get('in_repository'))} in the repository, MIT), WMM2025"


def k1(root: Path = ROOT):
    import ast
    pkg = root / "engine" / "rocketstudio"
    probs, n, callers = [], 0, []
    files = [f for f in sorted(pkg.rglob("*.py")) if f.relative_to(pkg).parts[0] in ("flight", "weather", "design") or f.name == "t23.py"]
    if not any(f.name == "t23.py" for f in files) or not any("weather" in f.parts for f in files):
        probs.append("api/t23.py or the weather package missing")
    for f in files:
        n += 1
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else [])
            rel = f.relative_to(pkg).as_posix()
            probs += [f"{rel} imports {nm}" for nm in names if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES)
                      and not (nm == "socket" and rel == NETWORK_GUARD)]
    for f in sorted(pkg.rglob("*.py")):
        rel = f.relative_to(pkg).as_posix()
        if not rel.startswith("net/") and re.search(r"\bgrant_for_button\(", f.read_text(encoding="utf-8")):
            callers.append(rel)
    if callers != ["api/t10.py"]:
        probs.append(f"grant_for_button called from {callers} (only api/t10.py)")
    from rocketstudio.net import core
    have = {k: tuple(v["hosts"]) for k, v in core.BUTTONS.items() if k.startswith(("weather.", "terrain."))}
    if have != {k: hosts_of(k) for k in BUTTON_HOSTS}:
        probs.append(f"button list {have}")
    adr = next(iter((root / "docs" / "adr").glob("ADR-003*.md")), None)
    text = adr.read_text(encoding="utf-8") if adr else ""
    probs += [f"ADR-003 does not list {b} with {h}" for b in BUTTON_HOSTS for h in hosts_of(b) if not any(b in ln and h in ln for ln in text.splitlines())]
    if probs:
        return _fail(probs)
    return True, f"{n} files import no network module; one route grants; {len(BUTTON_HOSTS)} buttons as ADR-003 lists them"


def q2(root: Path = ROOT):
    probs = []
    ps = root / "tools" / "run_T23.ps1"
    t = ps.read_text(encoding="utf-8") if ps.is_file() else ""
    if not t:
        probs.append("tools/run_T23.ps1 missing")
    km = re.search(r"\$KnownFailures\s*=\s*@\{([^}]*)\}", t)
    pairs = dict(re.findall(r"'(verify_T\d+)'\s*=\s*@\(([^)]*)\)", km.group(1))) if km else {}
    got = {k: sorted(re.findall(r"'(\w+)'", v)) for k, v in pairs.items()}
    if got != KNOWN_FAILURES:
        probs.append(f"run_T23.ps1 known failures {got} (must be exactly {KNOWN_FAILURES})")
    plan = (root / "PLAN.md").read_text(encoding="utf-8")
    for row in PLAN_ROWS:
        line = next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), "")
        if "frozen at T23" not in line:
            probs.append(f"PLAN row '{row}' is not frozen at T23")
    out = root / "results" / "T23"
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".log", ".csv", ".jsonl"):
            text = f.read_text(encoding="utf-8", errors="replace")
            if app and app in text and f.suffix.lower() != ".log":                         # raw .log files aside (Tauri's names the installer), as verify_T0 C4
                probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
            # GitHub's Windows machines count under their own labels (ADR-020 decision 20; T1 checks that each names its run); no other GitHub result does
            other = sorted(set(re.findall(r'"source":\s*"(github[^"]*)"', text)) - set(GITHUB.values()))
            if other:
                probs.append(f"{f.relative_to(root).as_posix()} holds results labelled {', '.join(other)}")
    if probs:
        return _fail(probs)
    return True, f"known failures as T21's; {len(PLAN_ROWS)} PLAN rows frozen at T23; results/T23 holds no number from a computer that doesn't count"


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t23_*.py"))
    if len(tests) < 6:
        return False, f"only {len(tests)} T23 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools" / "t23" / "test_verify_T23.py")], "t23")
    ok = code == 0 and "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail
    return ok, tail


def t1(eng, online, ui):
    probs = []
    for name, doc, src in (("engine.json", eng, SOURCE), ("online.json", online, ONLINE_SOURCE), ("ui.json", ui, UI_SOURCE)):
        if not doc:
            probs.append(f"{name} not measured")
        elif not counts(doc, src):
            probs.append(f"{name} from {doc.get('source')!r} (only {src!r} counts)")
    if probs:
        return _fail(probs)
    return True, f"engine.json from {eng['source']}, online.json from {online['source']}, ui.json from the installed app ({ui['source']})"


def h2(m):
    from run_T23 import code_hash
    if not m:
        return False, f"results/T23/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, online, ui, cap, tour, m):
    return [
        ("B1 RocketPy's air-brake example (V-FLT-30, FLT-07)", lambda: b1(eng)),
        ("B2 air-brake control laws (FLT-07)", lambda: b2(eng)),
        ("S1 staging against the closed form (FLT-05)", lambda: s1(eng)),
        ("S2 staging bookkeeping, dropped parts (FLT-05)", lambda: s2(eng)),
        ("S3 OpenRocket's three-stage example (dev-only)", lambda: s3(eng)),
        ("Z1 unstaged flights as before T23, bit for bit", lambda: z1(eng)),
        ("D1 pods and boosters (DES-01)", lambda: d1(eng)),
        ("G1 KML valid and equal (FLT-11)", lambda: g1(eng)),
        ("L1 real altimeter logs of every maker (FLT-22)", lambda: l1(eng)),
        ("L2 re-saved logs give identical traces (FLT-22)", lambda: l2(eng)),
        ("L3 paired log files (FLT-22)", lambda: l3(eng)),
        ("L4 tracker tracks (FLT-22)", lambda: l4(eng)),
        ("W1 HRRR profile equal to the source file, flown offline (FLT-02)", lambda: w1(online)),
        ("W2 GFS, ERA5, sounding, terrain (FLT-02)", lambda: w2(online)),
        ("W3 refusals and hosts (FLT-02, ADR-003)", lambda: w3(eng, online)),
        ("E1 magnetic declination, WMM2025 (FLT-20)", lambda: e1(eng)),
        ("E2 Coriolis and geodesy (FLT-08)", lambda: e2(eng)),
        ("A1 avionics export (FLT-21)", lambda: a1(eng)),
        ("C1 flight comparison (FLT-13)", lambda: c1(eng)),
        ("T2 simulation table (FLT-14)", lambda: t2(eng)),
        ("Q1 sequence of events (FLT-19)", lambda: q1(eng)),
        ("M1 module and API", lambda: m1(eng)),
        ("X2 three-stage example (SH-09)", lambda: x2(eng)),
        ("P1 page run: T23 IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms on every new tab", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard reachable", lambda: p4(ui)),
        ("O1 offline capture of the page run", lambda: o1(cap, tour)),
        ("X1 case V-FLT-30, pinned logs, WMM2025", x1),
        ("K1 one way out, buttons as ADR-003 lists them", k1),
        ("Q2 carry-overs and frozen rows", q2),
        ("U1 T23 unit tests", u1),
        ("T1 only laptop measurements count", lambda: t1(eng, online, ui)),
        ("H2 results current", lambda: h2(m)),
    ]


def main() -> int:
    eng, online, ui, m = load("engine.json"), load("online.json"), load("ui.json"), load("metrics.json")
    cap, tour = load("logs/offline/offline_check_app.json"), load("logs/offline/tour_report.json")
    ok_all = True
    for label, fn in checks(eng, online, ui, cap, tour, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T23: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
