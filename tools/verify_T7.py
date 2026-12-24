"""verify_T7: Propellants checks (PLAN 11.0 rule 4; T7 "Checks first"; PLAN 8.3, 8.11, 8.13, 8.14).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T7.ps1). Reads what tools/run_T7.py measured on
the laptop (results/T7/) and runs the static and data checks itself. Numbers that need NASA CEA
count only from source "laptop-cea" (results/T7/engine.json); UI numbers count only from source
"webview2" (the installed app over CDP, results/T7/ui/e2e.json). Cloud dry runs are recorded with
other source names and never count.

Checks
  L1  library sources (T7 check 1; PLAN 9 data formats; PRP-04): every record of
      data/propellants/library.json, ingredients*.json, loss_methods.json and tables/*.json has a
      non-empty source; every PRP-04 entry is present (12 liquids, 5 hybrid pairs, 4 solids)
  L2  PRP-07 rule: the guard finds 0 formulation/manufacturing fields in every bundled library
      file, and rejects every one of the planted probe records (>= 12 probes; a guard that
      accepts a probe fails this check)
  L3  library against NASA CEA (laptop): every record marked cea=true solves at its default point
      with a "NASA CEA" source tag; records that cannot (unresolved ingredient) are named in the
      library itself with status "unavailable" and a reason
  O1  sweep optimum O/F, LOX/RP-1 and LOX/LH2 (T7 check 2) against the T1-validated published
      table (NASA SP-125 Tables 1-9 and 1-10, V-THERMO-20/21: 1000 psia -> 14.7 psia, shifting):
      (a) Isp at our optimum within 1.5 % of the table's best Isp (PLAN 8.3 published tables);
      (b) the table's optimum O/F lies inside our optimum band, the O/F interval where our Isp is
          within the table's own printed resolution (0.5 s on its Isp) of our maximum;
      (c) sweep points that coincide with T1's stored CEA values agree to 1e-9 relative
          (PLAN 8.3 same-case row)
  S1  KNSB and KNDX c* and Tc against published tables (T7 check 3; PLAN 8.3: <= 1.5 %)
  F1  fallback chain (PRP-06; T7 check 4; PLAN 8.13): with CEA the source is NASA CEA; with CEA
      taken away the embedded table answers and is named; with no table the screening estimate
      answers and is named; every table and screening result carries the ESTIMATE badge; a
      physics refusal (frozen flow with condensed products) is never replaced by a fallback
  W1  sweeps (PRP-03): process pool equals serial to 1e-12 relative (T1 V8 criterion); optimum
      marker inside the swept range for both validation pairs; heat-map grid complete
  J1  sweeps as jobs (PLAN 9; T6 carry-over): API tests pass; cancel of a running sweep reaches
      the cancelled event within 200 ms on the laptop (worst of >= 5), no progress after it; in
      the installed app the Sweeps tab showed progress in order, Cancel stopped the job within
      200 ms and a page switch during the sweep stayed < 150 ms (UX-PF1: the UI never blocks)
  D1  delivered-performance loss build-up (PRP-08): five losses (divergence, boundary layer,
      kinetic, two-phase, erosion), each with a method and a citation; every correlation row is
      labelled ESTIMATE; delivered Isp <= ideal Isp; the divergence factor equals (1 + cos a)/2
  P1  Propellants page (UI_SPEC 5.2; T7 check 5): screenshots of Point, Sweeps and Library in
      Dark and Light at 1536x864 (PNG width = viewport x device pixel ratio), 0 console errors,
      no horizontal overflow; every UX-PR1..PR4 has >= 1 passing assertion; a result from a
      fallback shows the ESTIMATE badge and its source tag on the page
  C1  T6 layout and ADR-008 (carry-overs): the page is built with pageFrame and shared components
      only (imports from js/components, js/shell.js, js/dom.js ...), line plots through the
      uPlot component, the heat map through the vendored Plotly; no CSS outside tokens.css
      defines a colour literal; Plotly is pinned in the vendor manifest and shipped by the
      sidecar spec
  N1  offline (PLAN 8.14; T6 carry-over): the capture of the app touring itself, re-run on this
      build with a propellant sweep in the tour, has 0 events and 0 DNS queries outside the named
      exceptions (shared/offline_exceptions.json), loopback seen, Wi-Fi on
  T1  T7 unit tests (test_propellants_*.py, test_api_t7_*.py): 0 failed, 0 skipped with CEA
  H1  results current: results/T7/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T7: PASS" only if all pass.
"""

from __future__ import annotations

import json
import math
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T7"
UI = ROOT / "app" / "ui" / "shell"
DATA = ROOT / "data" / "propellants"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (all from PLAN 8 or the T7 prompt; never loosened, PLAN 11.0 rule 4)
PUBLISHED_TOL = 0.015            # PLAN 8.3 "VERIFIED vs published tables"
SAME_CASE_TOL = 1e-9             # PLAN 8.3 same case, same engine
POOL_TOL = 1e-12                 # T1 V8: pool results identical to serial
CANCEL_MS = 200.0                # T7 prompt carry-over: cancel within 200 ms
CANCEL_SAMPLES_MIN = 5
PAGE_SWITCH_MS = 150.0           # UX-PF1, PLAN 8.11
TABLE_ISP_RESOLUTION_S = 0.5     # SP-125 prints Isp to 1 s
ENGINE_SOURCE = "laptop-cea"
UI_SOURCE = "webview2"
THEMES = ("dark", "light")
TABS = ("Point", "Sweeps", "Library")
SHOT_SIZE = (1536, 864)
UX_IDS = ("UX-PR1", "UX-PR2", "UX-PR3", "UX-PR4")
LOSSES = ("divergence", "boundary_layer", "kinetic", "two_phase", "erosion")
PROBES_MIN = 12
TOUR_MIN_PAGES = 20
TOUR_MIN_S = 100.0

# PRP-04 (KICKOFF Part C): entries the library must hold
PRP04_LIQUIDS = ("LOX", "RP-1", "LH2", "methane", "ethanol", "IPA", "N2O", "H2O2", "NTO", "MMH", "UDMH",
                 "Aerozine-50")
PRP04_HYBRIDS = ("N2O/HTPB", "N2O/paraffin", "N2O/ABS", "GOX/HTPB", "GOX/PMMA")
PRP04_SOLIDS = ("KNSB", "KNDX", "KNER", "APCP generic")
OPTIMUM_PAIRS = ("LOX/RP-1", "LOX/LH2")
PUBLISHED_SOLIDS = ("KNSB", "KNDX")


def load(rel: str, bom: bool = False):
    p = OUT / rel
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8-sig" if bom else "utf-8"))


def need(d: dict | None, source: str, what: str) -> tuple[bool, str]:
    if not d:
        return False, f"{what} not measured yet (laptop: tools\\run_T7.ps1 -Stage all)"
    if not counts(d, source):
        return False, f"{what} measured in {d.get('source')!r}, needs {source!r}"
    return True, ""


def png_size(p: Path) -> tuple[int, int] | None:
    try:
        with open(p, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


# ----------------------------------------------------------------------------- checks

def l1(data_dir: Path | None = None):
    d = data_dir or DATA
    lib_p = d / "library.json"
    if not lib_p.is_file():
        return False, "data/propellants/library.json missing"
    lib = json.loads(lib_p.read_text(encoding="utf-8"))
    probs, n = [], 0

    def src_ok(rec) -> bool:
        return isinstance(rec.get("source"), str) and len(rec["source"].strip()) >= 12

    for group in ("liquids", "hybrid_pairs", "solids"):
        for rec in lib.get(group, []):
            n += 1
            if not src_ok(rec):
                probs.append(f"{group}/{rec.get('id')}: no source")
    for ing_file in sorted(d.glob("ingredients*.json")):
        for rec in json.loads(ing_file.read_text(encoding="utf-8")).get("ingredients", []):
            n += 1
            if not src_ok(rec):
                probs.append(f"{ing_file.name} ingredient {rec.get('id')}: no source")
    lm = d / "loss_methods.json"
    if not lm.is_file():
        probs.append("loss_methods.json missing")
    else:
        for rec in json.loads(lm.read_text(encoding="utf-8")).get("methods", []):
            n += 1
            if not src_ok(rec):
                probs.append(f"loss method {rec.get('id')}: no source")
    tables = sorted((d / "tables").glob("*.json")) if (d / "tables").is_dir() else []
    if not tables:
        probs.append("no embedded tables in data/propellants/tables")
    for t in tables:
        n += 1
        if not src_ok(json.loads(t.read_text(encoding="utf-8"))):
            probs.append(f"table {t.name}: no source")
    for group, want in (("liquids", PRP04_LIQUIDS), ("hybrid_pairs", PRP04_HYBRIDS), ("solids", PRP04_SOLIDS)):
        have = set()
        for r in lib.get(group, []):
            have.add(_norm(r.get("id", "")))
            have.add(_norm(r.get("name", "")))
            have.update(_norm(a) for a in r.get("aliases", []))
        missing = [w for w in want if _norm(w) not in have]
        if missing:
            probs.append(f"PRP-04 {group} missing: {', '.join(missing)}")
    if probs:
        return False, f"{len(probs)} problems: " + "; ".join(probs[:6])
    return True, (f"{n} records, each with a source; PRP-04 complete ({len(PRP04_LIQUIDS)} liquids, "
                  f"{len(PRP04_HYBRIDS)} hybrid pairs, {len(PRP04_SOLIDS)} solids)")


def l2(data_dir: Path | None = None, guard=None, probes=None):
    d = data_dir or DATA
    if guard is None or probes is None:
        try:
            from rocketstudio.propellants import library as libmod
        except Exception as exc:  # noqa: BLE001
            return False, f"rocketstudio.propellants.library not importable: {exc}"
        guard = guard or libmod.prp07_violations
        probes = probes if probes is not None else libmod.PRP07_PROBES
    files = [d / "library.json", d / "loss_methods.json", *sorted(d.glob("ingredients*.json"))]
    files += sorted((d / "tables").glob("*.json")) if (d / "tables").is_dir() else []
    bad = []
    for f in files:
        if not f.is_file():
            bad.append(f"{f.name} missing")
            continue
        v = guard(json.loads(f.read_text(encoding="utf-8")))
        if v:
            bad.append(f"{f.name}: {v[0]}")
    accepted = [p.get("id", "?") for p in probes if not guard(p)]
    if len(probes) < PROBES_MIN:
        bad.append(f"only {len(probes)} probe records (need >= {PROBES_MIN})")
    if accepted:
        bad.append(f"guard accepted {len(accepted)} probe records with formulation/manufacturing fields: "
                   + ", ".join(accepted[:5]))
    if bad:
        return False, "; ".join(bad[:5])
    return True, f"{len(files)} bundled files clean; guard rejected {len(probes)}/{len(probes)} probe records"


def l3(eng):
    ok, why = need(eng, ENGINE_SOURCE, "library solve with NASA CEA")
    if not ok:
        return False, why
    recs = (eng.get("library") or {}).get("records") or []
    if not recs:
        return False, "no library records in engine.json"
    bad = []
    for r in recs:
        if r.get("cea"):
            if not r.get("solved") or "NASA CEA" not in str(r.get("source_tag", "")):
                bad.append(f"{r.get('id')}: {r.get('error') or r.get('source_tag')}")
        elif not (r.get("status") == "unavailable" and r.get("reason")):
            bad.append(f"{r.get('id')}: cea=false without status 'unavailable' and a reason")
    n_cea = sum(1 for r in recs if r.get("cea"))
    if bad:
        return False, f"{len(bad)} of {len(recs)} records: " + "; ".join(bad[:5])
    off = [r["id"] for r in recs if not r.get("cea")]
    return True, (f"{n_cea} records solved by NASA CEA at their default point"
                  + (f"; unavailable (named in the library): {', '.join(off)}" if off else ""))


def o1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "optimum O/F sweep")
    if not ok:
        return False, why
    rows = {r.get("pair"): r for r in eng.get("optimum") or []}
    probs, parts = [], []
    for pair in OPTIMUM_PAIRS:
        r = rows.get(pair)
        if not r:
            probs.append(f"{pair}: not measured")
            continue
        ref = r.get("ref") or {}
        try:
            isp, of_opt = float(r["isp_opt_s"]), float(r["of_opt"])
            isp_ref, of_ref = float(ref["isp_s"]), float(ref["of"])
            lo, hi = (float(x) for x in r["band"])
        except (KeyError, TypeError, ValueError):
            probs.append(f"{pair}: incomplete record")
            continue
        if not ref.get("citation") or not ref.get("case_id"):
            probs.append(f"{pair}: reference without citation/case id")
        rel_isp = abs(isp - isp_ref) / isp_ref
        if not rel_isp <= PUBLISHED_TOL:
            probs.append(f"{pair}: Isp at optimum {isp:.2f} s vs table {isp_ref:g} s ({rel_isp:.2%} > {PUBLISHED_TOL:.1%})")
        # the band must have been built with the table's printed resolution, not a wider one
        want_drop = TABLE_ISP_RESOLUTION_S / isp_ref
        if abs(float(r.get("band_rel", -1)) - want_drop) > 1e-12:
            probs.append(f"{pair}: band built with {r.get('band_rel')} instead of {want_drop:.6g}")
        if not (lo <= of_ref <= hi):
            probs.append(f"{pair}: table optimum O/F {of_ref:g} outside our band [{lo:.3f}, {hi:.3f}] (optimum {of_opt:.3f})")
        if r.get("at_edge") or not (lo <= of_opt <= hi):
            probs.append(f"{pair}: optimum {of_opt:.3f} at the edge of the swept range")
        t1 = r.get("t1_points") or {}
        if not t1.get("n") or not float(t1.get("max_rel", math.inf)) <= SAME_CASE_TOL:
            probs.append(f"{pair}: {t1.get('n', 0)} T1 points, max rel {t1.get('max_rel')} vs {SAME_CASE_TOL:g}")
        parts.append(f"{pair} optimum O/F {of_opt:.3f} (band {lo:.2f}-{hi:.2f}, table {of_ref:g}), Isp {isp:.1f} s vs "
                     f"{isp_ref:g} s ({rel_isp:.2%}), {t1.get('n', 0)} T1 points to {float(t1.get('max_rel', math.nan)):.1e}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, "; ".join(parts)


def s1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "KNSB/KNDX against published tables")
    if not ok:
        return False, why
    rows = {r.get("id"): r for r in eng.get("published_solids") or []}
    probs, parts = [], []
    for pid in PUBLISHED_SOLIDS:
        r = rows.get(pid)
        if not r:
            probs.append(f"{pid}: not measured")
            continue
        ref, ours = r.get("ref") or {}, r.get("ours") or {}
        if not str(ref.get("citation", "")).strip():
            probs.append(f"{pid}: no citation")
        if "NASA CEA" not in str(r.get("source_tag", "")):
            probs.append(f"{pid}: computed by {r.get('source_tag')!r}, not NASA CEA")
        worst = 0.0
        for q in ("Tc_K", "cstar_m_s"):
            try:
                rel = abs(float(ours[q]) - float(ref[q])) / float(ref[q])
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                probs.append(f"{pid} {q}: missing")
                continue
            worst = max(worst, rel)
            if not rel <= PUBLISHED_TOL:
                probs.append(f"{pid} {q}: {float(ours[q]):.1f} vs published {float(ref[q]):g} ({rel:.2%} > {PUBLISHED_TOL:.1%})")
        parts.append(f"{pid} Tc {float(ours.get('Tc_K', math.nan)):.0f} K vs {ref.get('Tc_K')}, c* "
                     f"{float(ours.get('cstar_m_s', math.nan)):.0f} m/s vs {ref.get('cstar_m_s')} (worst {worst:.2%})")
    if probs:
        return False, "; ".join(probs[:4])
    return True, "; ".join(parts) + f" vs <= {PUBLISHED_TOL:.1%}"


FALLBACK_EXPECT = (("cea_available", "cea", None), ("cea_removed_table", "table", "ESTIMATE"),
                   ("no_table_screening", "screening", "ESTIMATE"))


def f1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "fallback chain")
    if not ok:
        return False, why
    fb = eng.get("fallback") or {}
    cases = {c.get("name"): c for c in fb.get("cases") or []}
    probs = []
    for name, kind, badge in FALLBACK_EXPECT:
        c = cases.get(name)
        if not c:
            probs.append(f"{name}: not measured")
            continue
        if c.get("kind") != kind:
            probs.append(f"{name}: source kind {c.get('kind')!r}, expected {kind!r}")
        if not str(c.get("label", "")).strip():
            probs.append(f"{name}: result does not name its source")
        if badge and c.get("badge") != badge:
            probs.append(f"{name}: badge {c.get('badge')!r}, expected {badge}")
        if kind == "cea" and "NASA CEA" not in str(c.get("label", "")):
            probs.append(f"{name}: label {c.get('label')!r} does not say NASA CEA")
    ref = cases.get("physics_refusal")
    if not ref or ref.get("error_code") != "FROZEN_CONDENSED_UNSUPPORTED" or ref.get("kind"):
        probs.append("physics refusal (frozen flow, condensed products) was not kept as an error")
    est = fb.get("estimate_badges") or {}
    if not est.get("n") or est.get("n") != est.get("with_estimate"):
        probs.append(f"ESTIMATE badge on {est.get('with_estimate')} of {est.get('n')} table/screening results")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"CEA -> table -> screening, each named; {est['n']}/{est['n']} table and screening results carry "
                  "ESTIMATE; frozen refusal kept as an error")


def w1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "sweep pool")
    if not ok:
        return False, why
    s = eng.get("sweep") or {}
    probs = []
    if not s.get("points") or s.get("workers", 0) < 2:
        probs.append(f"pool run missing ({s.get('points')} points, {s.get('workers')} workers)")
    if not float(s.get("pool_vs_serial_max_rel", math.inf)) <= POOL_TOL:
        probs.append(f"pool vs serial max rel {s.get('pool_vs_serial_max_rel')} > {POOL_TOL:g}")
    hm = s.get("heat_map") or {}
    if not hm.get("cells") or hm.get("cells") != hm.get("finite"):
        probs.append(f"heat map: {hm.get('finite')} of {hm.get('cells')} cells finite")
    if s.get("failed_points"):
        probs.append(f"{s['failed_points']} sweep points failed")
    if probs:
        return False, "; ".join(probs)
    return True, (f"{s['points']} points: {s['workers']} processes equal serial to {float(s['pool_vs_serial_max_rel']):.1e} "
                  f"(serial {s.get('serial_s', float('nan')):.2f} s, pool {s.get('pool_s', float('nan')):.2f} s); "
                  f"heat map {hm['cells']} cells")


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, ROCKET_REQUIRE_CEA="1", PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8",
                       errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def _has_cea() -> bool:
    import importlib.util
    return importlib.util.find_spec("cea") is not None


def j1(eng, e2e, run_tests: bool = True):
    tail = "(API tests not run)"
    if run_tests:
        if not _has_cea():
            return False, "cea not importable in this Python (verify_T7.ps1 uses D:\\rocket\\venv)"
        code, tail = _pytest(sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_api_t7_*.py")), "jobs")
        if code != 0 or not _no_skips(tail):
            return False, f"sweep job API tests: {tail}"
    ok, why = need(eng, ENGINE_SOURCE, "sweep cancel timing")
    if not ok:
        return False, why
    c = (eng.get("cancel") or {})
    ms = [x for x in c.get("cancel_ms") or [] if isinstance(x, (int, float))]
    probs = []
    if len(ms) < CANCEL_SAMPLES_MIN:
        probs.append(f"{len(ms)} cancel samples (need >= {CANCEL_SAMPLES_MIN})")
    elif not max(ms) <= CANCEL_MS:
        probs.append(f"cancel worst {max(ms):.0f} ms > {CANCEL_MS:g} ms")
    if c.get("progress_after_cancel") != 0:
        probs.append(f"{c.get('progress_after_cancel')} progress events after cancel")
    if c.get("workers_alive_after") not in (0,):
        probs.append(f"{c.get('workers_alive_after')} cancelled worker processes still alive")
    ok, why = need(e2e, UI_SOURCE, "sweep job in the app")
    if not ok:
        return False, f"{tail}; {why}"
    j = e2e.get("jobs") or {}
    if not (j.get("events_in_order") and j.get("progress_events", 0) >= 2 and j.get("progress_after_cancel") == 0):
        probs.append(f"UI sweep job: {json.dumps(j)[:160]}")
    if not isinstance(j.get("cancel_ms"), (int, float)) or not j["cancel_ms"] <= CANCEL_MS:
        probs.append(f"UI cancel {j.get('cancel_ms')} ms > {CANCEL_MS:g} ms")
    sw = j.get("page_switch_during_sweep_ms")
    if not isinstance(sw, (int, float)) or not sw < PAGE_SWITCH_MS:
        probs.append(f"page switch during a sweep {sw} ms (need < {PAGE_SWITCH_MS:g})")
    if probs:
        return False, f"{tail}; " + "; ".join(probs[:4])
    return True, (f"API tests {tail}; cancel worst {max(ms):.0f} ms of {len(ms)} (engine), UI cancel {j['cancel_ms']:.0f} ms "
                  f"vs <= {CANCEL_MS:g}; {j['progress_events']} progress events in order; page switch during a sweep "
                  f"{sw:.0f} ms vs < {PAGE_SWITCH_MS:g}")


def d1(loss=None):
    if loss is None:
        try:
            from rocketstudio.propellants import losses as lmod
            loss = lmod.demo_build_up()
        except Exception as exc:  # noqa: BLE001
            return False, f"loss build-up not available: {type(exc).__name__}: {exc}"
    rows = {r.get("id"): r for r in loss.get("rows") or []}
    probs = []
    for lid in LOSSES:
        r = rows.get(lid)
        if not r:
            probs.append(f"{lid}: missing")
            continue
        if not str(r.get("method", "")).strip() or len(str(r.get("citation", "")).strip()) < 12:
            probs.append(f"{lid}: no method or citation")
        if r.get("kind") not in ("analytic", "correlation", "user"):
            probs.append(f"{lid}: kind {r.get('kind')!r}")
        if r.get("kind") == "correlation" and r.get("label") != "ESTIMATE":
            probs.append(f"{lid}: correlation not labelled ESTIMATE")
        f = r.get("fraction")
        if not isinstance(f, (int, float)) or not 0.0 <= f < 1.0:
            probs.append(f"{lid}: loss fraction {f!r}")
    try:
        ideal, deliv = float(loss["ideal"]["Isp_vac_s"]), float(loss["delivered"]["Isp_vac_s"])
        if not deliv <= ideal * (1 + 1e-12):
            probs.append(f"delivered {deliv:.2f} s above ideal {ideal:.2f} s")
    except (KeyError, TypeError, ValueError):
        probs.append("ideal/delivered Isp missing")
        ideal = deliv = math.nan
    div = rows.get("divergence") or {}
    a = (div.get("inputs") or {}).get("half_angle_rad")
    lam = div.get("factor")
    if not isinstance(a, (int, float)) or not isinstance(lam, (int, float)) or abs(lam - (1 + math.cos(a)) / 2) > 1e-12:
        probs.append(f"divergence factor {lam!r} is not (1 + cos a)/2 for a = {a!r}")
    if loss.get("badge") != "ESTIMATE":
        probs.append(f"delivered result badge {loss.get('badge')!r} (no validation case: must be ESTIMATE)")
    if probs:
        return False, "; ".join(probs[:5])
    n_corr = sum(1 for r in rows.values() if r.get("kind") == "correlation")
    return True, (f"{len(LOSSES)} losses with method and citation, {n_corr} correlations labelled ESTIMATE; demo case "
                  f"ideal {ideal:.1f} s -> delivered {deliv:.1f} s")


def p1(e2e):
    ok, why = need(e2e, UI_SOURCE, "Propellants page run")
    if not ok:
        return False, why
    shots = {(s.get("tab"), s.get("theme")): s for s in e2e.get("screenshots") or []}
    bad = []
    for tab in TABS:
        for th in THEMES:
            s = shots.get((tab, th))
            if not s:
                bad.append(f"{tab} {th}: missing")
                continue
            dim = png_size(OUT / "ui" / str(s.get("file", "")))
            if not dim or dim[0] != SHOT_SIZE[0] * int(s.get("dpr", 1)) or (s.get("w"), s.get("h")) != SHOT_SIZE:
                bad.append(f"{tab} {th}: PNG {s.get('file')} {dim}")
            if s.get("console_errors"):
                bad.append(f"{tab} {th}: {len(s['console_errors'])} console errors")
            if s.get("overflow_x"):
                bad.append(f"{tab} {th}: horizontal overflow")
    cov = e2e.get("coverage") or {}
    missing = [i for i in UX_IDS if not any(a.get("ok") for a in cov.get(i, []))]
    failed = [f"{i}: {a.get('name')}" for i in UX_IDS for a in cov.get(i, []) if not a.get("ok")]
    if missing:
        bad.append("no passing assertion for " + ", ".join(missing))
    if failed:
        bad.append(f"{len(failed)} failed assertions, e.g. {failed[0]}")
    est = e2e.get("estimate") or {}
    if not (est.get("badge_shown") and est.get("source_tag_shown")):
        bad.append(f"fallback result on the page: badge {est.get('badge_shown')}, source tag {est.get('source_tag_shown')}")
    if bad:
        return False, f"{len(bad)} problems: " + "; ".join(bad[:5])
    n = sum(len(cov.get(i, [])) for i in UX_IDS)
    return True, (f"{len(TABS) * len(THEMES)} screenshots (Point, Sweeps, Library x Dark, Light) at {SHOT_SIZE[0]}x{SHOT_SIZE[1]}, "
                  f"0 errors, no overflow; UX-PR1..PR4: {n} assertions passed; ESTIMATE badge and source tag shown")


COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
ALLOWED_IMPORT = re.compile(r"""^\.\./(components/[\w-]+|dom|shell|api|jobs|format|prefs|project|nav)\.js$""")


def c1(ui: Path | None = None, spec_path: Path | None = None):
    ui = ui or UI
    page = ui / "js" / "pages" / "propellants.js"
    if not page.is_file():
        return False, "app/ui/shell/js/pages/propellants.js missing"
    src = page.read_text(encoding="utf-8")
    probs = []
    imports = re.findall(r"""from\s+["']([^"']+)["']""", src) + re.findall(r"""import\(\s*["']([^"']+)["']""", src)
    foreign = [i for i in imports if not ALLOWED_IMPORT.match(i) and not i.startswith("./propellants_")]
    if foreign:
        probs.append("imports outside the shared modules: " + ", ".join(foreign[:4]))
    helpers = sorted((ui / "js" / "pages").glob("propellants_*.js"))
    all_src = src + "".join(h.read_text(encoding="utf-8") for h in helpers)
    for h in helpers:
        for i in re.findall(r"""from\s+["']([^"']+)["']""", h.read_text(encoding="utf-8")):
            if not ALLOWED_IMPORT.match(i) and not i.startswith("./propellants"):
                probs.append(f"{h.name} imports {i}")
    if "pageFrame(" not in src:
        probs.append("page does not use pageFrame (T6 layout)")
    for need_txt, what in (("kpi(", "KPI row"), ("title-block", "title block"), ("sheet-figure", "figure frame"),
                           ("card(", "grouped input sheet")):
        if need_txt not in all_src:
            probs.append(f"no {what}")
    if not re.search(r"\bplot\(", all_src):
        probs.append("line plots do not use the uPlot component (ADR-008)")
    if "vendor/plotly/" not in all_src or "heatmap" not in all_src:
        probs.append("heat map does not use the vendored Plotly (ADR-008)")
    if re.search(r"\bstyle\s*=\s*[\"'`][^\"'`]*(#[0-9a-fA-F]{3,8}|rgb)", all_src):
        probs.append("inline colour literal in the page")
    for css in sorted((ui / "css").glob("*.css")):
        if css.name == "tokens.css":
            continue
        for n, line in enumerate(css.read_text(encoding="utf-8").splitlines(), 1):
            if COLOUR.search(line.split("/*")[0]):
                probs.append(f"{css.name}:{n} colour literal outside tokens.css")
    man = json.loads((ui / "vendor" / "manifest.json").read_text(encoding="utf-8"))
    pl = next((p for p in man.get("packages", []) if p.get("name", "").lower().startswith("plotly")), None)
    if not pl or "shipped" not in str(pl.get("use", "")).lower():
        probs.append("Plotly not marked shipped in vendor/manifest.json")
    spec = (spec_path or ROOT / "app" / "sidecar" / "rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    m = re.search(r"UI_SKIP\s*=\s*\(([^)]*)\)", spec)
    if not m or "vendor/plotly" in m.group(1):
        probs.append("sidecar spec still leaves vendor/plotly out of the installer")
    if probs:
        return False, "; ".join(probs[:5])
    return True, "pageFrame + shared components only; uPlot lines, Plotly heat map (pinned, shipped); 0 colour literals outside tokens.css"


def n1(off, tour, t6_metrics=None, code_hash_now: str | None = None):
    probs = []
    if not off:
        return False, "capture missing (results/T6/logs/offline/offline_check_app.json; laptop: tools\\run_T7.ps1 -Stage all)"
    ext = off.get("app_events_not_excepted", off.get("app_events_non_loopback", 1))
    dns = off.get("app_dns_not_excepted", off.get("app_dns_queries_non_local", 1))
    if ext != 0 or dns != 0:
        probs.append(f"{ext} external events, {dns} DNS queries outside the named exceptions")
    if not off.get("app_events_loopback"):
        probs.append("no loopback traffic seen (positive control)")
    if not (off.get("network") or {}).get("default_routes"):
        probs.append("capture ran without a default route (Wi-Fi must be on)")
    # the owner-approved list (PLAN 8.14; EX-01 at T7, EX-02 from PLAN v1.1.2), not a copy of it
    allowed = {e.get("id") for e in json.loads((ROOT / "shared/offline_exceptions.json").read_text(encoding="utf-8")).get("exceptions") or []}
    used = {x.get("id") for x in off.get("exceptions_applied") or []}
    if used - allowed:
        probs.append(f"exceptions not in shared/offline_exceptions.json applied: {sorted(used - allowed)}")
    t = (tour or {}).get("tour") or {}
    if not tour:
        probs.append("tour report missing")
    else:
        if t.get("pages_visited", 0) < TOUR_MIN_PAGES or (t.get("duration_s") or 0) < TOUR_MIN_S or t.get("external"):
            probs.append(f"tour: {t.get('pages_visited')} pages, {t.get('duration_s')} s, external {len(t.get('external') or [])}")
        acts = " | ".join(str(a) for a in t.get("actions") or [])
        if "propellant sweep" not in acts or "propellant solve" not in acts:
            probs.append("the tour did not run a propellant solve and sweep (this build's tour must)")
    if t6_metrics is not None and code_hash_now is not None and t6_metrics.get("code_hash") != code_hash_now:
        probs.append("capture belongs to an older build (results/T6 code hash differs)")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"self-tour {t['duration_s']:.0f} s over {t['pages_visited']} pages with a propellant solve and sweep: 0 events, "
                  f"0 DNS outside the named exceptions ({off.get('app_events_excepted', 0)} events + {off.get('app_dns_excepted', 0)} DNS excepted), "
                  f"{off['app_events_loopback']} loopback (control), Wi-Fi on")


def t1():
    if not _has_cea():
        return False, "cea not importable in this Python (verify_T7.ps1 uses D:\\rocket\\venv)"
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_propellants_*.py"))
    tests += sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_api_t7_*.py"))
    if len(tests) < 4:
        return False, f"only {len(tests)} T7 test files"
    code, tail = _pytest(tests, "t7")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T7 import code_hash
    if not m:
        return False, "results/T7/metrics.json missing (tools\\run_T7.ps1 -Stage all)"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}"
                  + ("" if same else " (stale: re-run tools\\run_T7.ps1 -Stage all)"))


def main() -> int:
    eng, e2e, m = load("engine.json"), load("ui/e2e.json"), load("metrics.json")
    t6 = ROOT / "results" / "T6"

    def t6load(rel, bom=False):
        p = t6 / rel
        return json.loads(p.read_text(encoding="utf-8-sig" if bom else "utf-8")) if p.is_file() else None

    def n1_live():
        from run_T6 import code_hash as t6_hash
        return n1(t6load("logs/offline/offline_check_app.json", True), t6load("logs/offline/tour_report.json"),
                  t6load("metrics.json") or {}, t6_hash())

    checks = [
        ("L1 library records have sources; PRP-04 complete", l1),
        ("L2 PRP-07: no formulation/manufacturing fields", l2),
        ("L3 library solves with NASA CEA", lambda: l3(eng)),
        ("O1 optimum O/F, LOX/RP-1 and LOX/LH2 vs NASA SP-125 (T1)", lambda: o1(eng)),
        ("S1 KNSB/KNDX c* and Tc vs published tables", lambda: s1(eng)),
        ("F1 fallback chain names its source; ESTIMATE badge (PRP-06)", lambda: f1(eng)),
        ("W1 sweeps: pool equals serial; heat map (PRP-03)", lambda: w1(eng)),
        ("J1 sweeps as jobs: cancel <= 200 ms, UI never blocks", lambda: j1(eng, e2e)),
        ("D1 loss build-up: methods cited, correlations ESTIMATE (PRP-08)", d1),
        ("P1 Propellants page, Dark and Light (UI_SPEC 5.2)", lambda: p1(e2e)),
        ("C1 T6 layout, shared components, ADR-008 chart libraries", c1),
        ("N1 offline capture: 0 outside the named exceptions (PLAN 8.14)", n1_live),
        ("T1 T7 unit tests (CEA required)", t1),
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
    print(f"verify_T7: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
