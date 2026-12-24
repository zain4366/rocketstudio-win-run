"""Negative tests for verify_T6: every check FAILs on a planted violation and PASSes on a clean
synthetic measurement (T6 checks-first commit). Run: python -m pytest tools/t6/test_verify_T6.py"""

import copy
import json
import struct
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "t6"))

import chart_rule  # noqa: E402
import contrast_check  # noqa: E402
import verify_T6 as v  # noqa: E402

COMPS = {c: True for c in v.COMPONENTS}


def png(path: Path, w: int, h: int = 10) -> None:
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


@pytest.fixture()
def good(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "OUT", tmp_path)
    (tmp_path / "ui").mkdir()
    shots = []
    for th in v.THEMES:
        for w, h in v.SIZES:
            f = f"gallery_{th}_{w}x{h}.png"
            png(tmp_path / "ui" / f, w)
            shots.append({"theme": th, "w": w, "h": h, "file": f, "dpr": 1, "components_visible": dict(COMPS),
                          "console_errors": [], "overflow_x": False, "kpi_font_px": 28,
                          "sidebar_px": 64 if w < 1440 else 240})
    e2e = {
        "source": "webview2", "screenshots": shots,
        "keyboard": {"focusables": 80, "reached": 80, "no_ring": [], "order_violations": [],
                     "steps": [{"name": f"s{i}", "ok": True} for i in range(16)], "mouse_used": False},
        "requests": {"total": 120, "external": [], "pages_visited": 22},
        "page_switch": {"samples_ms": [20.0, 35.5, 60.0], "rounds": 3, "pages": 22},
        "jobs": {"events_in_order": True, "cancel_ok": True, "progress_after_cancel": 0, "progress_events": 4,
                 "cancel_ms": 120},
        "stale": {"after": {"solid": "stale", "flight": "stale", "mc": "stale", "structures": "stale",
                            "design": "solved", "aero": "solved"},
                  "after_undo": {k: "solved" for k in v.STALE_EXPECT}, "aria_ok": True, "badge_shown": True,
                  "primary_text": "Solve again", "edited_by_input": True},
        "coverage": {i: [{"name": "x", "ok": True}] for i in v.T6_IDS},
    }
    off = {"app_events_non_loopback": 0, "app_dns_queries_non_local": 0, "app_events_loopback": 300,
           "network": {"default_routes": 1}}
    return e2e, off


TOUR = {"tour": {"pages_visited": 23, "duration_s": 104.2, "external": [], "rounds": 3}}


def test_s1_k1_p1_x1_u1_o1_pass_on_clean_data(good):
    e2e, off = good
    for fn in (v.s1, v.k1, v.p1, v.x1, v.u1):
        ok, msg = fn(e2e)
        assert ok, (fn.__name__, msg)
    assert v.o1(e2e, off, TOUR)[0]


@pytest.mark.parametrize("mutate,check", [
    (lambda e: e.update(source="chrome-cloud"), v.s1),
    (lambda e: e["screenshots"][0]["components_visible"].update({"UX-C17": False}), v.s1),
    (lambda e: e["screenshots"][1].update(overflow_x=True), v.s1),
    (lambda e: e["screenshots"][0].update(sidebar_px=240), v.s1),
    (lambda e: e["screenshots"][2].update(kpi_font_px=22), v.s1),
    (lambda e: e["screenshots"].pop(), v.s1),
    (lambda e: e["keyboard"].update(reached=79), v.k1),
    (lambda e: e["keyboard"]["no_ring"].append("button#x"), v.k1),
    (lambda e: e["keyboard"]["order_violations"].append("a->b"), v.k1),
    (lambda e: e["keyboard"]["steps"][3].update(ok=False), v.k1),
    (lambda e: e["keyboard"].update(steps=e["keyboard"]["steps"][:5]), v.k1),
    (lambda e: e["keyboard"].update(mouse_used=True), v.k1),
    (lambda e: e["page_switch"]["samples_ms"].append(151.0), v.p1),
    (lambda e: e["page_switch"].update(rounds=1), v.p1),
    (lambda e: e["stale"]["after"].update(mc="solved"), v.x1),
    (lambda e: e["stale"]["after"].update(aero="stale"), v.x1),
    (lambda e: e["stale"].update(primary_text="Solve"), v.x1),
    (lambda e: e["stale"]["after_undo"].update(flight="stale"), v.x1),
    (lambda e: e["stale"].update(edited_by_input=False), v.x1),
    (lambda e: e["coverage"].pop("UX-C12"), v.u1),
    (lambda e: e["coverage"].update({"UX-K1": [{"name": "x", "ok": False}]}), v.u1),
])
def test_each_check_fails_on_a_planted_violation(good, mutate, check):
    e2e = copy.deepcopy(good[0])
    mutate(e2e)
    assert not check(e2e)[0]


def test_o1_fails_on_external_request_or_blind_capture(good):
    e2e, off = good
    e = copy.deepcopy(e2e)
    e["requests"]["external"] = ["http://example.com/x"]
    assert not v.o1(e, off, TOUR)[0]
    assert not v.o1(e2e, dict(off, app_dns_queries_non_local=1), TOUR)[0]
    assert not v.o1(e2e, dict(off, app_events_non_loopback=1), TOUR)[0]
    assert not v.o1(e2e, dict(off, app_events_loopback=0), TOUR)[0]
    assert not v.o1(e2e, dict(off, network={"default_routes": 0}), TOUR)[0]
    assert not v.o1(e2e, None, TOUR)[0]
    assert not v.o1(e2e, off, None)[0]
    assert not v.o1(e2e, off, {"tour": dict(TOUR["tour"], duration_s=40)})[0]
    assert not v.o1(e2e, off, {"tour": dict(TOUR["tour"], pages_visited=5)})[0]
    assert not v.o1(e2e, off, {"tour": dict(TOUR["tour"], external=["http://x.example/"])})[0]


def test_png_width_must_match_viewport(good, tmp_path):
    e2e, _ = good
    png(tmp_path / "ui" / e2e["screenshots"][0]["file"], 1000)
    assert not v.s1(e2e)[0]


def test_contrast_fails_on_a_low_pair():
    css = (ROOT / "app/ui/shell/css/tokens.css")
    if not css.is_file():
        pytest.skip("tokens.css not written yet")
    text = css.read_text(encoding="utf-8")
    toks = contrast_check.parse_tokens(text)
    assert contrast_check.check(toks)["pass"]
    bad = text.replace("--text-muted: #94A3B8;", "--text-muted: #3A4050;", 1)
    assert bad != text
    assert not contrast_check.check(contrast_check.parse_tokens(bad))["pass"]
    missing = text.replace('[data-accent="violet"]', '[data-accent="purple"]', 1)
    assert contrast_check.check(contrast_check.parse_tokens(missing))["missing"]


def test_chart_rule():
    def lib(pz, hv, size, runs=3):
        return {"version": "x", "bundle_bytes": size, "plots": 4, "points": 10000,
                "runs": [{"panzoom_fps": pz, "hover_fps": hv} for _ in range(runs)]}
    bench = {"libs": {"uplot": lib(60, 58, 50_000), "plotly": lib(31, 40, 1_500_000), "echarts": lib(45, 35, 1_100_000)}}
    assert chart_rule.line_decision(bench)["chosen"] == "uplot"
    bench["libs"]["uplot"]["runs"][1]["hover_fps"] = 29.0          # worst run counts
    assert chart_rule.line_decision(bench)["chosen"] == "echarts"
    bench["libs"]["uplot"]["runs"] = bench["libs"]["uplot"]["runs"][:2]   # fewer than 3 runs
    bench["libs"]["echarts"]["points"] = 5000                          # wrong setup
    assert chart_rule.line_decision(bench)["chosen"] == "plotly"
    for d in bench["libs"].values():
        d["runs"] = [{"panzoom_fps": 10, "hover_fps": 10}] * 3
    assert chart_rule.line_decision(bench)["chosen"] is None
    f = {"libs": {"plotly": {"bundle_bytes": 2}, "echarts": {"bundle_bytes": 1}},
         "fields": {"plotly": {"runs": [{"histogram_ok": 1, "heatmap_ok": 1, "contour_ok": 1, "total_ms": 100}] * 3},
                    "echarts": {"runs": [{"histogram_ok": 1, "heatmap_ok": 1, "contour_ok": 0, "total_ms": 50}] * 3}}}
    assert chart_rule.field_decision(f)["chosen"] == "plotly"
    f["fields"]["echarts"]["runs"] = [{"histogram_ok": 1, "heatmap_ok": 1, "contour_ok": 1, "total_ms": 110}] * 3
    assert chart_rule.field_decision(f)["chosen"] == "echarts"     # within 20 %: smaller bundle
    f["fields"]["echarts"]["runs"] = [{"histogram_ok": 1, "heatmap_ok": 1, "contour_ok": 1, "total_ms": 130}] * 3
    assert chart_rule.field_decision(f)["chosen"] == "plotly"


def test_b1_finds_a_brand_and_v1_finds_a_changed_file(tmp_path, monkeypatch):
    ui = tmp_path / "ui"
    (ui / "js").mkdir(parents=True)
    (ui / "js" / "a.js").write_text('const t = "Import from OpenRocket";\n// .ork files from OpenRocket ok\n', encoding="utf-8")
    monkeypatch.setattr(v, "UI", ui)
    ok, msg = v.b1()
    assert not ok and "a.js:1" in msg and "a.js:2" not in msg
    (ui / "vendor" / "x").mkdir(parents=True)
    (ui / "vendor" / "x" / "x.js").write_text("x", encoding="utf-8")
    (ui / "vendor" / "x" / "LICENSE").write_text("MIT", encoding="utf-8")
    man = {"packages": [{"name": "uPlot", "version": "1.6.32", "licence_file": "vendor/x/LICENSE",
                         "files": [{"path": "vendor/x/x.js", "sha256": "0" * 64}]}]}
    (ui / "vendor" / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    ok, msg = v.v1()
    assert not ok and "sha256" in msg
    (ui / "js" / "b.js").write_text('<script src="https://cdn.example.com/x.js"></script>', encoding="utf-8")
    ok, msg = v.v1()
    assert not ok and "external" in msg


def test_o1_named_exception_counts_only_what_offline_check_excepted(good):
    # FR-T6-01 C: offline_check.ps1 counts events of shared/offline_exceptions.json entries
    # separately; O1 passes only when nothing is left outside them.
    e2e, off = good
    ex = dict(off, app_events_non_loopback=46, app_dns_queries_non_local=2, app_events_excepted=46,
              app_dns_excepted=2, app_events_not_excepted=0, app_dns_not_excepted=0,
              exceptions_applied=[{"id": "EX-01", "events": 46, "dns": 2}])
    ok, msg = v.o1(e2e, ex, TOUR)
    assert ok and "EX-01" in msg, msg
    assert not v.o1(e2e, dict(ex, app_events_not_excepted=1), TOUR)[0]
    assert not v.o1(e2e, dict(ex, app_dns_not_excepted=1), TOUR)[0]
    # an older capture without the split fields is judged on its totals
    old = dict(off, app_events_non_loopback=46, app_dns_queries_non_local=2)
    assert not v.o1(e2e, old, TOUR)[0]
