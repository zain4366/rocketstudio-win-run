"""run_T17: reports, fly day, Simple mode, design diff and help measurements (T17). Called by tools/run_T17.ps1, one stage at a time.

Stages
  env        versions of the engine venv (reportlab and pypdf pinned), Python                         -> results/T17/env.json
  fixtures   the .ork file the page run imports in Simple mode (our own, engine/tests: no OpenRocket file) -> results/T17/fixtures
  engine     every engine measurement verify_T17 reads, through an in-process sidecar (flights solved in the sidecar process):
             every report kind built from solved projects (manifest, pages, plot pages; the PDFs kept in results/T17/reports for
             verify_T17 to read back), 0 network attempts during the builds (socket guard), the flight card's complete and
             missing cases, the certification's editable limits, design-diff cases (two projects, two versions), stale
             propagation per report kind and quoted module, T17's own inputs staling nothing, byte identity
                                                                                                        -> results/T17/engine.json
  report     metrics (code hash) and a summary                                                         -> results/T17/metrics.json, summary.md
  code-hash  print the code hash (tools/t17/record_simple_time.ps1 writes it into the owner's time file)

Every result file says where it was measured: "laptop" only when ROCKET_T17_SOURCE says so (run_T17.ps1 sets it); any other
source is a dry run and never counts.

Usage:  python tools/run_T17.py <stage>
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import math
import os
import platform
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T17"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests" / "unit"))
sys.path.insert(0, str(ROOT / "tools"))

SOURCE = os.environ.get("ROCKET_T17_SOURCE", "cloud-dry-run")

# Everything T17's measured numbers depend on (verify_T17 H1; the owner's timed test is tied to it too). The page run depends on
# the whole shell, so every UI file is in.
HASHED = ["engine/rocketstudio/reports/*.py", "engine/rocketstudio/reports/fonts/*", "engine/rocketstudio/cert/*.py",
          "engine/rocketstudio/diff/*.py", "engine/rocketstudio/help/*.py", "engine/rocketstudio/flight/*.py",
          "engine/rocketstudio/recovery/*.py", "engine/rocketstudio/design/*.py", "engine/rocketstudio/aero/*.py",
          "engine/rocketstudio/motors/*.py", "engine/rocketstudio/solid/*.py", "engine/rocketstudio/mc/*.py",
          "engine/rocketstudio/units/*.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/api/*.py",
          "engine/rocketstudio/io/project_file.py", "engine/tests/unit/test_t17_*.py", "engine/tests/unit/t17_helpers.py", "engine/tests/data/projects/*.rocketstudio",
          "engine/requirements.txt", "data/rules/*.json", "data/help/*.json", "app/sidecar/rocketstudio-sidecar.spec",
          "app/ui/shell/index.html", "app/ui/shell/js/*.js", "app/ui/shell/js/*/*.js", "app/ui/shell/css/*.css",
          "app/ui/shell/vendor/manifest.json", "tools/run_T17.py", "tools/t17/*.cjs", "tools/t17/*.ps1"]


def code_hash() -> str:
    """Hash of everything T17's measured numbers depend on (verify_T17 H1, S2). POSIX path order, LF."""
    files = sorted({f for p in HASHED for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def jload(p: Path):
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):
        return _clean(o.item())
    return o


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(_clean(obj), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def say(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


# ----------------------------------------------------------------------------- env, fixtures

def stage_env() -> int:
    vers = {}
    for m in ("reportlab", "pypdf", "numpy", "scipy", "pydantic", "pytest", "rocketpy", "matplotlib", "PIL"):
        try:
            mod = __import__(m)
            vers["pillow" if m == "PIL" else m] = getattr(mod, "__version__", getattr(mod, "Version", "?"))
        except Exception as exc:  # noqa: BLE001
            vers[m] = f"missing: {exc}"
    try:
        from importlib.metadata import version
        vers["reportlab"] = version("reportlab")
    except Exception:  # noqa: BLE001
        pass
    jdump({"source": SOURCE, "python": platform.python_version(), "platform": platform.platform(), "versions": vers, "date": now()}, OUT / "env.json")
    say(f"env: {vers}")
    return 0


def stage_fixtures() -> int:
    from test_api_design_t13 import GEN_XML
    from test_design_ork_presets import ork_bytes
    p = OUT / "fixtures" / "simple.ork"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(ork_bytes(GEN_XML))
    say(f"fixtures: {p.relative_to(ROOT).as_posix()} ({p.stat().st_size} bytes, our own .ork)")
    return 0


# ----------------------------------------------------------------------------- the in-process sidecar

from t17_helpers import Box, fins_of, solve_all, starter  # noqa: E402


class Net:
    """Counts connection attempts to any address that is not this computer while armed (PLAN 4.3; verify_T17 E1)."""

    def __init__(self):
        self.armed = False
        self.attempts: list[str] = []
        self._orig = {}

    def __enter__(self):
        guard = self

        def loop(addr) -> bool:
            h = addr[0] if isinstance(addr, tuple) else str(addr)
            return str(h) in ("127.0.0.1", "localhost", "::1") or str(h).startswith("127.")

        o_connect, o_connect_ex, o_gai = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
        self._orig = {"connect": o_connect, "connect_ex": o_connect_ex, "gai": o_gai}

        def connect(s, addr):
            if guard.armed and not loop(addr):
                guard.attempts.append(f"connect {addr}")
                raise OSError("network blocked by run_T17 (offline check)")
            return o_connect(s, addr)

        def connect_ex(s, addr):
            if guard.armed and not loop(addr):
                guard.attempts.append(f"connect_ex {addr}")
                return 111
            return o_connect_ex(s, addr)

        def gai(host, *a, **k):
            if guard.armed and str(host) not in ("127.0.0.1", "localhost", "::1"):
                guard.attempts.append(f"getaddrinfo {host}")
                raise OSError("name lookup blocked by run_T17 (offline check)")
            return o_gai(host, *a, **k)

        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = connect, connect_ex, gai
        return self

    def __exit__(self, *exc):
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = self._orig["connect"], self._orig["connect_ex"], self._orig["gai"]
        return False


# ----------------------------------------------------------------------------- measurements

def m_reports(box: Box, net: Net) -> list[dict]:
    from rocketstudio import reports
    rdir = OUT / "reports"
    rdir.mkdir(parents=True, exist_ok=True)
    out = []

    def build(kind, case, opts=None):
        net.attempts.clear()
        net.armed = True
        t0 = time.perf_counter()
        try:
            r = reports.build(kind, box.sc, opts or {})
        finally:
            net.armed = False
        ms = (time.perf_counter() - t0) * 1000.0
        pdf = rdir / f"{kind}_{case}.pdf"
        pdf.write_bytes(r["pdf"])
        say(f"report {kind}/{case}: {r['pages']} pages, {len(r['manifest'])} numbers, {ms:.0f} ms, network attempts {len(net.attempts)}")
        out.append({"kind": kind, "case": case, "pdf": f"reports/{pdf.name}", "manifest": r["manifest"], "pages": r["pages"],
                    "plot_pages": r["plot_pages"], "build_ms": ms, "net_attempts": len(net.attempts), "net_examples": net.attempts[:3],
                    "status": {"fresh": r["status"].get("fresh"), "stale": [m["id"] for m in r["status"].get("stale") or []],
                               "quoted": [m["id"] for m in r["status"].get("quoted") or []]}, "errors": r.get("errors"), "outside_files": []})
        return r

    starter(box, "T17 reports")
    solved = solve_all(box)
    box.sc.session.set_fly_day("card", {"flyer": "T. Flyer", "member_number": "12345", "site_name": "Club field"})
    box.req("POST", "/v1/cert/select", {"org": "NAR", "level": "L1"})
    v1 = box.tmp / "version1.rocketstudio"
    box.req("POST", "/v1/project/save", {"path": str(v1)})
    for kind in ("solid_motor", "flight", "design_review", "flight_card"):
        build(kind, "si")
    # the same kinds in Imperial: the formatter's other unit system
    box.sc.prefs.update({"unit_system": "Imperial"})
    for kind in ("flight", "design_review"):
        build(kind, "imperial")
    box.sc.prefs.update({"unit_system": "SI"})
    f = fins_of(box)
    box.req("POST", "/v1/design/edit", {"command": {"op": "set", "ids": [f["id"]], "path": "span_m", "value": f["span_m"] + 0.01}})
    solve_all(box, solid=False)
    build("design_diff", "versions", {"diff": {"a": {"path": str(v1), "name": "version1.rocketstudio"}, "b": {"current": True}}})
    say(f"reports project solved: {solved}")
    return out


def m_flight_card(box: Box) -> dict:
    from rocketstudio import reports
    rdir = OUT / "reports"
    cases = []
    starter(box, "T17 card complete")
    solve_all(box, solid=False)
    box.sc.session.set_fly_day("card", {"flyer": "T. Flyer", "member_number": "12345", "site_name": "Club field"})
    box.req("POST", "/v1/cert/select", {"org": "NAR", "level": "L1"})
    r = reports.build("flight_card", box.sc, {})
    (rdir / "card_complete.pdf").write_bytes(r["pdf"])
    cases.append({"case": "complete", "fields": r["card_fields"], "pdf": "reports/card_complete.pdf"})
    # the missing case: no flyer or certification, no site position, no parachute, never flown
    starter(box, "T17 card missing", chute=False, site=False)
    r = reports.build("flight_card", box.sc, {})
    (rdir / "card_missing.pdf").write_bytes(r["pdf"])
    cases.append({"case": "missing", "fields": r["card_fields"], "pdf": "reports/card_missing.pdf"})
    for c in cases:
        say(f"flight card {c['case']}: " + ", ".join(f"{x['id']}={x['status']}" for x in c["fields"] if x["status"] != "ok"))
    return {"cases": cases}


def m_cert(box: Box) -> dict:
    from rocketstudio import cert
    starter(box, "T17 cert")
    st, s = box.req("POST", "/v1/cert/select", {"org": "NAR", "level": "L2"})
    before = (s.get("check") or {}).get("verdict")
    st, s = box.req("POST", "/v1/cert/limits", {"org": "NAR", "level": "L2", "min_class": "H"})
    edited = (s.get("check") or {}).get("verdict")
    stored = copy.deepcopy(box.sc.session.fly_day().get("cert") or {})
    st, s = box.req("POST", "/v1/cert/limits", {"org": "NAR", "level": "L2", "min_class": "J"})
    after_reset = copy.deepcopy(box.sc.session.fly_day().get("cert") or {})
    rules = cert.load_rules()
    answers = [cert.check_motor(i, o["id"], lv["level"]) for o in rules["organisations"] for lv in o["levels"] for i in (100.0, 300.0, 600.0, 3000.0, 30000.0, 60000.0)]
    out = {"verdict_before": before, "verdict_edited": edited, "override_changes_verdict": before == "below" and edited == "pass",
           "stored_when_edited": "limits" in stored, "stored_after_reset": "limits" in after_reset,
           "stored_only_when_set": ("limits" in stored) and ("limits" not in after_reset),
           "guidance_on_every_answer": all(a.get("guidance") == rules.get("guidance") for a in answers), "answers": len(answers),
           "rules_date": rules.get("date")}
    say(f"cert: L2 with an H motor {before} -> edited {edited}; stored only when set {out['stored_only_when_set']}")
    return out


def _inputs_only(doc: dict) -> dict:
    return {"modules": {m: {"inputs": (d or {}).get("inputs") or {}} for m, d in (doc.get("modules") or {}).items()}}


def m_diff(box: Box) -> dict:
    from rocketstudio import reports
    cases = []
    # two versions of one project: saved, changed (fin span), solved again
    starter(box, "T17 diff versions")
    solve_all(box, solid=False)
    v1 = box.tmp / "diff_v1.rocketstudio"
    box.req("POST", "/v1/project/save", {"path": str(v1)})
    f = fins_of(box)
    box.req("POST", "/v1/design/edit", {"command": {"op": "set", "ids": [f["id"]], "path": "span_m", "value": f["span_m"] + 0.015}})
    solve_all(box, solid=False)
    d = reports.run_diff(box.sc, {"a": {"path": str(v1)}, "b": {"current": True}})
    cases.append({"name": "two versions", "doc_a": _inputs_only(d["doc_a"]), "doc_b": _inputs_only(d["doc_b"]), "changed": d["changed"], "kpis": d["kpis"]})
    # two projects: a second rocket with a longer body and a heavier nose, its own wind
    v2 = box.tmp / "diff_other.rocketstudio"
    box.req("POST", "/v1/project/save", {"path": str(v2)})
    st, s = box.req("GET", "/v1/design/state")
    body = next(c for c in s["design"]["rocket"]["children"][0]["children"] if c["type"] == "body_tube")
    box.req("POST", "/v1/design/edit", {"command": {"op": "set", "ids": [body["id"]], "path": "length_m", "value": body["length_m"] + 0.2}})
    box.req("POST", "/v1/flight/environment", {"inputs": {"site": {"elevation_m": 1200, "latitude_deg": 32.9, "longitude_deg": -106.9},
                                                          "rail": {"length_m": 3.0, "inclination_deg": 85.0, "heading_deg": 90.0},
                                                          "wind": {"levels": [{"height_agl_m": 0, "speed_m_s": 5, "from_deg": 180}]}}})
    solve_all(box, solid=False)
    d = reports.run_diff(box.sc, {"a": {"path": str(v2)}, "b": {"current": True}})
    cases.append({"name": "two projects", "doc_a": _inputs_only(d["doc_a"]), "doc_b": _inputs_only(d["doc_b"]), "changed": d["changed"], "kpis": d["kpis"]})
    for c in cases:
        say(f"diff {c['name']}: {len(c['changed'])} changed inputs, {len(c['kpis'])} key results")
    return {"cases": cases}


MUTATE = {"design": "fin span", "environment": "rail length", "recovery": "a recovery input", "flight": "a flight input", "aero": "an aero input",
          "solid": "the throat diameter"}


def _mutate(box: Box, mid: str) -> bool:
    """One input of `mid` changed through the session (one undo step); False when the module has no input to change."""
    if mid == "design":
        f = fins_of(box)
        box.req("POST", "/v1/design/edit", {"command": {"op": "set", "ids": [f["id"]], "path": "span_m", "value": f["span_m"] + 0.003}})
        return True
    if mid == "environment":
        inp = copy.deepcopy(box.sc.session.inputs_of("environment") or {})
        inp.setdefault("rail", {})["length_m"] = float((inp.get("rail") or {}).get("length_m") or 2.0) + 0.1
        box.sc.session.set_inputs("environment", inputs=inp)
        return True
    if mid == "solid":
        inp = copy.deepcopy(box.sc.session.inputs_of("solid") or {})
        inp["nozzle"]["throat_diameter_m"] = inp["nozzle"]["throat_diameter_m"] * 1.02
        box.sc.session.set_inputs("solid", inputs=inp)
        return True
    inp = copy.deepcopy(box.sc.session.inputs_of(mid) or {})

    def first_number(x, path=()):
        if isinstance(x, dict):
            for k in sorted(x):
                r = first_number(x[k], path + (k,))
                if r:
                    return r
        elif isinstance(x, (int, float)) and not isinstance(x, bool) and x != 0:
            return path
        return None
    p = first_number(inp)
    if not p:
        return False
    d = inp
    for k in p[:-1]:
        d = d[k]
    d[p[-1]] = d[p[-1]] * 1.01 if isinstance(d[p[-1]], float) else d[p[-1]] + 1
    try:
        box.sc.session.set_inputs(mid, inputs=inp)
    except Exception:  # noqa: BLE001 - an input the module refuses: no change to measure with
        return False
    return True


def _pdf_text(pdf: bytes) -> str:
    import io
    from pypdf import PdfReader
    t = " ".join(pg.extract_text() or "" for pg in PdfReader(io.BytesIO(pdf)).pages)
    return " ".join(t.replace("\u00a0", " ").split())


def m_stale(box: Box) -> dict:
    from rocketstudio import reports
    starter(box, "T17 stale")
    solve_all(box)
    v1 = box.tmp / "stale_v1.rocketstudio"
    box.req("POST", "/v1/project/save", {"path": str(v1)})
    out = {"reports": {}, "quoted": {}, "own_inputs": {}}
    for kind in ("solid_motor", "flight", "design_review", "flight_card", "design_diff"):
        opts = {"diff": {"a": {"path": str(v1)}, "b": {"current": True}}} if kind == "design_diff" else {}
        base = reports.build(kind, box.sc, opts)
        quoted = [m["id"] for m in base["status"].get("quoted") or []]
        res = {}
        for mid in quoted:
            st0 = box.sc.session.status()
            title = (st0["modules"].get(mid) or {}).get("title") or mid
            via = mid
            if not _mutate(box, mid):
                # a module with no inputs of its own (aero, recovery, flight read the design): it goes stale when the design changes
                via = "design"
                _mutate(box, "design")
            r = reports.build(kind, box.sc, opts)
            stale = r["status"].get("stale") or []
            text = _pdf_text(r["pdf"])
            # named: the module is in the report's stale list and its title is printed in the PDF's Stale banner
            named = any(m["id"] == mid for m in stale) and "Stale:" in text and title in text
            box.sc.session.undo()
            r2 = reports.build(kind, box.sc, opts)
            res[mid] = {"via": via, "stale": bool(stale) and r["status"].get("fresh") is False, "named": named, "title": title,
                        "restored": not (r2["status"].get("stale") or []), "stale_modules": [m["id"] for m in stale]}
        out["quoted"][kind] = quoted
        out["reports"][kind] = res
        say(f"stale {kind}: " + ", ".join(f"{m}:{'ok' if v['stale'] and v['named'] and v['restored'] else 'NO'}" for m, v in res.items()))

    def own(name, fn):
        before = {m: v["status"] for m, v in box.sc.session.status()["modules"].items()}
        fn()
        after = {m: v["status"] for m, v in box.sc.session.status()["modules"].items()}
        out["own_inputs"][name] = {"stale_modules": sorted(m for m in after if after[m] == "stale" and before.get(m) != "stale")}
        box.sc.session.undo()
    own("card_fields", lambda: box.sc.session.set_fly_day("card", {"flyer": "Someone", "site_name": "Field"}))
    own("report_settings", lambda: box.sc.session.set_fly_day("reports", {"cover": {"author": "A"}, "page_size": "Letter"}))
    own("cert_level", lambda: box.req("POST", "/v1/cert/select", {"org": "TRA", "level": "L2"}))
    return out


def m_bytes(box: Box) -> dict:
    from rocketstudio.io import project_file
    files = sorted((ENGINE / "tests" / "data" / "projects").glob("*.rocketstudio"))
    texts = [(f.name, f.read_text(encoding="utf-8")) for f in files]
    # projects of the T13..T16 kind: a solved rocket with flight and recovery, saved by this code
    starter(box, "T17 bytes")
    solve_all(box)
    p = box.tmp / "solved.rocketstudio"
    box.req("POST", "/v1/project/save", {"path": str(p)})
    texts.append(("solved (rocket, motor, flight, recovery, solid)", p.read_text(encoding="utf-8")))
    failed, same = [], 0
    for name, t in texts:
        if project_file.dumps(project_file.loads(t)) == t:
            same += 1
        else:
            failed.append(name)
    t = texts[-1][1]
    box.req("POST", "/v1/project/open", {"path": str(p)})
    box.sc.session.set_fly_day("card", {"flyer": "X"})
    box.sc.session.set_fly_day("cert", {"org": "NAR", "level": "L1"})
    box.sc.session.set_fly_day("reports", {"page_size": "Letter"})
    for part in ("card", "cert", "reports"):
        box.sc.session.set_fly_day(part, None)
    reset_same = box.sc.session.document() == t
    box.sc.session.set_fly_day("card", {"flyer": "X", "overrides": {"wind": "calm"}})
    with_fd = box.sc.session.document()
    roundtrip = project_file.dumps(project_file.loads(with_fd)) == with_fd and "fly_day" in with_fd
    say(f"byte identity: {same} of {len(texts)} identical; fly-day reset identical {reset_same}; round-trip {roundtrip}")
    return {"files": len(texts), "identical": same, "failed": failed, "flyday_reset_identical": reset_same, "flyday_roundtrip": roundtrip}


def stage_engine() -> int:
    import rocketstudio
    eng = {"source": SOURCE, "date": now(), "errors": {}, "code_hash": code_hash()}
    try:
        from importlib.metadata import version
        eng["env"] = {"reportlab": version("reportlab"), "pypdf": version("pypdf"), "python": platform.python_version()}
    except Exception as exc:  # noqa: BLE001
        eng["env"] = {"error": str(exc)}
    box = Box()
    net = Net()
    try:
        with net:
            def part(name, fn, *a):
                try:
                    eng[name] = fn(box, *a)
                except Exception as exc:  # noqa: BLE001 - one failing part is recorded, the others still run
                    import traceback
                    eng["errors"][name] = f"{type(exc).__name__}: {exc}"
                    say(f"{name} crashed:\n{traceback.format_exc()}")
            part("reports", m_reports, net)
            part("flight_card", m_flight_card)
            part("cert", m_cert)
            part("diff", m_diff)
            part("stale", m_stale)
            part("byte_identity", m_bytes)
    finally:
        box.stop()
    eng["rocketstudio"] = getattr(rocketstudio, "__file__", "")
    jdump(eng, OUT / "engine.json")
    say(f"engine.json written ({len(eng['errors'])} parts crashed)")
    return 0 if not eng["errors"] else 1


# ----------------------------------------------------------------------------- report

def stage_report() -> int:
    eng, ui = jload(OUT / "engine.json") or {}, jload(OUT / "ui" / "e2e.json") or {}
    cap, tour = jload(LOGS / "offline" / "offline_check_app.json") or {}, jload(LOGS / "offline" / "tour_report.json") or {}
    timed = jload(OUT / "simple_mode_timed_test.json")
    import verify_T17 as v
    rows = []
    for label, fn in v.checks(eng, ui, cap, tour, timed, None):
        if label.startswith(("T2", "H1")):
            continue
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {exc}"
        rows.append({"check": label.split(" ")[0], "title": label, "pass": bool(ok), "detail": msg})
    reps = eng.get("reports") or []
    metrics = {"source": eng.get("source"), "ui_source": ui.get("source"), "date": now(), "code_hash": code_hash(),
               "thresholds": {"page_switch_ms": v.PAGE_SWITCH_MS, "simple_max_s": v.SIMPLE_MAX_S, "plot_paths_min": v.PLOT_PATHS_MIN,
                              "dark_text_share": v.DARK_TEXT_SHARE, "dark_fill_area": v.DARK_FILL_AREA, "katex": v.KATEX_VERSION},
               "reports": [{k: r.get(k) for k in ("kind", "case", "pages", "build_ms", "net_attempts", "plot_pages")} | {"numbers": len(r.get("manifest") or [])} for r in reps],
               "page_switch": (ui.get("perf") or {}).get("page_switch"), "timed_test": timed, "checks": rows}
    jdump(metrics, OUT / "metrics.json")
    lines = ["# T17 Reports, fly day, Simple mode, design diff, help core: results", "",
             f"Engine source: {eng.get('source')}; page run: {ui.get('source')}; code hash {metrics['code_hash'][:12]}; {now()}", "",
             "| Check | Result | Detail |", "|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['title']} | {'PASS' if r['pass'] else 'FAIL'} | {str(r['detail']).replace('|', '/')} |")
    if reps:
        lines += ["", "## Reports built in the engine stage", "", "| Kind | Case | Pages | Numbers | Build (ms) | Network attempts |", "|---|---|---|---|---|---|"]
        for r in reps:
            lines.append(f"| {r['kind']} | {r['case']} | {r['pages']} | {len(r.get('manifest') or [])} | {r.get('build_ms', 0):.0f} | {r.get('net_attempts')} |")
    lines += ["", "## The owner's timed Simple-mode test (CERT-07, verify_T17 S2)", "",
              "After the laptop run: open the installed app from the Start menu, start a stopwatch, and click New project > Fly a commercial",
              "or generic motor (Simple) or open Fly day > Simple flight wizard; build your rocket from a kit or an .ork file, check stability,",
              "pick a motor, size the parachute, fly, and export the flight card PDF. Stop the stopwatch when the PDF is saved. Then run",
              "`tools\\t17\\record_simple_time.ps1 -Minutes M -Seconds S -Start kit|ork -Pdf <the exported PDF>` and push with",
              "`tools\\run_T17.ps1 -Stage push`.",
              "", f"Recorded: {json.dumps({k: timed.get(k) for k in ('minutes', 'seconds', 'start', 'date')}) if timed else 'not yet'}"]
    lines += ["", "Known failure carried: FR-T15-01 (verify_T15 B1 fails as written, owner's decision 2026-11-18); run_T17's verify stage accepts",
              "exactly that failure (logs/known_failures.json) and nothing else; no check is changed or skipped."]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    say(f"metrics.json and summary.md written ({sum(1 for r in rows if r['pass'])} of {len(rows)} checks pass)")
    return 0


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    if stage == "code-hash":
        print(code_hash())
        return 0
    fns = {"env": stage_env, "fixtures": stage_fixtures, "engine": stage_engine, "report": stage_report}
    if stage not in fns:
        print(f"usage: run_T17.py {{{'|'.join(list(fns) + ['code-hash'])}}}")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return fns[stage]()


if __name__ == "__main__":
    sys.exit(main())
