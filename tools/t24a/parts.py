"""parts: what run_T24a.py engine measures, one function per part of results/T24a/engine.json (tools/verify_T24a.py reads them; ADR-028).

The score, the charge and the holes are compared with what others published or with code of their own written here; the rest drives the app over
HTTP as the pages do. What is compared with what is said in each function. A part that cannot run raises, and its error is what engine.json holds.
"""

from __future__ import annotations

import contextlib
import copy
import html as _html
import itertools
import json
import math
import os
import random
import re
import statistics
import tempfile
import time
from pathlib import Path

import t24a_helpers as H

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
INCH, LBF, PSI, FT = 0.0254, 4.4482216152605, 6894.757293168361, 0.3048
SEED = 11


@contextlib.contextmanager
def app(project=None):
    """A sidecar of its own with an empty data folder. .req, .job, .sc, .tmp; .call gives the answer or raises."""
    was = os.environ.get("ROCKETSTUDIO_USER_DATA")
    with tempfile.TemporaryDirectory(prefix="t24a_", ignore_cleanup_errors=True) as tmp:
        box = H.box_with(Path(tmp), project)

        def call(method, path, body=None):
            st, b = box.req(method, path, body)
            if st not in (200, 202):
                raise RuntimeError(f"{method} {path}: {st} {b}")
            return b
        box.call = call
        try:
            yield box
        finally:
            box.stop()
            if was is None:
                os.environ.pop("ROCKETSTUDIO_USER_DATA", None)
            else:
                os.environ["ROCKETSTUDIO_USER_DATA"] = was


PARTS: list = []
ALONE: tuple[str, ...] = ("api",)             # it measures time: nothing else runs beside it


def part(fn):
    PARTS.append((fn.__name__[2:], fn))
    return fn


def rel(a, b) -> float:
    a, b = float(a), float(b)
    return 0.0 if a == b else abs(a - b) / max(abs(a), abs(b), 1e-300)


def words(page: str) -> str:
    """What a reader of an HTML report sees."""
    page = re.sub(r"<style>.*?</style>", " ", page, flags=re.S)
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", page)).replace("\u202f", " ").replace("\xa0", " ").split())


def undo_depth(box) -> int:
    return box.call("GET", "/v1/project/status")["undo"]


def one_step(box, act) -> bool:
    """act() is one undo step, and undo gives the project's file back as it was."""
    n, text = undo_depth(box), box.sc.session.document()
    act()
    one = undo_depth(box) == n + 1 and box.sc.session.document() != text
    box.call("POST", "/v1/project/undo", {})
    return one and box.sc.session.document() == text


def solved(box) -> dict:
    return {m: x["status"] for m, x in box.call("GET", "/v1/project/status")["modules"].items()}


def refused(box, path: str, body: dict) -> bool:
    """The change is refused with an error, and the project's file stays as it was."""
    text = box.sc.session.document()
    st, b = box.req("POST", path, body)
    return 400 <= st < 500 and bool(((b or {}).get("error") or b or {}).get("message") or (b or {}).get("code")) and box.sc.session.document() == text


# ================================================================================ the score (S1 to S3)

# flights others worked out: (where, altimeter in ft, time in s, points)
PUBLISHED = (("sealsacademy.com, guide to the 2027 scoring", 812, 36.50, 14.0), ("blog.chitti.app, guide to the 2027 scoring", 812, 41.5, 18.0),
             ("blog.chitti.app, guide to the 2027 scoring", 795, 38.6, 5.0), ("blog.chitti.app, guide to the 2027 scoring", 842, 36.0, 46.0))
# the official table of the 2026 finals (rocketrychallenge.org/result/2026): first flight, second flight, total
FINALS = ((8, 3, 11), (1, 11, 12), (9.2, 6, 15.2), (11.72, 8, 19.72), (21, 0, 21), (16, 6, 22), (1, 23, 24), (21.68, 4, 25.68), (21.56, 6, 27.56), (16, 15, 31), (10.56, 20.92, 31.48), (16.2, 16, 32.2),
          (22, 12, 34), (15.52, 19.96, 35.48), (19, 19.88, 38.88))


@part
def p_score() -> dict:
    """Every clause of the 2027 rules' sections 4.5 to 4.12 at its edge, worked out by hand; four flights scored by two other authors; the 2026
    finals. The rules hold no worked example of their own (FR-T24a-01)."""
    from rocketstudio.cert import arc
    L = H.limits()
    one = lambda r, t, goal=800.0, eggs=True: arc.score(r, list(t), goal, L, eggs)  # noqa: E731
    rows = []

    def clause(cid: str, section: str, want, got: dict | float | None, why: str = "") -> None:
        s = got if isinstance(got, dict) else {"points": got, "why": why}
        rows.append({"id": cid, "section": section, "want": want, "got": s["points"], "why": s["why"]})
    clause("on_goal", "4.6", 0.0, one(800, [38.5, 38.5]))
    clause("one_foot_high", "4.6", 1.0, one(801, [38.5, 38.5]))
    clause("one_foot_low", "4.6", 1.0, one(799, [38.5, 38.5]))
    clause("window_low_edge", "4.5", 0.0, one(800, [37.0, 37.0]))
    clause("window_high_edge", "4.5", 0.0, one(800, [40.0, 40.0]))
    clause("just_short", "4.5", 0.04, one(800, [36.99, 36.99]))
    clause("just_long", "4.5", 0.04, one(800, [40.01, 40.01]))
    clause("both_parts_add", "4.5, 4.6", 12.0 + 2.0, one(812, [36.5, 36.5]))
    clause("two_watches_mean", "4.5", 4.0 * 0.5, one(800, [36.0, 37.0]))
    clause("half_a_hundredth_up", "4.5", 4.0 * (40.02 - 40.0), one(800, [40.01, 40.02]))             # mean 40.015: 40.02
    clause("one_watch_failed", "4.5", 4.0, one(800, [None, 36.0]))
    clause("no_reading", "4.6", None, one(None, [38.5, 38.5]))
    clause("broken_egg", "4.4", None, one(800, [38.5, 38.5], eggs=False))
    clause("best_two_of_three", "4.7", 14.0 + 5.0, arc.best([14.0, 46.0, 5.0], int(L["flights"]["counted"])))
    clause("two_flights_only", "4.7", 14.0 + 46.0, arc.best([14.0, None, 46.0], int(L["flights"]["counted"])))
    st = lambda **k: arc.goal_of({"event": "finals", **k}, L)[1]  # noqa: E731
    first, second = one(778, [38.0, 38.0], st(finals_goal_ft=775)), one(820, [40.5, 40.5], st(finals_goal_ft=825))
    clause("finals_sum", "4.12", 3.0 + (5.0 + 2.0), arc.best([first["points"], second["points"]], 2))
    clause("finals_goal", "4.12", 25.0, one(800, [38.5, 38.5], st(finals_goal_ft=825)))
    pub = [{"source": s, "reading_ft": r, "time_s": t, "want": w, "got": one(r, [t])["points"]} for s, r, t, w in PUBLISHED]
    # a finals score is whole feet plus four times hundredths of a second: the table's values must be ones the function gives
    def possible(points: float) -> bool:
        feet = [f for f in range(int(points) + 1) if abs(round((points - f) / 0.04) * 0.04 - (points - f)) < 1e-9]
        return any(abs(one(800 + f, [40.0 + (points - f) / 4.0] * 2)["points"] - points) < 1e-9 for f in feet)
    fin = [{"want": float(total), "got": arc.best([float(a), float(b)], 2), "scores_possible": possible(a) and possible(b)} for a, b, total in FINALS]
    return {"clauses": rows, "published": pub, "finals": fin, "rules_hold_an_example": False}


def _own_score(reading: int, seconds: float) -> float:
    """The points in whole hundredths of a point, without the engine's code: a second way to the same number."""
    h = math.floor(seconds * 100.0 + 0.5)
    return (100 * abs(reading - 800) + 4 * max(3700 - h, h - 4000, 0)) / 100.0


@part
def p_distribution() -> dict:
    """The project's own Monte Carlo of a Challenge rocket: the same bits with one and with three workers and in the project opened again, others
    with another seed; the distribution's numbers recomputed here; "best two of three" against every one of the triples."""
    from rocketstudio.cert import arc
    from rocketstudio.mc import runner
    import t16_helpers as M
    p = H.project(runs=60, seed=SEED)
    case = M.case_of(p)
    runs, scores = {}, {}
    read = arc.reader(case["env"])
    for n in (1, 3):
        got = M.Collect()
        if n == 1:
            runner.run_serial(case, list(range(60)), got)
        else:
            with tempfile.TemporaryDirectory(prefix="t24a_pool_", ignore_cleanup_errors=True) as tmp:
                pool = runner.WorkerPool.dev(n, Path(tmp) / "pool")
                try:
                    pool.warm()
                    pool.run(case, Path(tmp) / "runs", list(range(60)), got)
                finally:
                    pool.stop()
        out = [got.runs[i]["out"] for i in range(60)]
        runs[n] = [(o["apogee_agl_m"].hex(), o["flight_time_s"].hex()) for o in out]
        scores[n] = json.dumps(arc.distribution([(read(o["apogee_agl_m"]), o["flight_time_s"]) for o in out], 800.0, H.limits()), sort_keys=True)
    with app(p) as box:
        if H.solve(box, "mc") != "done":
            raise RuntimeError("the Monte Carlo did not finish")
        a = box.call("GET", "/v1/arc")["spread"]
        text = box.sc.session.document()
        box.sc.session.open_text(text, "again.rocketstudio")
        b = box.call("GET", "/v1/arc")["spread"]
        if not b.get("n"):                                                      # the file keeps no results: solved again from its inputs
            H.solve(box, "mc")
            b = box.call("GET", "/v1/arc")["spread"]
        values = box.sc.session.result_values("mc")
        cfg = box.sc.session.inputs_of("mc")
        box.sc.session.set_inputs("mc", inputs={**cfg, "seed": SEED + 1})
        H.solve(box, "mc")
        c = box.call("GET", "/v1/arc")["spread"]
    ok = [i for i, y in enumerate(values["runs"]["ok"]) if y]
    app_runs = [(float(values["runs"]["out"]["apogee_agl_m"][i]).hex(), float(values["runs"]["out"]["flight_time_s"][i]).hex()) for i in ok]
    # recomputed: readings by the altimeter program's formula would differ in the last bits, so the engine's whole feet are taken and all else is own code
    r = [x[0] for x in a["runs"]]
    t = [math.floor(float(values["runs"]["out"]["flight_time_s"][i]) * 100.0 + 0.5) / 100.0 for i in ok]
    pts = [_own_score(int(x), y) for x, y in zip(r, t)]

    def quantile(v: list[float], q: float) -> float:
        s, k = sorted(v), q * (len(v) - 1)
        lo = math.floor(k)
        return s[lo] + (k - lo) * (s[min(lo + 1, len(s) - 1)] - s[lo])
    alt, tim = [float(abs(int(x) - 800)) for x in r], [_own_score(800, y) for y in t]
    want = {"points.mean": math.fsum(pts) / len(pts), "points.sd": statistics.stdev(pts), "points.min": min(pts), "points.max": max(pts), "points.p5": quantile(pts, 0.05), "points.p50": quantile(pts, 0.5),
            "points.p95": quantile(pts, 0.95), "altitude_points.mean": math.fsum(alt) / len(alt), "time_points.mean": math.fsum(tim) / len(tim), "reading.mean": math.fsum(r) / len(r), "time.mean": math.fsum(t) / len(t),
            "in_time": sum(37.0 <= y <= 40.0 for y in t) / len(t), "too_short": sum(y < 37.0 for y in t) / len(t), "too_low": sum(x < 800 for x in r) / len(r)}
    get = lambda k: a[k] if "." not in k else a[k.split(".")[0]][k.split(".")[1]]  # noqa: E731
    few = pts[:14]                                                            # every ordered triple of fourteen runs: 2744
    triples = [sum(sorted(x)[:2]) for x in itertools.product(few, repeat=3)]
    return {"runs": len(ok), "workers": [1, 3], "runs_same_bits": runs[1] == runs[3] == app_runs, "scores_same_bits": scores[1] == scores[3], "reopened_same_bits": json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True),
            "other_seed_differs": a["runs"] != c["runs"] and c["n"] > 0, "numbers": [{"id": k, "rel": rel(v, get(k))} for k, v in want.items()],
            "best_two_rel": rel(math.fsum(triples) / len(triples), arc.expected_best(few, 3, 2)), "best_two_triples": len(triples), "median": a["points"]["p50"], "seed": SEED}


@part
def p_reading() -> dict:
    """What the altimeter shows for 800 ft: near sea level against the handbook's formula for warm and cold days (appendix 9), on other fields against
    an altimeter program's own conversion of the same pressures (flight.logs, the Eggtimer files' formula)."""
    from rocketstudio.cert import arc
    from rocketstudio.flight import environment

    def day(ground_c: float, elevation: float = 0.0) -> dict:
        """Air of that temperature on the ground, 6.5 K cooler per km, its pressure from the balance of its own weight."""
        t0, rows = 273.15 + ground_c + 0.0065 * elevation, []
        for z in range(0, 6001, 50):
            T = t0 - 0.0065 * z
            rows.append({"altitude_asl_m": float(z), "pressure_Pa": 101325.0 * (T / t0) ** (0.034163195 / 0.0065), "temperature_K": T})
        return environment.resolve({"site": {"elevation_m": elevation}, "atmosphere": {"model": "custom", "rows": rows}})
    agl = 800.0 * FT
    sea = [{"temperature_c": c, "reading_ft": arc.reading_ft(day(c), agl), "handbook_ft": 800.0 * 288.15 / (273.15 + c), "rel": rel(arc.reading_ft(day(c), agl), 800.0 * 288.15 / (273.15 + c))} for c in (0, 5, 10, 15, 25, 35)]
    program = lambda p: 44330.77 * (1.0 - (p / 101325.0) ** 0.190263)  # noqa: E731
    other = []
    for elevation, c in ((0.0, 15.0), (300.0, 28.0), (700.0, 10.0), (1500.0, 30.0), (1500.0, -5.0), (2200.0, 22.0)):
        env = day(c, elevation)
        prof = environment.profile_of(env)
        want = (program(prof.at(elevation + agl)[1]) - program(prof.at(elevation)[1])) / FT
        other.append({"elevation_m": elevation, "temperature_c": c, "reading_ft": arc.reading_ft(env, agl), "program_ft": want, "off_ft": abs(arc.reading_ft(env, agl) - want)})
    return {"sea_level": sea, "other_fields": other, "whole_feet": all(float(r["reading_ft"]).is_integer() for r in sea + other)}


# ================================================================================ the rules (R1 to R3), the eggs (G1)

@part
def p_rules() -> dict:
    """For every rule a rocket that breaks it, one that keeps it and one that is exactly at the limit; whole designs through the app."""
    from rocketstudio.cert import arc
    from rocketstudio.io import project_file
    rules, L = arc.load(), H.limits()
    good = {"design": True, "quick": False, "tubes": [(0.067, 0.32), (0.0416, 0.42)], "stages": 1, "parachutes": 1, "payload_kg": [0.059, 0.059], "length_m": 0.94, "mass_kg": 0.6, "motors_Ns": [55.0], "impulse_Ns": 55.0, "guidance_m": 2.0}
    cases = {"liftoff_mass": ({"mass_kg": 0.651}, {"mass_kg": 0.6}, {"mass_kg": 0.65}), "overall_length": ({"length_m": 0.649}, {"length_m": 0.94}, {"length_m": 0.65}),
             "large_tube": ({"tubes": [(0.0655, 0.32), (0.0416, 0.42)]}, {}, {"tubes": [(0.066, 0.3), (0.0416, 0.42)]}), "second_tube": ({"tubes": [(0.067, 0.32), (0.0585, 0.42)]}, {}, {"tubes": [(0.067, 0.32), (0.058, 0.42)]}),
             "one_stage": ({"stages": 2}, {}, {"stages": 1}), "motor_class": ({"motors_Ns": [80.5], "impulse_Ns": 80.5}, {}, {"motors_Ns": [80.0], "impulse_Ns": 80.0}),
             "total_impulse": ({"motors_Ns": [45.0, 45.0], "impulse_Ns": 90.0}, {}, {"motors_Ns": [40.0, 40.0], "impulse_Ns": 80.0}), "parachute": ({"parachutes": 0}, {}, {"parachutes": 1}),
             "eggs": ({"payload_kg": [0.059, 0.054]}, {}, {"payload_kg": [0.055, 0.063]}), "guidance": ({"guidance_m": 1.8}, {}, {"guidance_m": 6 * FT})}
    of = lambda m: {r["id"]: r for r in arc.evaluate({**good, **m}, L, rules)}  # noqa: E731
    rows = []
    for rid, (bad, fine, edge) in cases.items():
        b = of(bad)
        others = [k for k, r in b.items() if r["verdict"] == "fail" and k != rid and (rid, k) != ("motor_class", "total_impulse")]      # one motor above 80 N·s breaks both
        rows.append({"rule": rid, "failing_flagged": b[rid]["verdict"] == "fail" and not others, "passing_passes": of(fine)[rid]["verdict"] == "pass", "at_the_limit_passes": of(edge)[rid]["verdict"] == "pass", "why_said": bool(b[rid]["why"])})
    with app(H.project()) as box:
        count = box.call("GET", "/v1/arc")["count"]
        whole = count["pass"] == len(cases) and count["fail"] == count["na"] == 0
        bad = {}
        for rid, d in {"liftoff_mass": H.rocket(ballast_kg=0.31), "overall_length": H.rocket(large_length_m=0.3, small_length_m=0.14), "large_tube": H.rocket(large_radius_m=0.0325), "eggs": H.rocket(eggs=False)}.items():
            box.sc.session.open_text(project_file.dumps(H.project(d)), f"{rid}.rocketstudio")
            bad[rid] = next(r["verdict"] for r in box.call("GET", "/v1/arc")["rows"] if r["id"] == rid)
        box.call("POST", "/v1/project/new", {"name": "Empty"})
        empty = {r["verdict"] for r in box.call("GET", "/v1/arc")["rows"] if r["group"] == "design"}
    with app(H.project(motor=False)) as box:
        v = {r["id"]: r["verdict"] for r in box.call("GET", "/v1/arc")["rows"]}
    return {"rows": rows, "designs_through_the_app": bad, "by_hand": [r["id"] for r in rules["rules"] if r["group"] == "hand"], "whole_design_passes": whole and set(bad.values()) == {"fail"},
            "without_a_motor_not_a_pass": all(v[k] == "na" for k in ("liftoff_mass", "motor_class", "total_impulse")), "without_a_design_not_a_pass": empty == {"na"}, "in_the_file": [r["id"] for r in rules["rules"]]}


@part
def p_year() -> dict:
    """Every threshold with its section and the rules' year, in what the page is given and in the report's text; the user's own year and limits marked."""
    from rocketstudio.cert import arc
    rules = arc.load()
    with app(H.project()) as box:
        box.call("POST", "/v1/arc/set", {"event": "qualification"})
        s = box.call("GET", "/v1/arc")
        page = words(box.sc and _html_of(box, "competition_pack"))
        box.call("POST", "/v1/arc/set", {"limit": {"rule": "liftoff_mass", "field": "max_kg", "value": 0.7}, "year": 2028})
        own, own_page = box.call("GET", "/v1/arc"), words(_html_of(box, "competition_pack"))
    lims = [(r, x) for r in s["rows"] + s["scoring"] for x in r["limits"]]
    src = s["source"]
    mass = next(r for r in own["rows"] if r["id"] == "liftoff_mass")["limits"][0]
    return {"source": {k: src[k] for k in ("title", "year", "edition", "date", "url")}, "read": s["read"], "thresholds": len(lims), "without_section": [f"{r['id']}.{x['field']}" for r, x in lims if not re.match(r"\d", r["section"])],
            "without_year_api": [r["id"] for r in s["rows"] + s["scoring"] if src["year"] != 2027 or not r["section"]],
            "without_year_report": [r["id"] for r in rules["rules"] if f"{r['title']} ({r['section']}, 2027)" not in page], "check_current_rules_api": "check the current rules" in s["guidance"].lower(),
            "check_current_rules_report": "check the current rules" in page.lower(), "link_in_report": src["url"] in page, "own_limit_marked": mass["edited"] is True and own["source"]["changed"] == 1 and "(changed by you)" in own_page and "(changed by you)" not in page,
            "own_year_marked": own["source"]["own_year"] is True and own["source"]["year"] == 2028 and own["source"]["file_year"] == 2027 and "2028 (entered by you)" in own_page}


def _html_of(box, kind: str) -> str:
    r = box.call("POST", "/v1/reports/export", {"kind": kind, "format": "html"})
    return Path(r["path"]).read_text(encoding="utf-8")


@part
def p_limits() -> dict:
    """Every limit of the file changed and set back over HTTP; values that are none; what changes in the project and what does not."""
    from rocketstudio.cert import arc
    rules = arc.load()
    out: dict = {}
    with app(H.project()) as box:
        if H.solve(box, "flight") != "done":
            raise RuntimeError("the flight did not finish")
        base, before = box.sc.session.document(), solved(box)
        put = lambda rule, field, value: box.call("POST", "/v1/arc/set", {"limit": {"rule": rule, "field": field, "value": value}})  # noqa: E731
        find = lambda s, rule, field: next(x for r in s["rows"] + s["scoring"] if r["id"] == rule for x in r["limits"] if x["field"] == field)  # noqa: E731
        ok, taken_out = True, True
        for r in rules["rules"]:
            for x in r["limits"]:
                # a value on the side where the pair of limits stays in order
                new = x["value"] - 1 if x["kind"] == "count" and x["value"] > 1 else x["value"] + 1 if x["kind"] == "count" else x["value"] * (1.01 if x["field"].startswith("max") else 0.99)
                got = find(put(r["id"], x["field"], new), r["id"], x["field"])
                ok = ok and got["value"] == new and got["edited"] is True and got["file_value"] == x["value"]
                back = find(put(r["id"], x["field"], x["value"]), r["id"], x["field"])
                taken_out = taken_out and back["edited"] is False and box.sc.session.document() == base
        out["every_limit_editable"], out["file_value_takes_it_out"] = ok, taken_out
        verdict = lambda: next(r["verdict"] for r in box.call("GET", "/v1/arc")["rows"] if r["id"] == "liftoff_mass")  # noqa: E731
        was = verdict()
        put("liftoff_mass", "max_kg", 0.4)
        out["used_at_once"] = was == "pass" and verdict() == "fail"
        out["nothing_stale"] = solved(box) == before and before["flight"] == "solved"
        text = box.sc.session.document()
        box.sc.session.open_text(text, "again.rocketstudio")
        out["kept_in_the_project"] = verdict() == "fail" and box.sc.session.document() == text
        put("liftoff_mass", "max_kg", None)
        out["one_undo_step"] = one_step(box, lambda: put("liftoff_mass", "max_kg", 0.5))
        flight = {"reading_ft": 810, "times_s": [42.0, 42.0]}
        s0 = box.call("POST", "/v1/arc/score", flight)["points"]
        put("altitude_goal", "goal_ft", 850), put("points", "per_s", 2), put("duration", "max_s", 41)
        out["score_uses_own_limits"] = s0 == 18.0 and box.call("POST", "/v1/arc/score", flight)["points"] == 42.0
        bad = {"text": ("liftoff_mass", "max_kg", "0.5"), "negative": ("liftoff_mass", "max_kg", -1), "not_finite": ("points", "per_ft", 1e999), "too_large": ("overall_length", "min_m", 1e9), "unknown_rule": ("speed_limit", "max", 1),
               "unknown_field": ("liftoff_mass", "min_kg", 1), "min_above_max": ("duration", "min_s", 55)}
        out["refused"] = {}
        for k, (rule, field, value) in bad.items():
            text = box.sc.session.document()
            st, _ = box.req("POST", "/v1/arc/set", {"limit": {"rule": rule, "field": field, "value": value}})
            out["refused"][k] = {"refused": 400 <= st < 500, "changed": box.sc.session.document() != text}
    return out


@part
def p_eggs() -> dict:
    """The preset on a rocket without eggs: what is added, by how much the rocket gets heavier, and what undo leaves."""
    from rocketstudio.cert import arc
    from rocketstudio.design import model
    d = H.rocket(eggs=False)
    with app(H.project(d)) as box:
        live = lambda: box.call("POST", "/v1/design/live", {})["mass"]["launch_kg"]  # noqa: E731
        text, n, m0 = box.sc.session.document(), undo_depth(box), live()
        a = box.call("POST", "/v1/arc/eggs", {})
        steps, m1 = undo_depth(box) - n, live()
        eggs = [c for c, _ in model.walk(box.sc.session.inputs_of("design")["rocket"]) if c["type"] == "mass_component" and c.get("kind") == "payload"]
        again = refused(box, "/v1/arc/eggs", {})
        place = refused(box, "/v1/arc/eggs", {"place": "nowhere"})
        verdict = next(r["verdict"] for r in a["rows"] if r["id"] == "eggs")
        box.call("POST", "/v1/project/undo", {})
        back = box.sc.session.document() == text
        thin = H.rocket(eggs=False, large_radius_m=0.021)
        box.sc.session.set_inputs("design", inputs=thin)
        st, e = box.req("POST", "/v1/arc/eggs", {})
        nowhere = st == 422 and "NO_PLACE" in json.dumps(e) and bool(box.call("GET", "/v1/arc")["eggs"]["why"])
    L = H.limits()["eggs"]
    return {"count": len(eggs), "mass_rel": rel(m1 - m0, sum(e["mass_kg"] for e in eggs)) if abs((m1 - m0) - sum(e["mass_kg"] for e in eggs)) > 1e-15 else 0.0, "undo_steps": steps,
            "mass_in_the_rules_range": all(L["min_kg"] <= e["mass_kg"] <= L["max_kg"] for e in eggs), "size_in_the_rules": all(2 * e["packed_radius_m"] <= arc.load()["eggs"]["diameter_m"] for e in eggs), "undo_gives_the_file_back": back,
            "rule_passes_after": verdict == "pass", "added_once_only": again, "no_place_said": nowhere and place}


# ================================================================================ charges, pins, vents (E1 to E5)

@part
def p_charge() -> dict:
    """Published worked examples: with every digit where the source prints them or its own arithmetic gives them, else within its last digit."""
    from rocketstudio.recovery import ejection as X
    g = lambda d_in, l_in, psi: X.size_bay({"diameter_m": d_in * INCH, "length_m": l_in * INCH, "pressure_Pa": psi * PSI, "pin_id": "none"})["bp_g"]  # noqa: E731
    ex = json.loads((ROOT / "engine" / "tests" / "validation" / "V-REC-03.json").read_text(encoding="utf-8"))["examples"][0] if (ROOT / "engine" / "tests" / "validation" / "V-REC-03.json").is_file() else None
    if ex is None:
        from rocketstudio.recovery import cases
        ex = cases.load("V-REC-03")["examples"][0]
    i = ex["inputs"]
    from rocketstudio.recovery import charge as C
    own = X.size_bay({"diameter_m": i["diameter_m"], "length_m": i["length_m"], "pressure_Pa": C.pressure_for_force(i["force_N"], i["diameter_m"]), "pin_id": "none"})["bp_g"]
    by_force = lambda f_lbf, l_in: g(6.0, l_in, f_lbf / (math.pi / 4 * 36.0))  # noqa: E731
    rows = [{"id": "54 mm bore, 300 mm, 500 N", "source": "ao-ejection(1), section EXAMPLE (V-REC-03)", "got": own, "want": ex["printed"]["bp_mass_g"], "half_last_digit": 0.0005, "full_digits": True},
            {"id": "4 in bore, 18 in, 15 psi", "source": "Albuquerque Rocket Society, Ejection charges: 15 × 226 in³ × 454/(22.16 × 12 × 3307), worked out", "got": g(4, 18, 15), "want": 15 * 226 * 454 / (22.16 * 12 * 3307), "half_last_digit": 0.0005, "full_digits": True},
            {"id": "6 in bore, 22 in, 10 psi", "source": "Info Central, Black Powder Sizing", "got": g(6, 22, 10), "want": 3.2, "half_last_digit": 0.05, "full_digits": False},
            {"id": "350 lbf, 20 in: 0.00052 × F × L", "source": "V. Knowles, Ejection Charge Sizing", "got": by_force(350, 20), "want": 0.00052 * 350 * 20, "half_last_digit": 0.000005 * 350 * 20, "full_digits": False},
            {"id": "4 in bore, 18 in, 15 psi: 0.006 × D² × L", "source": "V. Knowles, Ejection Charge Sizing", "got": g(4, 18, 15), "want": 0.006 * 16 * 18, "half_last_digit": 0.0005 * 16 * 18, "full_digits": False}]
    # the Recovery tab's own numbers for the same bays
    import t25_helpers as T
    with app() as box:
        T.open_example(box, "knsb-dual-deploy")
        T.solve_every(box)
        same = [b["recovery"]["bp_g"] == b["bp_g"] and b["same_as_recovery"] is True for b in box.call("GET", "/v1/charges")["bays"]]
    return {"examples": rows, "same_as_recovery": len(same) == 2 and all(same)}


@part
def p_target() -> dict:
    """The cited rule worked out here: 15 psi, but no more than 350 lbf on the bulkhead; the user's own pressure wins."""
    from rocketstudio.recovery import ejection as X
    rows = []
    for d_in, own in ((1.6, None), (2.6, None), (4.0, None), (5.4, None), (5.5, None), (7.5, None), (11.5, None), (4.0, 8.0), (7.5, 20.0)):
        area = math.pi / 4.0 * d_in ** 2
        want = own if own else min(15.0, 350.0 / area)
        got = X.target(d_in * INCH, own * PSI if own else None)
        rows.append({"id": f"{d_in} in{f', own {own} psi' if own else ''}", "limited_by": got["limited_by"], "side_right": got["limited_by"] == ("own" if own else "pressure" if 15.0 * area <= 350.0 else "force"), "rel": rel(got["pressure_Pa"] / PSI, want)})
    with app(H.project()) as box:
        named = "vernk.com" in box.call("GET", "/v1/charges")["sources"]["charge"]["url"]
        key = box.call("GET", "/v1/charges")["bays"][0]["key"]
        bad = all(refused(box, "/v1/charges/set", {"bay": key, "values": v}) for v in ({"pressure_Pa": 0}, {"pressure_Pa": -5.0}, {"pressure_Pa": "15 psi"}, {"pressure_Pa": 1e9}, {"diameter_m": 0}, {"length_m": 1e999}, {"taken_m3": 5.0}))
    return {"rows": [r | {"rel": r["rel"] if r["side_right"] else 1.0} for r in rows], "source_named": named, "bad_values_refused": bad}


def _own_verdict(hold: float, force: float, pin: float, lo: float, hi: float, count: int | None) -> tuple[str, int | None]:
    """The pins' verdict by trying every count, without the engine's code: factors 2 on both sides, at least two pins."""
    holds = [n for n in range(2, 400) if n * lo * pin >= 2.0 * hold * (1 - 1e-12)]
    shears = [n for n in range(1, 400) if 2.0 * n * hi * pin <= force * (1 + 1e-12)]
    works = [n for n in holds if n in shears]
    if not [n for n in shears if n >= 2]:
        return "charge_too_small", count
    if not works:
        return "no_count_works", count
    if count is None:
        return "ok", works[0]
    if count < 2:
        return "two_pins_at_least", count
    return ("ok" if count in works else "too_few_pins" if count < works[0] else "too_many_pins"), count


@part
def p_pins() -> dict:
    """Six joints made for their verdict, and random ones against a count of every number of pins."""
    from rocketstudio.recovery import ejection as X
    from rocketstudio.recovery import shearpins as S
    lo, hi = S.env_factors()
    pin = 100.0
    say = lambda hold, force, count=None: X.pins(hold, force, pin, lo, hi, count)  # noqa: E731
    need = 2.0 * hi * pin                                                      # the force one strong pin takes with the factor
    cases = {"holds_and_separates": (say(50.0, 5 * need), "ok"), "too_few_pins": (say(3.2 * lo * pin / 2.0, 6 * need, 3), "too_few_pins"), "too_many_pins": (say(20.0, 4.5 * need, 5), "too_many_pins"),
             "no_count_works": (say(5.5 * lo * pin / 2.0, 3.5 * need), "no_count_works"), "charge_too_small": (say(10.0, 1.9 * need), "charge_too_small"), "two_pins_at_least": (say(1.0, 5 * need, 1), "two_pins_at_least")}
    rng, wrong, seen = random.Random(24), [], {}
    for k in range(600):
        hold, force, p, count = rng.uniform(0, 900), rng.uniform(50, 6000), rng.uniform(40, 400), rng.choice([None, None, 1, 2, 3, 4, 6, 9])
        a, want = X.pins(hold, force, p, lo, hi, count), _own_verdict(hold, force, p, lo, hi, count)
        seen[want[0]] = seen.get(want[0], 0) + 1
        if a["verdict"] != want[0] or (want[0] == "ok" and a["count"] != want[1]):
            wrong.append([hold, force, p, count, a["verdict"], want[0]])
    return {"rows": [{"id": k, "want": w, "got": a["verdict"], "why": a["why"]} for k, (a, w) in cases.items()], "random_joints": 600, "random_different": len(wrong), "first": wrong[:2], "random_verdicts": seen}


@part
def p_vents() -> dict:
    """The altimeter manual's rule and table (one hole / four holes, inches), the quarter-inch rule's worked example, and the drills."""
    from rocketstudio.recovery import ejection as X
    hole = lambda d, l, n, m: next(r for r in X.vents(d * INCH, l * INCH, n)["methods"] if r["id"] == m)  # noqa: E731
    rule = [{"id": f"{d} × {l} in, {n}", "rel": rel(hole(d, l, n, "manual")["hole_m"] / INCH, d * d * l * 0.0016 / math.sqrt(n))} for d, l, n in ((1.6, 6, 1), (2.1, 6, 4), (3.0, 8, 1), (3.0, 12, 4), (3.9, 8, 3), (5.5, 12, 4), (7.5, 12, 2))]
    printed = ((3.0, 8, 0.113, 0.057), (3.0, 12, 0.170, 0.085), (3.9, 8, 0.202, 0.101), (3.9, 12, 0.302, 0.151), (5.5, 12, None, 0.286), (7.5, 12, None, 0.5))
    table = [{"id": f"{d} × {l} in, {n}", "printed_in": w, "got_in": hole(d, l, n, "manual")["hole_m"] / INCH, "rel": abs(hole(d, l, n, "manual")["hole_m"] / INCH / w - 1.0)} for d, l, one, four in printed for n, w in ((1, one), (4, four)) if w]
    area = [{"id": "6 × 20 in, whole area 0.282 in²", "rel": rel(hole(6, 20, 3, "area")["total_area_m2"] / INCH ** 2, 0.282)}, {"id": "6 × 20 in, 3 holes 0.34 in", "rel": rel(hole(6, 20, 3, "area")["hole_m"] / INCH, 0.34)},
            {"id": "6 × 20 in, 4 holes 0.3 in", "rel": rel(hole(6, 20, 4, "area")["hole_m"] / INCH, 0.3)}, {"id": "98 × 200 mm, 3 holes: 0.004396 × D × √(L/N)", "rel": rel(hole(98 / 25.4, 200 / 25.4, 3, "area")["hole_m"] * 1000.0, 0.004396 * 98 * math.sqrt(200 / 3))}]
    share, drill = True, True
    for d, l, n in itertools.product((1.6, 3.0, 5.5, 7.5), (4, 9, 14), range(1, 9)):
        for m in ("manual", "area"):
            one, many = hole(d, l, 1, m), hole(d, l, n, m)
            share = share and rel(many["hole_m"] ** 2 * n, one["hole_m"] ** 2) < 1e-12
            a, b = [*map(float, many["drill"]["inch"].split()[-1].split("/")), 1.0][:2]
            inch = (float(many["drill"]["inch"].split()[0]) if " " in many["drill"]["inch"] else 0.0) + a / b
            drill = drill and many["drill"]["mm"] / 1000.0 >= many["hole_m"] - 1e-12 and inch * INCH >= many["hole_m"] - 1e-12 and inch - many["hole_m"] / INCH < 1 / 64 + 1e-9 + (1 / 32 if inch <= 1 / 32 else 0)
    return {"manual_rule": rule, "manual_table": table, "area_rule": area, "ports_share_the_area": share, "drill_not_smaller": drill}


@part
def p_label() -> dict:
    """The words on every answer of the calculator, and in every document that prints a charge."""
    import t25_helpers as T
    from test_t17_reports import _pages
    from rocketstudio import reports
    from rocketstudio.recovery import ejection as X
    text = X.data()["label"]
    norm = lambda x: " ".join(str(x).replace("\u202f", " ").replace("\xa0", " ").split()).lower()  # noqa: E731
    with app() as box:
        T.open_example(box, "knsb-dual-deploy")
        T.solve_every(box)
        s = box.call("GET", "/v1/charges")
        size = box.call("POST", "/v1/charges/size", {"bay": {"diameter_m": 0.1, "length_m": 0.4}})["bay"]
        vent = box.call("POST", "/v1/charges/size", {"vents": {"diameter_m": 0.1, "length_m": 0.2}})["vents"]
        key = s["bays"][0]["key"]
        box.call("POST", "/v1/charges/set", {"bay": key, "values": {"pressure_Pa": 90000.0, "count": 2}})
        kept = json.dumps(box.sc.session.fly_day()["charges"])
        used = box.call("POST", "/v1/charges/use", {"bay": key})
        T.solve_every(box)
        rec = box.sc.session.result_values("recovery")["joints"][0]["charge"]["label"]
        pdf = {k: norm(" ".join(_pages(reports.build(k, box.sc, {})["pdf"]))) for k in ("l3_package", "competition_pack")}
        page = words(_html_of(box, "l3_package")).lower()
    return {"text": text, "charge_answer": s["label"] == size["label"] == text and all(b["label"] == text for b in s["bays"]), "vent_answer": vent["label"] == text and s["vents"]["result"]["label"] == text,
            "stored_nothing_without": "bp_g" not in kept and "_g" not in kept.replace("pin_id", ""), "l3_package_pdf": text in pdf["l3_package"], "competition_pack_pdf": text in pdf["competition_pack"], "html_report": text in page,
            "use_in_recovery": used["label"] == text and "ground" in rec.lower() and "estimate" in rec.lower()}


# ================================================================================ the packs (L1)

@part
def p_packs() -> dict:
    """The charges in both packs, printed with the calculator's numbers; what is missing and where to make it; the Challenge's checks."""
    import t25_helpers as T
    from test_t17_reports import _pages
    from rocketstudio import reports
    from rocketstudio.reports.doc import Formatter
    norm = lambda x: " ".join(str(x).replace("\u202f", " ").replace("\xa0", " ").split())  # noqa: E731
    rows, out = [], {}
    docs = lambda box, pid: {d["id"]: d for d in box.call("GET", f"/v1/packs?pack={pid}")["documents"]}  # noqa: E731
    with app() as box:
        T.open_example(box, "knsb-dual-deploy")
        T.solve_every(box)
        s = box.call("GET", "/v1/charges")
        v = s["vents"]["result"]
        say = lambda x, kind, opts=None: Formatter({}).q(x, kind, "x", opts).text  # noqa: E731 - as the page shows it
        kpa, gram = {"overrides": {"pressure": "kPa"}}, {"unit": "g"}
        want = {f"ch.{i}.{k}": say(*a) for i, b in enumerate(s["bays"]) for k, a in (("bp", (b["bp_g"] / 1000.0, "mass", gram)), ("p", (b["pressure_Pa"], "pressure", kpa)), ("F", (b["force_N"], "thrust")), ("d", (b["diameter_m"], "length")), ("L", (b["length_m"], "length")))}
        want |= {f"ch.v.{m['id']}.d": say(m["hole_m"], "length") for m in v["methods"]} | {"ch.v.d": say(v["diameter_m"], "length"), "ch.v.L": say(v["length_m"], "length")}
        for pid, kind in (("l3", "l3_package"), ("competition", "competition_pack")):
            r = reports.build(kind, box.sc, {})
            doc, pages = r["doc"], [norm(p) for p in _pages(r["pdf"])]
            nums = {n["key"]: n for n in doc["numbers"]}
            diff = [k for k, x in want.items() if k not in nums or nums[k]["text"] != x or norm(x) not in " ".join(pages)]
            toc = [b for sec in doc["sections"] for b in sec["blocks"] if b["type"] == "contents"]
            title = "Ejection charges and vent holes"
            text = " ".join(pages)
            rows.append({"kind": kind, "in_the_pack": any(p["id"] == "charges" for p in doc["parts"]) and docs(box, pid)["charges"]["status"] in ("ready", "stale"), "in_the_contents": title in json.dumps(toc) or title in pages[1] or title in pages[2],
                         "source_named": "V. Knowles" in text and "vernk.com" in text and "StratoLogger" in text, "ground_test_lines": "one line per test" in text, "numbers": len(want), "numbers_different": len(diff), "first": diff[:3], "pages": len(pages)})
        d = docs(box, "l3")["charges"]
        out["link_leads_to_the_tab"] = d["page"] == "structures" and d["tab"] == "Charge & vents"
        out["arc_checks_not_asked_of_others"] = docs(box, "competition")["arc_checks"]["status"] == "not_needed" and "arc_checks" not in docs(box, "l3")
        box.call("POST", "/v1/project/new", {"name": "Empty"})
        gone = docs(box, "l3")["charges"]
        out["missing_named_with_link"] = gone["status"] == "missing" and bool(gone["why"] and gone["page"])
    with app(H.project()) as box:
        box.call("POST", "/v1/arc/set", {"add_flight": {"date": "2027-02-06", "kind": "qualification", "reading_ft": 812, "times_s": [36.5, 36.5]}})
        H.solve(box, "flight")
        r = reports.build("competition_pack", box.sc, {})
        text = " ".join(norm(p) for p in _pages(r["pdf"]))
        out["arc_checks_in_the_pack"] = docs(box, "competition")["arc_checks"]["status"] == "ready" and any(p["id"] == "arc_checks" for p in r["doc"]["parts"]) and "Checks against the American Rocketry Challenge rules" in text and "14 points" in text
    return {"rows": rows, **out}


# ================================================================================ everything else (Z1, A1)

@part
def p_unchanged() -> dict:
    """The six example projects by the code before T24a and by today's: the file, the inputs' hashes, the recovery and the flight."""
    import engine_before as B
    commit, before = B.of_commit()
    now = B.run(ROOT / "engine")
    return {"before_commit": commit, "rows": [{"case": c, "what": k, "before": before[c][k], "now": now[c][k]} for c in B.EXAMPLES for k in ("file", "input_hashes", "recovery", "flight")]}


@part
def p_api() -> dict:
    """Every route once, as the pages ask for it, each answer checked for what it is there for; and how long an answer takes while the user types."""
    import t25_helpers as T
    ok: dict = {}
    fly = {"date": "2027-02-06", "kind": "qualification", "reading_ft": 812, "times_s": [36.5, 36.5], "eggs_ok": True, "note": "calm"}
    with app(H.project(H.rocket(eggs=False), runs=60)) as box:
        call = box.call
        get, put = lambda: call("GET", "/v1/arc"), lambda b: call("POST", "/v1/arc/set", b)
        s = get()
        ok["arc_state"] = len(s["rows"]) == 15 and len(s["scoring"]) == 5 and s["goal_ft"] == 800.0 and s["flight"]["why"] and s["spread"]["why"] and s["source"]["year"] == 2027
        ok["arc_eggs_one_undo"] = one_step(box, lambda: call("POST", "/v1/arc/eggs", {}))
        ok["arc_eggs_refused"] = refused(box, "/v1/arc/eggs", {"mass_kg": 0.09}) and refused(box, "/v1/arc/eggs", {"place": "x"})
        call("POST", "/v1/arc/eggs", {"mass_kg": 0.06})
        for m in ("flight", "mc"):
            H.solve(box, m)
        before = solved(box)
        ok["arc_limit_one_undo"] = one_step(box, lambda: put({"limit": {"rule": "overall_length", "field": "min_m", "value": 0.7}}))
        ok["arc_flights_one_undo"] = one_step(box, lambda: put({"add_flight": fly}))
        s = put({"add_flight": fly})
        row = s["sheet"]["rows"][0]
        s = put({"flight": {"id": row["id"], "reading_ft": 805}})
        ok["arc_flights_one_undo"] = ok["arc_flights_one_undo"] and row["points"] == 14.0 and s["sheet"]["rows"][0]["points"] == 7.0 and one_step(box, lambda: put({"remove_flight": row["id"]}))
        ok["arc_flight_refused"] = all(refused(box, "/v1/arc/set", {"add_flight": {**fly, **x}}) for x in ({"reading_ft": -5}, {"times_s": [36.5]}, {"times_s": [0, 1]}, {"date": "6 Feb"}, {"kind": "test"}, {"speed": 3}, {"eggs_ok": "yes"}, {"note": "x" * 300}))
        put({"add_flight": fly}), put({"add_flight": fly})
        ok["arc_flight_refused"] = ok["arc_flight_refused"] and refused(box, "/v1/arc/set", {"add_flight": fly}) and refused(box, "/v1/arc/set", {"remove_flight": "none"})
        s = put({"event": "finals"})
        mid, s = s["goal_ft"], put({"finals_goal_ft": 815})
        ok["arc_event"] = mid == 800.0 and s["goal_ft"] == 815.0 and s["event"] == "finals" and s["goal_entered"] and refused(box, "/v1/arc/set", {"event": "practice"}) and put({"event": "qualification"})["goal_ft"] == 800.0
        ok["arc_finals_goal_refused"] = all(refused(box, "/v1/arc/set", {"finals_goal_ft": x}) for x in (774, 826, "800", True))
        a = call("POST", "/v1/arc/score", {"reading_ft": 812, "times_s": [36.5, None]})
        ok["arc_score"] = a["points"] == 14.0 and call("POST", "/v1/arc/score", {"reading_ft": None, "times_s": [36.5, None]})["points"] is None and refused(box, "/v1/arc/score", {"reading_ft": "high", "times_s": [1, 1]}) and s["flight"]["points"] is not None and s["spread"]["n"] == 60
        ok["arc_nothing_goes_stale"] = solved(box) == before and before["mc"] == "solved"
        text = box.sc.session.document()
        box.sc.session.open_text(text, "again.rocketstudio")
        ok["kept_after_reopen"] = len(get()["sheet"]["rows"]) == 3 and box.sc.session.document() == text
        for m in ("flight", "mc"):
            H.solve(box, m)
        env = box.sc.session.inputs_of("environment")
        box.sc.session.set_inputs("environment", inputs={**env, "rail": {**env["rail"], "length_m": 2.5}})
        s = get()
        ok["arc_score_stale"] = s["flight"]["status"] == "stale" and s["spread"]["status"] == "stale" and s["flight"]["points"] is not None
        call("POST", "/v1/project/new", {"name": "Empty"})
        ok["arc_without_a_design"] = {r["verdict"] for r in get()["rows"]} == {"na", "hand"} and get()["eggs"]["why"] != "" and refused(box, "/v1/arc/eggs", {})
        c = call("GET", "/v1/charges")
        ok["charges_without_a_design"] = c["bays"] == [] and c["has_design"] is False and call("POST", "/v1/charges/set", {"add": {"diameter_m": 0.1, "length_m": 0.4}})["bays"][0]["bp_g"] > 0
        T.open_example(box, "knsb-dual-deploy")
        T.solve_every(box)
        c = call("GET", "/v1/charges")
        key = c["bays"][0]["key"]
        ok["charges_state"] = len(c["bays"]) == 2 and all(b["bp_g"] > 0 and b["pins"]["verdict"] and b["design"] for b in c["bays"]) and len(c["vents"]["result"]["methods"]) == 2 and c["recovery_status"] == "solved"
        setc = lambda b: call("POST", "/v1/charges/set", b)  # noqa: E731
        ok["charges_set_one_undo"] = one_step(box, lambda: setc({"bay": key, "values": {"pressure_Pa": 80000.0}}))
        two = setc({"bay": key, "values": {"pressure_Pa": 80000.0, "taken_m3": 0.0005, "pin_id": "custom", "strength_N": 60.0, "count": 2}})["bays"][0]
        ok["charges_own_numbers"] = two["pressure_Pa"] == 80000.0 and two["bp_g"] < c["bays"][0]["bp_g"] and two["pins"]["verdict"] == "ok" and two["entered"]["count"] == 2 and setc({"bay": key, "values": None})["bays"][0]["bp_g"] == c["bays"][0]["bp_g"]
        ok["charges_set_refused"] = all(refused(box, "/v1/charges/set", b) for b in ({"bay": key, "values": {"count": 0}}, {"bay": key, "values": {"pin_id": "steel"}}, {"bay": "none", "values": {"count": 2}}, {"bay": key, "values": {"grams": 2}}, {"add": {"length_m": 1}}, {}, {"vents": {"ports": 0}}))
        setc({"bay": key, "values": {"pressure_Pa": 160000.0, "taken_m3": 0.0004}})
        ok["charges_use_one_undo"] = one_step(box, lambda: call("POST", "/v1/charges/use", {"bay": key}))
        call("POST", "/v1/charges/use", {"bay": key})
        stale = solved(box)["recovery"] == "stale"
        T.solve_every(box)
        b = call("GET", "/v1/charges")["bays"][0]
        ok["charges_used_same_grams"] = stale and b["same_as_recovery"] is True and rel(b["recovery"]["bp_g"], b["bp_g"]) < 1e-12 and b["pins"]["count"] == b["recovery"]["count"]
        r3, r4 = (setc({"vents": {"ports": n}})["vents"]["result"] for n in (3, 4))
        ok["vents_ports"] = r3["ports"] == 3 and all(x["hole_m"] > y["hole_m"] for x, y in zip(r3["methods"], r4["methods"]))
        hits = [(call("GET", f"/v1/search?q={q}&limit=12")["found"], tab) for q, tab in (("rocketry%20challenge", "Rocketry Challenge"), ("egg", "Rocketry Challenge"), ("ejection%20charge", "Charge & vents"), ("vent%20hole", "Charge & vents"))]
        ok["search_finds_both"] = all(any(tab in json.dumps(x) for x in found) for found, tab in hits)
        helped = json.dumps(call("GET", "/v1/help/docs"), ensure_ascii=False) if box.req("GET", "/v1/help/docs")[0] == 200 else (ROOT / "data" / "help" / "methods.json").read_text(encoding="utf-8")
        ok["help_names_sources"] = all(x in helped for x in ("American Rocketry Challenge", "Knowles", "StratoLogger"))
        ms = []
        for i in range(120):
            t = time.perf_counter()
            call("POST", "/v1/charges/size", {"bay": {"diameter_m": 0.05 + 0.001 * i, "length_m": 0.4}} if i % 2 else {"vents": {"diameter_m": 0.05 + 0.001 * i, "length_m": 0.2, "ports": 3}})
            ms.append(1000.0 * (time.perf_counter() - t))
        # a file from before these tabs opens, holds nothing new and is written again as it was
        old = (ROOT / "examples" / "l1-generic-h.rocketstudio").read_text(encoding="utf-8")
        box.sc.session.open_text(old, "old.rocketstudio")
        doc = box.sc.session.document()
        ok["older_app_file_opens"] = call("GET", "/v1/arc")["used"] is False and len(call("GET", "/v1/charges")["bays"]) >= 1 and box.sc.session.document() == doc and '"arc"' not in doc and '"charges"' not in doc
    ms.sort()
    return {**ok, "preview_ms": {"answers": len(ms), "median": ms[len(ms) // 2], "p95": ms[int(0.95 * len(ms))]}}
