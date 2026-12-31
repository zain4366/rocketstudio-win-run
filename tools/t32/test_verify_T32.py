"""Negative and positive tests of verify_T32 (T32 "Checks first"): every measured check passes data that meets its threshold, refuses data that misses it by a little, refuses a missing part and a source nobody named.
Made-up inputs only; what a check reads from the repository (the help, the examples) is made up in a folder of its own."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "engine")]

import contrast_check as K  # noqa: E402
import verify_T32 as V  # noqa: E402

KEYS = V.tab_keys()
PAGES = V.nav_tabs()


def many(n: int) -> str:
    return " ".join(f"word{i}" for i in range(n))


@pytest.fixture(scope="module")
def repo(tmp_path_factory) -> Path:
    """A repository whose help, examples and papers meet every check."""
    r = tmp_path_factory.mktemp("repo")

    def put(rel: str, v) -> None:
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        (r / rel).write_text(v if isinstance(v, str) else json.dumps(v), encoding="utf-8")
    put("app/ui/shell/js/nav.js", (ROOT / "app/ui/shell/js/nav.js").read_text(encoding="utf-8"))
    put("data/help/guide.json", {"pages": [{"page": p, "what": many(40), "steps": [many(40)], "tabs": {t: many(8) for t in ts}, "methods": ["solid"], "tutorials": ["tut-0"]} for p, ts in PAGES.items()]})
    put("data/help/references.json", {"references": {"a": {}}})
    put("data/help/methods.json", {"pages": [{"module": m, "covers": ["x.y"] if m == "solid" else [], "blocks": [{"type": "equation", "tex": "a", "refs": ["a"]}, {"type": "range", "text": "t"}]} for m in V.METHODS_PAGES]})
    put("data/credibility/methods.json", {"methods": [{"method_id": "x.y"}]})
    put("data/help/tutorials.json", {"tutorials": [{"id": f"tut-{i}", "example": x, "steps": [{}, {}]} for i, x in enumerate(V.EXAMPLES)]})
    put("examples/index.json", {"examples": [{"id": x, "tutorial": f"tut-{i}"} for i, x in enumerate(V.EXAMPLES)]})
    put("data/help/evaluate.json", {"tour": [{"id": f"t{i}", "text": many(V.TOUR_WORDS)} for i in range(5)], "evaluate": [{"id": f"e{i}", "page": p, "title": many(4), "text": many(26), "actions": 6} for i, p in enumerate(V.EVALUATE_PAGES)]})
    terms = [*V.TERMS, *(f"extra {i}" for i in range(V.TERMS_MIN - len(V.TERMS)))]
    put("data/help/glossary.json", {"terms": [{"term": t, "text": many(6)} for t in terms]})
    put("validation/cases/V-A-01/case.yaml", "x")
    old = "\n".join(f"| {who} | job {who} {i} | equal | {many(8)} | - |" for who, n in V.JOBS_MIN.items() for i in range(n))
    put("docs/competitive_v0.1.md", old)
    put("docs/competitive_v1.0.md", old + "\n" + "\n".join(f"| Student team | {w} | faster | {many(8)} | - |" for w in V.NEW_JOBS))
    put("docs/adr/ADR-036-x.md", "# x\nStatus: Proposed\nUI-08: no docking")
    put("PLAN.md", "### 8.23 x\n" + "\n".join(f"| {r} | a | b *(frozen at T32)* |" for r in V.PLAN_ROWS) + "\n---\n")
    put("UI_SPEC.md", "## 13\n" + "\n".join(f"| 2027 · T32 | {r} | x |" for r in V.UI_ROWS))
    put("shared/constants.json", {"APP_NAME": "Nameofit", "PACKAGE_NAME": "pk", "APP_VERSION": V.VERSION})
    put("app/src-tauri/tauri.conf.json", {"version": V.VERSION})
    put("app/src-tauri/Cargo.toml", f'version = "{V.VERSION}"')
    put("app/src-tauri/Cargo.lock", f'name = "pk"\nversion = "{V.VERSION}"')
    put("CHANGELOG.md", f"## v{V.VERSION}\n{' '.join(V.ACCEPTED_FAILURES)}\n## v0.5.0\n")
    return r


@pytest.fixture(scope="module")
def engine() -> dict:
    return {"source": "cloud", "typed": {"cases": V.TYPED_MIN, "wrong": [], "refused": 6}, "coverage": {"ids": 300, "missing": [], "backlog": ["OPT-04"]}, "promised": {"rows": [{"step": f"e{i}", "says": 1, "gives": 1, "ok": True} for i in range(5)]},
            "search": {"guides": {p: True for p in PAGES}, "words": {"parachute": True}}, "tutorial_numbers": {"rows": [{"tutorial": f"tut-{i}", "says": 1, "gives": 1, "ok": True} for i in range(len(V.EXAMPLES)) for _ in range(2)]},
            "validation_page": {"cases": ["V-A-01"], "rows": 9, "placeholders": [], "without_source": [], "without_error": [], "failed": [], "not_measured": [], "known_failures": ["FR-T15-01"]},
            "goldens": {"rows": [{"example": x, "values": V.GOLDEN_VALUES_MIN, "worst_rel": 0.9e-9, "missing": [], "new": [], "not_solved": []} for x in V.EXAMPLES]},
            "api": {"features": {k: True for k in V.API_FEATURES}}, "unchanged": {"before_commit": "a" * 40, "rows": [{"case": str(i), "equal": True} for i in range(30)]}}


@pytest.fixture(scope="module")
def page() -> dict:
    ok = {k: {"cut": []} for k in KEYS}
    return {"source": "chrome-cloud", "ids": {i: [{"name": "n", "ok": True}] for i in V.T32_IDS}, "features": {f: True for f in V.UI_FEATURES}, "console_errors": [], "stray_words": [], "external_requests": 0,
            "tabs": {f"{t}|{w}": copy.deepcopy(ok) for t in V.THEMES for w in V.WINDOWS}, "gallery_shots": [str(i) for i in range(V.GALLERY_SHOTS)], "typed": {"cases": V.TYPED_IN_PAGE_MIN, "wrong": []},
            "walk": {t: {"pointer_events": 0, "key_events": 90, "steps_done": list(V.WALK_STEPS), "pdf_exported": True} for t in V.THEMES},
            "stale": {t: {"after_change": {m: "stale" for m in V.STALE}, "after_solve": {m: "solved" for m in V.STALE}, "words_shown": True} for t in V.THEMES},
            "speed": {"typing_ms": [49.0] * 10, "renderer": "r", "view_2d": {"fps": 60.0, "parts": 200}, "view_3d": {"fps": 60.0, "parts": 200}, "plot": {"fps": 30.0, "points": 10000}, "scatter": {"fps": 30.0, "points": 5000}, "flow": {"fps": 30.0, "width": 1280}},
            "contrast": {t: {k: {"samples": 40, "worst_text": V.TEXT[t], "worst_line": V.LINE[t]} for k in KEYS} for t in V.THEMES},
            "grids": {t: {"behind_words": 1.5, "plot_grid": 2.4, "weakest_curve": V.LINE[t]} for t in V.THEMES},
            "controls": {t: {"edges": V.FIELDS_MIN, "weak": [], "selected": {s: {"ratio": 3.0} for s in V.SELECTED}, "focus": {"kinds": 6, "thinnest_px": V.FOCUS_PX[t], "weakest": V.LINE[t]}} for t in V.THEMES},
            "windows_contrast": {"starts_dark": True, "starts_light": True, "choice_kept": True, "more_contrast_starts": True, "tabs": {k: {"weak": [], "cut": []} for k in KEYS}, "selected": {s: True for s in V.SELECTED}, "states": {"solved": True, "stale": True, "failed": True}},
            "layout": {k: True for k in ("width_after_restart", "preset_after_restart", "each_page_its_own", "reset", "keyboard")},
            "tour": {k: True for k in ("offered_on_first_start", "app_usable_while_offered", "not_offered_again", "from_help", "from_palette", "escape_ends", "focus_back", "by_keyboard", "remembered_when_done", "not_on_a_later_version_start")},
            "tour_steps": {f"{t}|{w}": {f"t{i}": {"target_shown": True, "card_beside": True, "card_whole": True, "card_readable": True} for i in range(5)} for t in V.THEMES for w in V.WINDOWS},
            "evaluate": {"steps": [{"id": f"e{i}", "open_before": True, "done_by_itself": True, "waited_s": 8.0} for i in range(len(V.EVALUATE_PAGES))]}, "guide": {p: {"shown": True, "dead_links": []} for p in PAGES}, "methods": {m: {"drawn": 1, "errors": 0} for m in V.METHODS_PAGES},
            "f1": {k: {"fields": 9, "without": []} for k in KEYS}, "f1_text_min": V.FIELD_TEXT, "tutorials": {f"tut-{i}": {"steps": 2, "wrong": []} for i in range(len(V.EXAMPLES))}, "numbers": {k: [] for k in KEYS},
            "faults": {k: {"gone": True} for k in V.FAULTS}, "page_switch": {k: {"first_ms": 149.0, "later_ms": [40.0] * V.LATER_VISITS_MIN} for k in KEYS}, "keyboard": {"tabs": {k: {"focusable": 9, "reached": 9} for k in KEYS}}}


SIZES = {"source": "github-windows", "sidecar_bytes": 699e6, "installer_bytes": 299e6, "help_in_build": True, "examples_in_build": True, "packages_as_before": True}
CLEAN = {"source": "github-windows", "steps": {"installed_silently": True, "started": True, "version_shown": True, "tour_offered": True, "removed": True, "shell_visible_s": 9.0, "shell_visible_again_s": 1.9, "examples": [{"example": x, "equal_to_golden": True} for x in V.EXAMPLES], "processes_left": 0, "files_left": []}}
CAPTURE = {"source": "cloud", "pages": len(PAGES), "control_packet_seen": True, "packets_off_machine": 0}
K0, P0 = KEYS[0], next(iter(PAGES))

UI_CHECKS = {"c2": lambda u, e, r: V.c2(u, r), "c5": lambda u, e, r: V.c5(u), "c6": lambda u, e, r: V.c6(u), "c7": lambda u, e, r: V.c7(u, r), "h1": lambda u, e, r: V.h1(u, r), "h2": lambda u, e, r: V.h2(u), "h3": lambda u, e, r: V.h3(u, r), "h4": lambda u, e, r: V.h4(u, r),
             "l1": lambda u, e, r: V.l1(u, r), "g1": lambda u, e, r: V.g1(u), "g2": lambda u, e, r: V.g2(u, r), "d2": lambda u, e, r: V.d2(u, r), "d3": lambda u, e, r: V.d3(u, r), "n1": lambda u, e, r: V.n1(u, r), "f1": lambda u, e, r: V.f1(u), "p1": lambda u, e, r: V.p1(u),
             "p2": lambda u, e, r: V.p2(u, r), "p3": lambda u, e, r: V.p3(u, r), "c3": lambda u, e, r: V.c3(e, u), "g3": lambda u, e, r: V.g3(e, u, r), "d1": lambda u, e, r: V.d1(e, u, r), "v1": lambda u, e, r: V.v1(e, u, r)}
ENGINE_CHECKS = {"c3": UI_CHECKS["c3"], "g3": UI_CHECKS["g3"], "v1": UI_CHECKS["v1"], "c4": lambda u, e, r: V.c4(e), "d5": lambda u, e, r: V.d5(e, r), "v2": lambda u, e, r: V.v2(e, r), "e1": lambda u, e, r: V.e1(e), "a1": lambda u, e, r: V.a1(e), "z1": lambda u, e, r: V.z1(e)}

# check | where in the page record | what misses the threshold by a little
UI_BAD = [("c2", ("tabs", "hc-dark|1280x720", K0, "cut"), ["out by 2 px"]), ("c2", ("tabs", "light|1536x864"), {}), ("c2", ("gallery_shots",), ["a"] * 12), ("c3", ("typed", "cases"), 9), ("c3", ("typed", "wrong"), ["4 in"]),
          ("c5", ("walk", "light", "pointer_events"), 1), ("c5", ("walk", "hc-light", "steps_done"), list(V.WALK_STEPS[:4])), ("c5", ("walk", "dark", "pdf_exported"), False), ("c6", ("stale", "dark", "after_change", "mc"), "solved"), ("c6", ("stale", "hc-dark", "after_solve", "flight"), "stale"),
          ("c6", ("stale", "light", "words_shown"), None), ("c7", ("speed", "typing_ms"), [49.0] * 9 + [50.0]), ("c7", ("speed", "view_2d", "fps"), 59.9), ("c7", ("speed", "plot", "points"), 9999), ("c7", ("speed", "flow", "fps"), 29.9), ("c7", ("page_switch", K0, "first_ms"), 150.0),
          ("h1", ("contrast", "hc-dark", K0, "worst_text"), 6.99), ("h1", ("contrast", "light", K0, "worst_line"), 2.99), ("h1", ("contrast", "dark"), {}), ("h2", ("grids", "hc-light", "behind_words"), 1.51), ("h2", ("grids", "dark", "plot_grid"), 2.51), ("h2", ("grids", "dark", "plot_grid"), 1.1),
          ("h2", ("grids", "hc-dark", "weakest_curve"), 4.4), ("h3", ("controls", "dark", "weak"), ["select 2.9"]), ("h3", ("controls", "dark", "edges"), V.FIELDS_MIN - 1), ("h3", ("controls", "hc-dark", "selected", "sidebar", "ratio"), 2.9), ("h3", ("controls", "hc-dark", "focus", "thinnest_px"), 2.0),
          ("h4", ("windows_contrast", "choice_kept"), False), ("h4", ("windows_contrast", "tabs"), {}), ("h4", ("windows_contrast", "states", "stale"), False), ("l1", ("layout", "reset"), False), ("g1", ("tour", "not_offered_again"), False), ("g1", ("tour", "focus_back"), None),
          ("g2", ("tour_steps", "dark|1280x720", "t3", "card_beside"), False), ("g2", ("tour_steps", "hc-light|1920x1080"), {}), ("g3", ("evaluate", "steps", 2, "done_by_itself"), False), ("g3", ("evaluate", "steps", 2, "waited_s"), 700.0), ("d1", ("guide", P0, "dead_links"), ["#x"]), ("d1", ("guide", P0, "shown"), False),
          ("d2", ("methods", "solid", "errors"), 1), ("d2", ("methods", "hybrid", "drawn"), 0), ("d3", ("f1", K0, "without"), ["Mach"]), ("d3", ("f1_text_min",), 10), ("d3", ("f1", K0, "fields"), None), ("d3", ("f1", K0, "fields"), 8 - 9 * (len(KEYS) - 1) + V.FIELDS_MIN - 9), ("v1", ("tutorials", "tut-3", "wrong"), ["step 2"]), ("v1", ("tutorials", "tut-3", "steps"), 1),
          ("n1", ("numbers", K0), ["AER-01"]), ("f1", ("faults", "largest_text", "gone"), False), ("p1", ("ids", "SH-11"), []), ("p1", ("ids", "SH-11"), [{"name": "n", "ok": False}]), ("p1", ("features", "f1_field"), False), ("p1", ("console_errors",), ["x"]), ("p1", ("external_requests",), 1),
          ("p2", ("page_switch", K0, "later_ms"), [40.0] * 4 + [150.0]), ("p2", ("page_switch", K0, "later_ms"), [40.0] * 4), ("p3", ("keyboard", "tabs", K0, "reached"), 8)]
ENGINE_BAD = [("c3", ("typed", "cases"), 29), ("c4", ("coverage", "missing"), ["LIQ-03"]), ("c4", ("coverage", "ids"), 100), ("g3", ("promised", "rows", 1, "ok"), False), ("g3", ("promised", "rows"), [{"ok": True}] * 4), ("d5", ("search", "guides", P0), False), ("d5", ("search", "words", "parachute"), False),
              ("v1", ("tutorial_numbers", "rows", 0, "ok"), False), ("v1", ("tutorial_numbers", "rows"), [{"tutorial": "tut-0", "ok": True}]), ("v2", ("validation_page", "cases"), ["V-B-01"]), ("v2", ("validation_page", "placeholders"), ["worst of ?"]), ("v2", ("validation_page", "failed"), ["x"]),
              ("v2", ("validation_page", "known_failures"), ["FR-T99-01"]), ("e1", ("goldens", "rows", 3, "worst_rel"), 1.1e-9), ("e1", ("goldens", "rows", 3, "missing"), ["a"]), ("e1", ("goldens", "rows", 3, "not_solved"), ["mc"]), ("a1", ("api", "features", "fields"), False), ("z1", ("unchanged", "rows", 5, "equal"), False),
              ("z1", ("unchanged", "before_commit"), "?")]


def changed(doc: dict, path: tuple, value) -> dict:
    d = copy.deepcopy(doc)
    x = d
    for k in path[:-1]:
        x = x[k]
    x[path[-1]] = value
    return d


@pytest.mark.parametrize("name", sorted({**UI_CHECKS, **ENGINE_CHECKS}))
def test_passes_what_meets_the_threshold(name, engine, page, repo):
    ok, msg = {**UI_CHECKS, **ENGINE_CHECKS}[name](page, engine, repo)
    assert ok is True, msg


@pytest.mark.parametrize("name, path, value", UI_BAD, ids=[f"{n}-{'.'.join(map(str, p))}"[:70] for n, p, _ in UI_BAD])
def test_refuses_a_page_record_that_misses(name, path, value, engine, page, repo):
    assert UI_CHECKS[name](changed(page, path, value), engine, repo)[0] is not True


@pytest.mark.parametrize("name, path, value", ENGINE_BAD, ids=[f"{n}-{'.'.join(map(str, p))}"[:70] for n, p, _ in ENGINE_BAD])
def test_refuses_an_engine_record_that_misses(name, path, value, engine, page, repo):
    assert ENGINE_CHECKS[name](page, changed(engine, path, value), repo)[0] is not True


def test_missing_and_unnamed_sources(engine, page, repo):
    for fn in UI_CHECKS.values():
        assert fn(None, engine, repo)[0] is False and fn({**page, "source": "somewhere"}, engine, repo)[0] is False
    for fn in ENGINE_CHECKS.values():
        assert fn(page, None, repo)[0] is False and fn(page, {**engine, "source": "dev"}, repo)[0] is False


def test_repository_checks(repo, tmp_path):
    assert V.b1(repo)[0] and V.b2(repo)[0] and V.d4(repo)[0] and V.q1(repo)[0]
    for rel, old, new, fn in (("docs/competitive_v1.0.md", "| equal |", "| slower |", V.b1), ("docs/competitive_v1.0.md", "job L3 flyer 2 ", "another ", V.b1), ("CHANGELOG.md", "FR-T19-02", "", V.b2), ("app/src-tauri/Cargo.toml", "1.0.0", "0.5.0", V.b2), ("data/help/glossary.json", "Blowdown", "Blow", V.d4),
                              ("PLAN.md", "| Release v1.0 |", "| Release |", V.q1), ("UI_SPEC.md", "SH-11", "SH-12", V.q1), ("docs/adr/ADR-036-x.md", "UI-08", "UI-09", V.q1)):
        f = repo / rel
        was = f.read_text(encoding="utf-8")
        assert old in was
        f.write_text(was.replace(old, new), encoding="utf-8")
        try:
            assert fn(repo)[0] is False, (rel, new)
        finally:
            f.write_text(was, encoding="utf-8")


@pytest.mark.parametrize("rel, change, fn", [("data/help/guide.json", lambda d: d["pages"].pop(3), "d1"), ("data/help/guide.json", lambda d: d["pages"][2]["tabs"].update(Other=many(9)), "d1"), ("data/help/guide.json", lambda d: d["pages"][2].update(methods=["nowhere"]), "d1"),
                                             ("data/help/methods.json", lambda d: d["pages"][1].update(covers=[]), "d2"), ("data/help/methods.json", lambda d: d["pages"][4]["blocks"][0].update(refs=[]), "d2"), ("data/help/methods.json", lambda d: d["pages"].pop(2), "d2"),
                                             ("data/help/tutorials.json", lambda d: d["tutorials"].pop(6), "v1"), ("examples/index.json", lambda d: d["examples"][5].update(tutorial=None), "v1"), ("data/help/evaluate.json", lambda d: d["tour"][0].update(text=many(V.TOUR_WORDS + 1)), "g2"),
                                             ("data/help/evaluate.json", lambda d: d["evaluate"][0].update(actions=160), "g3"), ("data/help/evaluate.json", lambda d: d["evaluate"].pop(), "g3")])
def test_refuses_help_that_misses(rel, change, fn, engine, page, repo):
    f = repo / rel
    was = f.read_text(encoding="utf-8")
    d = json.loads(was)
    change(d)
    f.write_text(json.dumps(d), encoding="utf-8")
    try:
        assert UI_CHECKS[fn](page, engine, repo)[0] is False
    finally:
        f.write_text(was, encoding="utf-8")


def test_windows_records(page):
    assert V.s1(SIZES)[0] and V.i1(CLEAN)[0] and V.c8(page, CAPTURE)[0]
    for k, v in (("sidecar_bytes", 701e6), ("installer_bytes", 301e6), ("packages_as_before", False), ("help_in_build", None), ("source", "cloud")):
        assert V.s1({**SIZES, k: v})[0] is False
    for k, v in (("tour_offered", False), ("examples", CLEAN["steps"]["examples"][:9]), ("processes_left", 1), ("files_left", ["a"]), ("shell_visible_again_s", 2.1)):
        assert V.i1({**CLEAN, "steps": {**CLEAN["steps"], k: v}})[0] is False
    for k, v in (("packets_off_machine", 1), ("control_packet_seen", False), ("pages", 3), ("source", "?")):
        assert V.c8(page, {**CAPTURE, k: v})[0] is False
    assert V.c8({**page, "external_requests": 1}, CAPTURE)[0] is False and V.s1(None)[0] is False and V.i1(None)[0] is False and V.c8(page, None)[0] is False


def test_other_products_names(tmp_path):
    js = tmp_path / "app/ui/shell/js"
    js.mkdir(parents=True)
    (tmp_path / "app/ui/shell/index.html").write_text("<p>x</p>", encoding="utf-8")
    (js / "a.js").write_text('// as in OpenRocket\nlabel("Import an OpenRocket file (.ork)");', encoding="utf-8")
    assert V.c9(tmp_path)[0]
    (js / "a.js").write_text('label("Looks like ShockXRay");', encoding="utf-8")
    assert V.c9(tmp_path)[0] is False


def test_contrast_of_mixed_colours():
    css = ":root { --m: color-mix(in srgb, var(--x) 50%, var(--text)); --x: #000000; --same: var(--x); }"
    plain, mixed = K.parse_shared(css)
    assert K.mixed_colour({**plain, "text": "#FFFFFF"}, mixed, "m") == "#808080" and K.mixed_colour(plain, mixed, "same") == "#000000" and K.mixed_colour(plain, mixed, "none") is None
    bad = K.CSS.read_text(encoding="utf-8").replace("--text-muted: #E0E0E0", "--text-muted: #707070")
    r = K.check(K.parse_tokens(bad), text_min=V.TEXT, line_min=V.LINE, extra=V.EXTRA_LINES)
    assert any(f["theme"] == "hc-dark" and f["fg"] == "text-muted" for f in r["fails"])
    assert not any("dom-cg" in m for m in r["missing"])


def test_reads_every_page_from_nav():
    assert len(PAGES) >= 24 and "home/" in KEYS and "certification/FMEA" in KEYS and "gallery/" not in KEYS


SOFT = "ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero)), SwiftShader driver)"
UHD = "ANGLE (Intel, Intel(R) UHD Graphics 620 (0x00005917) Direct3D11 vs_5_0 ps_5_0, D3D11)"


def _laptop(tmp_path, fps=60.06, renderer=UHD, parts=221, ours=None):
    d = tmp_path / "results" / "T24"
    d.mkdir(parents=True)
    (d / "laptop_fps.json").write_text(json.dumps({"fps": fps, "components": parts, "renderer": renderer}), encoding="utf-8")
    (d / "ui.json").write_text(json.dumps({"view3d": {"draw_calls": 26, "triangles": 117816}}), encoding="utf-8")
    if ours:
        (tmp_path / "results" / "T32").mkdir()
        (tmp_path / "results" / "T32" / "laptop_speed.json").write_text(json.dumps(ours), encoding="utf-8")
    return tmp_path


HERE = {"fps": 34.3, "parts": 221, "work_ms": 0.4, "frames_differ": True, "draw_calls": 26, "triangles": 117816}


def test_the_3d_rate_comes_from_the_laptop_when_the_processor_draws(tmp_path):
    ok, msg = V.rate_3d(HERE, SOFT, _laptop(tmp_path))
    assert ok and "60 on the laptop's UHD 620 (T24" in msg and "34 when the processor draws it" in msg


@pytest.mark.parametrize("change", [{"draw_calls": 27}, {"triangles": 117817}, {"triangles": None}, {"work_ms": 4.1}, {"frames_differ": False}, {"parts": 199}])
def test_a_heavier_picture_needs_a_new_measurement(tmp_path, change):
    assert not V.rate_3d({**HERE, **change}, SOFT, _laptop(tmp_path))[0]


@pytest.mark.parametrize("laptop", [{"fps": 59.9}, {"renderer": SOFT}, {"renderer": "ANGLE (NVIDIA)"}, {"parts": 199}])
def test_the_laptop_must_have_shown_it(tmp_path, laptop):
    assert not V.rate_3d(HERE, SOFT, _laptop(tmp_path, **laptop))[0]


def test_a_newer_laptop_measurement_counts_before_the_old_one(tmp_path):
    slow = {"renderer": UHD, "view_3d": {**HERE, "fps": 55.0}}
    assert not V.rate_3d(HERE, SOFT, _laptop(tmp_path, ours=slow))[0]


def test_with_a_graphics_unit_only_the_rate_here_counts(tmp_path):
    assert V.rate_3d({"fps": 60.0, "parts": 200}, UHD, _laptop(tmp_path))[0]
    assert not V.rate_3d({**HERE, "fps": 59.9}, UHD, tmp_path / "none")[0]
    assert not V.rate_3d(HERE, SOFT, tmp_path / "none")[0]
