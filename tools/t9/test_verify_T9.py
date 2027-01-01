"""Negative tests of verify_T9: every check passes on a complete, good result and fails on each
planted fault (wrong source, a number past its threshold, a missing part). No engine needed."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T9 as v  # noqa: E402


def good_engine() -> dict:
    rao_rows = []
    for r in v.RAO_TABLE["rows"]:
        cone = v.RAO_TABLE["cone_length"][r["eps"]]
        rao_rows.append({"fraction": r["fraction"], "eps": r["eps"], "length_over_rt": r["fraction"] * cone * 1.0004,
                         "theta_n_deg": r["theta_n"], "theta_e_deg": r["theta_e"], "angles_measured_on": "contour"})
    motors = [{"name": f"m{i}", "motor_flag": i == 0, "nozzle_flag": i == 0, "pe_over_pa_min": 0.2 + 0.2 * i} for i in range(4)]
    alt_rows = [{"altitude_m": h, "pa_Pa": pa, "thrust_N": 1000.0 - pa * 1e-3} for h, pa in v.US76_PA.items()]
    job = {"finished": {"state": "done", "result_stored": True, "progress_events": 5}, "cancel_ms": [20, 30, 25, 40, 35],
           "ended": "cancelled", "result_stored": False, "runs_added": 0}
    stale_after = {"solid": "stale", "nozzle": "stale", "loss_inputs_stale": True}
    return {
        "source": "laptop",
        "rao": {"rows": rao_rows, "cone": [{"eps": e, "length_over_rt": L} for e, L in v.RAO_TABLE["cone_length"].items()]},
        "conical": {"lambda_15deg": 0.98296, "rows": [{"half_angle_deg": a, "length_rel": 1e-14, "joint_position_m": 0.0, "joint_slope_rad": 1e-12}
                                                     for a in (12.0, 15.0, 18.0)],
                    "bell_joints": {"joint_position_m": 0.0, "joint_slope_rad": 1e-10},
                    "dimensions": {"throat_diameter_m": 0.014, "exit_diameter_m": 0.04, "length_m": 0.05, "area_ratio": 8.0,
                                   "upstream_radius_m": 0.0105, "downstream_radius_m": 0.0027}},
        "quasi1d": {"rows": [{"quantity": q, "mach": m, "ours": t * 1.0001} for q, m, t in v.NACA_1135],
                    "inverse": {"subsonic": 1e-13, "supersonic": 1e-13}, "profile": {"throat_mach_is_one": True}},
        "separation": {"same_function": True, "function": "rocketstudio.nozzle.separation.summerfield_separates", "motors": motors,
                       "schmucker": [{"mach": m, "ours": (1.88 * m - 1.0) ** -0.64} for m in (2.0, 2.5, 3.0)],
                       "labels": {"summerfield": {"badge": "ESTIMATE", "label": "screening"},
                                  "schmucker": {"badge": "ESTIMATE", "label": "Screening"}}},
        "altitude": {"rows": alt_rows, "thrust_vac_N": 1000.0, "exit_area_m2": 1e-3, "isp_identity_rel": 0.0,
                     "screening_altitudes_m": [0.0, 1500.0, 3000.0], "chosen_altitudes_m": [1500.0, 3000.0]},
        "dxf": {"nozzle": [{"type": t, "points": 240, "points_reread": 240, "max_deviation_m": 4e-10, "preview_hash": "abc", "file_hash": "abc",
                            "units": "mm"} for t in ("conical", "bell")],
                "motor": {"section_max_deviation_m": 4e-10, "port_max_deviation_m": 5e-10,
                          "title_block": {k: "x" for k in ("project", "drawing", "scale", "units", "date", "revision", "state", "app")}}},
        "contours": {"motors": [{"name": n, "stored_in_result": True, "levels": 33, "segments_with_port": 2, "segments_with_contours": 2}
                                for n in ("a", "b", "c")],
                     "bates_circle_error_m": 0.0, "map_front_error_cells": 0.3, "map_backend": "scikit-fmm", "fmm_calls_in_view": 0},
        "jobs": {"through": "sidecar job system", "solid.simulate": copy.deepcopy(job), "solid.size": copy.deepcopy(job)},
        "stale": {"before": {"solid": "solved", "nozzle": "solved"}, "after_throat_on_solid": dict(stale_after),
                  "after_throat_on_nozzle_page": dict(stale_after), "after_undo": {"solid": "solved", "nozzle": "solved"}, "one_input": True},
        "view": {**{n: {"badge": "ESTIMATE", "thermo_source": "NASA CEA 3.0, shifting equilibrium"} for n in ("review", "burnback", "nozzle")},
                 "unverified": [{"item": i, "verified": False, "shown_as_verified": False, "note": "not checked against the source"}
                                for i in ("burn-rate ranges", "erosive screening", "retention screening")]},
        "exports": {k: True for k in ("eng", "rse", "csv", "dxf_section", "dxf_port", "nozzle_dxf", "nozzle_csv")},
    }


def good_ui(tmp: Path | None = None) -> dict:
    shots = [{"page": p, "tab": t, "theme": th, "file": f"{p}_{t.lower()}_{th}_1536x864.png", "w": 1536, "h": 864, "console_errors": [],
              "overflow_x": False} for p, t, th in v.SHOTS]
    cancel = {"cancel_ms": 60.0, "state": "cancelled", "cancel_button_shown": True, "progress_shown": True}
    unv = {"badge_shown": True, "popover_opens": True, "says_not_verified": True}
    return {
        "source": "webview2", "coverage": {i: [{"name": "x", "ok": True}] for i in v.UX_IDS}, "screenshots": shots,
        "all_console_errors": [], "requests": {"external": []},
        "perf": {"burnback": {"runs": [{"fps": 58.0, "seconds": 3.2}] * 3, "gpu_renderer": "ANGLE (Intel, Intel(R) UHD Graphics 620)",
                              "fmm_calls_while_playing": 0, "frames_differ": True},
                 "page_switch_during_job_ms": [30, 35, 40, 28, 33, 31], "job_running_during_switches": True,
                 "preview_ms": [8, 9, 12, 7, 10], "ui_cancel": {"solid.simulate": dict(cancel), "solid.size": dict(cancel)}},
        "stale": {"before": {"solid": "solved"}, "edited_on": "solid", "also_from_other_page": True,
                  "after_throat": {"solid": "stale", "nozzle": "stale", "review_badge_stale": True, "review_dimmed": True,
                                   "primary_text": "Simulate again", "nozzle_page_badge_stale": True, "loss_inputs_stale_note": True},
                  "after_solve": {"solid": "solved", "review_badge_stale": False}},
        "loss_inputs": {"from": "project", "read_only": {k: True for k in ("half_angle_rad", "throat_diameter_m", "time_s", "lstar_m")},
                        "values_match_project": True, "page_layout_keeps_copy": False},
        "badges": {"kpi_badges": ["ESTIMATE"], "kpi_badge_count": 5, "thermo_source_shown": True, "verified_shown_anywhere": False,
                   "unverified": {i: dict(unv) for i in ("burn-rate ranges", "erosive screening", "retention screening")}},
    }


def setp(d: dict, path: str, value):
    keys = path.split("/")
    cur = d
    for k in keys[:-1]:
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    last = keys[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value
    return d


ENGINE_CHECKS = {"n1": v.n1, "n2": v.n2, "n3": v.n3, "s1": v.s1, "a1": v.a1, "d1": v.d1, "d2": v.d2, "c1": v.c1, "j1": v.j1, "g1": v.g1,
                 "e1": v.e1, "x1": v.x1}


@pytest.mark.parametrize("name", sorted(ENGINE_CHECKS))
def test_engine_checks_pass_on_good_data_and_need_the_laptop(name):
    ok, msg = ENGINE_CHECKS[name](good_engine())
    assert ok, msg
    assert not ENGINE_CHECKS[name](None)[0]
    assert not ENGINE_CHECKS[name](dict(good_engine(), source="cloud-dry-run"))[0]


ENGINE_FAULTS = [
    ("n1", "rao/rows/0/length_over_rt", 6.45 * 1.011), ("n1", "rao/rows/2/theta_n_deg", 32.0 * 1.011), ("n1", "rao/rows/5/theta_e_deg", 18.0 * 0.989),
    ("n1", "rao/rows/1/angles_measured_on", "table"), ("n1", "rao/cone/0/length_over_rt", 8.07 * 1.011), ("n1", "rao/rows/3", {"fraction": 0.7, "eps": 10}),
    ("n2", "conical/lambda_15deg", 0.9831), ("n2", "conical/rows/1/length_rel", 1e-8), ("n2", "conical/rows/0/joint_slope_rad", 1e-5),
    ("n2", "conical/rows", [{"half_angle_deg": 15.0, "length_rel": 0.0, "joint_position_m": 0.0, "joint_slope_rad": 0.0}] * 3),
    ("n2", "conical/dimensions/downstream_radius_m", None), ("n2", "conical/bell_joints/joint_position_m", 1e-6),
    ("n3", "quasi1d/rows/2/ours", 4.235 * 1.0011), ("n3", "quasi1d/inverse/subsonic", 1e-8), ("n3", "quasi1d/profile/throat_mach_is_one", False),
    ("s1", "separation/same_function", False), ("s1", "separation/motors/1/nozzle_flag", True), ("s1", "separation/motors/0/motor_flag", False),
    ("s1", "separation/schmucker/0/ours", 0.47), ("s1", "separation/labels/schmucker/badge", "VERIFIED"), ("s1", "separation/motors", []),
    ("a1", "altitude/rows/1/pa_Pa", 54048.0 * 1.0011), ("a1", "altitude/rows/2/pa_Pa", 22632.0), ("a1", "altitude/rows/3/thrust_N", 990.0), ("a1", "altitude/isp_identity_rel", 1e-6),
    ("a1", "altitude/screening_altitudes_m", [1500.0, 3000.0]),
    ("d1", "dxf/nozzle/0/max_deviation_m", 1.1e-6), ("d1", "dxf/nozzle/1/file_hash", "other"), ("d1", "dxf/nozzle/0/points_reread", 239),
    ("d1", "dxf/nozzle/1/type", "conical"), ("d1", "dxf/nozzle/0/units", "m"),
    ("d2", "dxf/motor/port_max_deviation_m", 2e-6), ("d2", "dxf/motor/title_block/revision", ""),
    ("c1", "contours/motors/0/stored_in_result", False), ("c1", "contours/bates_circle_error_m", 1e-8), ("c1", "contours/map_front_error_cells", 0.8),
    ("c1", "contours/fmm_calls_in_view", 1), ("c1", "contours/map_backend", "own"), ("c1", "contours/motors/2/segments_with_contours", 1),
    ("j1", "jobs/solid.simulate/cancel_ms", [20, 30, 25, 40, 201]), ("j1", "jobs/solid.size/cancel_ms", [20, 30]),
    ("j1", "jobs/solid.size/result_stored", True), ("j1", "jobs/solid.simulate/runs_added", 1), ("j1", "jobs/solid.simulate/finished/state", "failed"),
    ("j1", "jobs/through", "direct function call"),
    ("g1", "stale/after_throat_on_nozzle_page/solid", "solved"), ("g1", "stale/after_throat_on_solid/loss_inputs_stale", False),
    ("g1", "stale/after_undo/nozzle", "stale"), ("g1", "stale/one_input", False),
    ("e1", "view/review/badge", "VERIFIED"), ("e1", "view/nozzle/thermo_source", ""), ("e1", "view/unverified/1/shown_as_verified", True),
    ("e1", "view/unverified/0/verified", True),
    ("x1", "exports/nozzle_dxf", False), ("x1", "exports/rse", None),
]


@pytest.mark.parametrize("name,path,value", ENGINE_FAULTS)
def test_engine_checks_fail_on_planted_faults(name, path, value):
    ok, msg = ENGINE_CHECKS[name](setp(good_engine(), path, value))
    assert not ok, f"{name} passed with {path} = {value!r}: {msg}"


def test_n1_reports_the_uncounted_printed_value():
    ok, msg = v.n1(good_engine())
    assert ok and "9.96" in msg and "not counted" in msg
    # every other printed value is counted: 5 lengths + 12 angles + 3 cone lengths
    assert msg.startswith("20 values")


UI_CHECKS = {"u1": v.u1, "p1": v.p1, "p2": v.p2, "t1": v.t1, "l1": v.l1, "b1": v.b1}


@pytest.mark.parametrize("name", sorted(UI_CHECKS))
def test_ui_checks_pass_on_good_data_and_need_webview2(name):
    ok, msg = UI_CHECKS[name](good_ui())
    assert ok, msg
    assert not UI_CHECKS[name](None)[0]
    assert not UI_CHECKS[name](dict(good_ui(), source="chrome-cloud"))[0]


UI_FAULTS = [
    ("u1", "coverage/UX-SM4", []), ("u1", "coverage/UX-N3", [{"name": "dxf preview", "ok": False}]),
    ("p1", "perf/burnback/runs", [{"fps": 58.0, "seconds": 3.2}, {"fps": 29.4, "seconds": 3.2}, {"fps": 58.0, "seconds": 3.2}]),
    ("p1", "perf/burnback/runs", [{"fps": 58.0, "seconds": 3.2}] * 2), ("p1", "perf/burnback/runs", [{"fps": 58.0, "seconds": 1.0}] * 3),
    ("p1", "perf/burnback/gpu_renderer", "ANGLE (AMD, Radeon RX 540)"), ("p1", "perf/burnback/fmm_calls_while_playing", 3),
    ("p1", "perf/burnback/frames_differ", False),
    ("p2", "perf/page_switch_during_job_ms", [30, 35, 40, 28, 33, 150]), ("p2", "perf/page_switch_during_job_ms", [30, 35]),
    ("p2", "perf/job_running_during_switches", False), ("p2", "perf/preview_ms", [8, 9, 12, 7, 50]),
    ("p2", "perf/ui_cancel/solid.size/cancel_ms", 230.0), ("p2", "perf/ui_cancel/solid.simulate/cancel_button_shown", False),
    ("t1", "stale/after_throat/review_badge_stale", False), ("t1", "stale/after_throat/nozzle", "solved"),
    ("t1", "stale/after_solve/solid", "stale"), ("t1", "stale/also_from_other_page", False), ("t1", "stale/after_throat/loss_inputs_stale_note", False),
    ("l1", "loss_inputs/from", "page"), ("l1", "loss_inputs/read_only/time_s", False), ("l1", "loss_inputs/page_layout_keeps_copy", True),
    ("b1", "badges/kpi_badges", ["ESTIMATE", "VERIFIED"]), ("b1", "badges/verified_shown_anywhere", True),
    ("b1", "badges/unverified/erosive screening/popover_opens", False), ("b1", "badges/thermo_source_shown", False),
]


@pytest.mark.parametrize("name,path,value", UI_FAULTS)
def test_ui_checks_fail_on_planted_faults(name, path, value):
    ok, msg = UI_CHECKS[name](setp(good_ui(), path, value))
    assert not ok, f"{name} passed with {path} = {value!r}: {msg}"


def test_s2_needs_every_screenshot_on_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "OUT", tmp_path)
    ui = good_ui()
    (tmp_path / "ui").mkdir()
    assert not v.s2(ui)[0]                                         # files not on disk
    for s in ui["screenshots"]:
        (tmp_path / "ui" / s["file"]).write_bytes(b"\x89PNG" + b"0" * 6000)
    assert v.s2(ui)[0]
    assert not v.s2(setp(copy.deepcopy(ui), "screenshots/3/console_errors", ["boom"]))[0]
    assert not v.s2(setp(copy.deepcopy(ui), "requests/external", ["https://example.org/x.js"]))[0]
    assert not v.s2(dict(ui, screenshots=ui["screenshots"][:-1]))[0]
    assert not v.s2(setp(copy.deepcopy(ui), "screenshots/0/w", 1280))[0]
    assert not v.s2(dict(ui, source="chrome-cloud"))[0]


def test_a2_needs_three_passing_cases():
    rows = [{"id": f"V-NOZ-0{i}", "reference": "pass", "golden": "pass"} for i in (1, 2, 3)]
    on_disk = sorted(p.parent.name for p in (v.ROOT / "validation" / "cases").glob("V-NOZ-*/case.yaml"))
    assert v.a2({"source": "laptop", "cases": rows})[0] is (on_disk == ["V-NOZ-01", "V-NOZ-02", "V-NOZ-03"])
    assert not v.a2({"source": "laptop", "cases": rows[:2]})[0]
    assert not v.a2({"source": "laptop", "cases": [dict(rows[0], reference="fail")] + rows[1:]})[0]
    assert not v.a2({"source": "cloud-dry-run", "cases": rows})[0]
    assert not v.a2(None)[0]


def _page_tree(tmp_path: Path, extra_js: str = "", extra_css: str = "") -> tuple[Path, Path]:
    pages, css = tmp_path / "pages", tmp_path / "css"
    pages.mkdir(parents=True)
    css.mkdir(parents=True)
    for n in v.PAGE_FILES:
        (pages / n).write_text('import { plot } from "../components/plot.js";\nexport const x = pageFrame("p", {});\n' + extra_js, encoding="utf-8")
    (css / "tokens.css").write_text(":root { --accent: #3B82F6; }\n", encoding="utf-8")
    (css / "pages.css").write_text(".seg-card { color: var(--text); }\n" + extra_css, encoding="utf-8")
    return pages, css


@pytest.mark.parametrize("js,css", [
    ('const c = "#ff0000";\n', ""), ("ctx.fillStyle = 'rgba(0,0,0,0.5)';\n", ""), ("", ".x { border: 1px solid #334155; }\n"),
    ('await fetch("/v1/solid/review");\n', ""), ("const r = a * Math.pow(p, n);\n", ""), ("const F = cf * pc * At * cstar;\n", ""),
    ("new uPlot(opts, data, el);\n", ""),
])
def test_k1_rejects_literals_network_calls_and_engine_arithmetic(tmp_path, js, css):
    assert v.page_problems(*_page_tree(tmp_path / "good")) == []
    assert v.page_problems(*_page_tree(tmp_path / "bad", js, css))


def test_k1_needs_every_page_file(tmp_path):
    pages, css = _page_tree(tmp_path)
    (pages / "solid_burnback.js").unlink()
    assert any("solid_burnback.js missing" in p for p in v.page_problems(pages, css))


def _adr_tree(tmp_path: Path, decision: str, row: str, req: str = "numpy==2.3.5\n", spec: str = "hidden = ['skfmm']\n") -> Path:
    (tmp_path / "docs/adr").mkdir(parents=True)
    (tmp_path / "engine").mkdir()
    (tmp_path / "app/sidecar").mkdir(parents=True)
    (tmp_path / "docs/adr/ADR-009-nozzle-dxf.md").write_text(f"# ADR-009\nStatus: Accepted\nDecision: {decision}\n", encoding="utf-8")
    (tmp_path / "docs/licences.md").write_text(f"| Item | Use |\n{row}\n", encoding="utf-8")
    (tmp_path / "engine/requirements.txt").write_text(req, encoding="utf-8")
    (tmp_path / "app/sidecar/rocketstudio-sidecar.spec").write_text(spec, encoding="utf-8")
    return tmp_path


def test_r1_decision_must_match_licence_row_requirements_and_spec(tmp_path):
    own_row = "| ezdxf | MIT | Not bundled (ADR-009: own DXF writer) |"
    assert v.adr_problems(_adr_tree(tmp_path / "a", "own writer", own_row)) == []
    assert v.adr_problems(_adr_tree(tmp_path / "b", "own writer", "| ezdxf | MIT | Bundled (T9) |"))
    assert v.adr_problems(_adr_tree(tmp_path / "c", "own writer", own_row, req="ezdxf==1.4.2\n"))
    assert v.adr_problems(_adr_tree(tmp_path / "d", "ezdxf", "| ezdxf | MIT | Bundled (T9) |"))                     # not pinned
    assert v.adr_problems(_adr_tree(tmp_path / "e", "ezdxf", "| ezdxf | MIT | Bundled (T9) |", req="ezdxf==1.4.2\n",
                                    spec="collect_submodules('ezdxf')\n")) == []
    assert v.adr_problems(_adr_tree(tmp_path / "f", "undecided", own_row))
    (tmp_path / "g").mkdir()
    assert v.adr_problems(tmp_path / "g") == ["docs/adr/ADR-009-*.md missing"]


def test_o1_fails_when_an_issue_is_dropped_or_data_is_marked_verified(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "data/propellants").mkdir(parents=True)
    (tmp_path / "docs/open_data_issues.md").write_text(" ".join(v.OPEN_ISSUES), encoding="utf-8")
    (tmp_path / "data/propellants/burn_rates.json").write_text('{"laws": [{"verified": false}]}', encoding="utf-8")
    (tmp_path / "data/propellants/loss_methods.json").write_text('{"methods": [{"verified": false}]}', encoding="utf-8")
    assert v.open_issue_problems(tmp_path) == []
    (tmp_path / "data/propellants/burn_rates.json").write_text('{"laws": [{"verified": true}]}', encoding="utf-8")
    assert v.open_issue_problems(tmp_path)
    rows = "\n| 1 | KNSB, **closed 2027-01-01 (T32a)** | x |\n| 2 | KNDX, **closed 2027-01-01 (T32a)** | x |\n"                  # T32a: with both rows closed, every range must say verified: true
    (tmp_path / "docs/open_data_issues.md").write_text(" ".join(v.OPEN_ISSUES) + rows, encoding="utf-8")
    assert v.open_issue_problems(tmp_path) == []
    (tmp_path / "data/propellants/burn_rates.json").write_text('{"laws": [{"verified": false}]}', encoding="utf-8")
    assert v.open_issue_problems(tmp_path)
    (tmp_path / "docs/open_data_issues.md").write_text(" ".join(w for w in v.OPEN_ISSUES if w != "Shigley"), encoding="utf-8")
    assert any("Shigley" in p for p in v.open_issue_problems(tmp_path))


def test_thresholds_are_the_plan_values():
    assert (v.RAO_TOL, v.DXF_TOL_M, v.FPS_MIN, v.CANCEL_MS, v.PAGE_SWITCH_MS, v.PREVIEW_MS) == (0.01, 1e-6, 30.0, 200.0, 150.0, 50.0)
    assert len(v.SHOTS) == 12 and len(v.UX_IDS) == 8
