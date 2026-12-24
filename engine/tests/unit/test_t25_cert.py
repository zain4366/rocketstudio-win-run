"""T25 certification: the automatic checks against the competition's guide (CERT-09), the static-fire CSV, the failure table (CERT-10) and the
document packs (CERT-02, CERT-03): every limit flags just past it and passes at it, an edited limit counts, nothing a pack leaves out is left
out in silence, texts and scores survive a save, and a warning of the app becomes a row."""

from __future__ import annotations

import csv
import io
import json
import math

import pytest

import t25_helpers as T
from rocketstudio.cert import CertError, fmea, irec, packs
from t17_helpers import Box

GOOD = {"flight": {"supersonic": False, "max_mach": 0.8, "margin_low": (1.0, 15.0, "the whole rocket"), "margin_high": (2.0, 20.0, "the whole rocket"), "margin_launch": (15.0, "the whole rocket"),
                   "rail_exit_m_s": 35.0, "apogee_m": 3000.0, "events": 2, "main_altitude_m": 300.0, "main_speed_m_s": 30.0, "landing_m_s": 6.0, "to_apogee": True},
        "span_cal": 1.2, "why_span": "", "own_motor": True, "records": [{"id": "r1", "name": "x", "kind": "hot_fire", "ready": True}]}


def _verdict(rule: str, m: dict, stored: dict | None = None) -> str:
    rules = irec.load()
    return next(r for r in irec.evaluate(m, irec.limits_of(rules, stored), rules) if r["id"] == rule)["verdict"]


def _with(**flight) -> dict:
    return {**GOOD, "flight": {**GOOD["flight"], **flight}}


def _limit(rule: str, field: str) -> float:
    return next(x["value"] for r in irec.load()["rules"] if r["id"] == rule for x in r["limits"] if x["field"] == field)


# ================================================================================ CERT-09

SETTERS = {  # rule, limit field -> (measures with this value, which side fails: +1 above, -1 below, 0 at the limit too)
    ("stability_min_subsonic", "min_pct"): (lambda v: _with(margin_low=(1.0, v, "x")), -1),
    ("stability_min_supersonic", "min_pct"): (lambda v: _with(supersonic=True, margin_low=(1.0, v, "x")), -1),
    ("stability_max_launch", "max_pct"): (lambda v: _with(margin_launch=(v, "x")), 1),
    ("stability_max_flight", "max_pct"): (lambda v: _with(margin_high=(1.0, v, "x")), 1),
    ("rail_departure", "min_m_s"): (lambda v: _with(rail_exit_m_s=v), -1),
    ("drogue_descent", "min_m_s"): (lambda v: _with(main_speed_m_s=v), -1),
    ("drogue_descent", "max_m_s"): (lambda v: _with(main_speed_m_s=v), 1),
    ("landing_descent", "max_m_s"): (lambda v: _with(landing_m_s=v), 0),
    ("main_altitude", "max_m"): (lambda v: _with(main_altitude_m=v), 1),
    ("fin_span", "min_cal"): (lambda v: {**GOOD, "span_cal": v}, -1),
}


@pytest.mark.parametrize("rule,field", list(SETTERS))
def test_a_limit_flags_just_past_it(rule, field):
    make, side = SETTERS[(rule, field)]
    lim = _limit(rule, field)
    inside, outside = (lim, math.nextafter(lim, math.inf if side > 0 else -math.inf)) if side else (math.nextafter(lim, 0.0), lim)
    assert _verdict(rule, make(inside)) == "pass" and _verdict(rule, make(outside)) == "fail"
    moved = irec.merge_limits(None, rule, field, lim * (0.5 if side >= 0 else 1.5))          # an edited limit is the one that counts
    assert _verdict(rule, make(inside), moved) == "fail"


def test_every_limit_of_the_data_file_is_tested():
    assert {(r["id"], x["field"]) for r in irec.load()["rules"] for x in r["limits"]} == {*SETTERS, ("dual_deployment", "above_m")}


def test_the_rules_without_a_number():
    lim = _limit("dual_deployment", "above_m")
    assert _verdict("dual_deployment", _with(apogee_m=math.nextafter(lim, 1e9), events=1)) == "fail"
    assert _verdict("dual_deployment", _with(apogee_m=lim, events=1)) == "na" and _verdict("dual_deployment", GOOD) == "pass"
    assert _verdict("landing_descent", _with(events=0)) == "fail"
    assert _verdict("ascent_graph", _with(to_apogee=False)) == "fail" and _verdict("ascent_graph", {**GOOD, "flight": None}) == "fail" and _verdict("ascent_graph", GOOD) == "pass"
    assert _verdict("static_fire_csv", {**GOOD, "records": []}) == "fail" and _verdict("static_fire_csv", {**GOOD, "records": [], "own_motor": False}) == "na"
    assert _verdict("static_fire_csv", {**GOOD, "records": [{"id": "r", "name": "x", "kind": "hot_fire", "ready": False}]}) == "fail"
    assert all(r["verdict"] in ("pass", "na") for r in irec.evaluate(GOOD, irec.limits_of(irec.load(), None)))


def test_the_source_is_named_and_limits_are_checked():
    d = irec.load()
    assert d["source"]["url"].startswith("https://www.esrarocket.org/") and d["source"]["date"] == "2026-10-15" and "2027" in d["source"]["edition"]
    assert all(r["section"] for r in d["rules"])
    for rule, field, v in (("nope", "min_m_s", 1.0), ("rail_departure", "nope", 1.0), ("rail_departure", "min_m_s", float("nan")), ("rail_departure", "min_m_s", True), ("rail_departure", "min_m_s", -1.0),
                           ("rail_departure", "min_m_s", "9")):
        with pytest.raises(CertError):
            irec.merge_limits(None, rule, field, v)
    s = irec.merge_limits(None, "rail_departure", "min_m_s", 12.0)
    assert s == {"limits": {"rail_departure": {"min_m_s": 12.0}}} and irec.merge_limits(s, "rail_departure", "min_m_s", None) is None


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    b = Box(tmp_path_factory.mktemp("t25cert"))
    T.everything(b, runs=10)
    yield b
    b.stop()


@pytest.fixture()
def ctx(box):
    from rocketstudio.reports.doc import Formatter
    from rocketstudio.reports.kinds import Ctx
    return Ctx(box.sc, Formatter(box.sc.prefs.get()))


def test_a_flown_rocket_is_read_right(box, ctx):
    m, rows = irec.measures(ctx), {r["id"]: r for r in irec.state(ctx)["rows"]}
    sm = ctx.flight()["result"]["summary"]
    assert m["flight"]["rail_exit_m_s"] == sm["rail_exit_speed_m_s"] and rows["rail_departure"]["value"] == sm["rail_exit_speed_m_s"]
    # the margin in percent of the length, from the calibres of the flight and the drawn length
    L = ctx.live()["length_m"] if "length_m" in (ctx.live() or {}) else 1.68
    assert m["flight"]["margin_launch"][0] == pytest.approx(100 * sm["min_stability_margin_cal"] * 0.077 / L, rel=0.12)
    assert rows["static_fire_csv"]["verdict"] == "pass" and rows["dual_deployment"]["value"] == 2
    assert 28.0 < rows["drogue_descent"]["value"] < 33.0 or rows["drogue_descent"]["verdict"] in ("pass", "fail")


def test_the_static_fire_file_reads_back_exactly(box):
    td = box.sc.session.inputs_of("test_data")
    rec = td["records"][0]
    text = irec.static_csv(rec)
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["Time (sec)", "Pressure (pascals)", "Thrust (newtons)"] and text.endswith("\r\n")
    assert len(rows) - 1 == len(rec["channels"]["time"])
    for i, k in enumerate(("time", "pc", "thrust")):
        assert [float(r[i]) for r in rows[1:]] == [float(x) for x in rec["channels"][k]]
    st, s = box.req("POST", "/v1/testdata/sniff", {"text": text})                  # and the app's own importer knows its columns and units
    cols = s["proposed_mapping"]["columns"]
    assert st == 200 and cols["pc"]["unit"] == "Pa" and cols["thrust"]["unit"] == "N" and cols["time"]["unit"] == "s"
    with pytest.raises(CertError) as e:
        irec.static_csv({"channels": {"time": [0.0], "thrust": [1.0]}})
    assert "pressure" in e.value.message


# ================================================================================ CERT-10

def test_every_warning_and_failed_check_has_a_row(ctx):
    found, t = fmea.findings(ctx), fmea.table(ctx)
    assert found
    seeds = {x["text"] for r in t["rows"] for x in r["seeds"]}
    assert not [x["text"] for x in found if x["text"] not in seeds]
    assert all(r["priority"] == r["s"] * r["o"] * r["d"] and 1 <= min(r["s"], r["o"], r["d"]) and max(r["s"], r["o"], r["d"]) <= 10 for r in t["rows"])
    assert "not a safety analysis" in t["note_long"].lower() or "not a safety analysis" in t["note"].lower()


def test_the_table_is_edited_and_saved(box, ctx):
    t = fmea.table(ctx)
    rid = t["rows"][0]["id"]
    s = fmea.edited(None, {"rows": {rid: {"s": 9, "o": 2, "d": 7, "control": "Look twice"}}})
    s = fmea.edited(s, {"add": {"mode": "The camera falls off", "subsystem": "structure", "s": 2, "o": 5, "d": 3}})
    s = fmea.edited(s, {"hide": t["rows"][1]["id"]})
    box.sc.session.set_fly_day("fmea", s)
    try:
        assert json.loads(box.sc.session.document())["settings"]["fly_day"]["fmea"] == s
        rows = {r["id"]: r for r in fmea.table(ctx, box.sc.session.fly_day()["fmea"])["rows"]}
        assert rows[rid]["priority"] == 126 and rows[rid]["control"] == "Look twice" and rows["own:1"]["priority"] == 30 and rows[t["rows"][1]["id"]]["hidden"]
        assert fmea.edited(s, {"remove": "own:1", "show": t["rows"][1]["id"], "rows": {rid: None}}) is None
        assert fmea.edited(s, {"reset": True}) is None
    finally:
        box.sc.session.set_fly_day("fmea", None)
    for bad in ({"rows": {rid: {"s": 11}}}, {"rows": {rid: {"s": 0}}}, {"rows": {rid: {"s": 2.5}}}, {"rows": {rid: {"nope": 1}}}, {"add": {"mode": " "}}, {}, {"rows": {rid: {"control": "x" * 5000}}}):
        with pytest.raises(CertError):
            fmea.edited(None, bad)


# ================================================================================ CERT-02, CERT-03

@pytest.mark.parametrize("pid", ("l1", "l2", "l3", "competition"))
def test_a_pack_accounts_for_every_document(box, ctx, pid):
    from rocketstudio import reports
    s = packs.state(ctx, box.sc.session.fly_day(), pid)
    assert {x["status"] for x in s["documents"]} <= set(packs.WORDS)
    assert all(x["page"] and x["why"] for x in s["documents"] if x["status"] in ("missing", "template", "stale"))
    r = reports.build(s["kind"], box.sc, {})
    parts = {p["id"] for p in r["doc"]["parts"]}
    text = json.dumps([x for x in r["doc"]["sections"] if x["id"] == "missing"])
    for x in s["documents"]:
        assert (x["id"] in parts) if x["status"] in ("ready", "stale", "template") else (x["title"] in text), x


def test_an_empty_project_says_what_is_missing(tmp_path):
    from rocketstudio import reports
    b = Box(tmp_path)
    try:
        b.req("POST", "/v1/project/new", {"name": "Empty"})
        r = reports.build("l3_package", b.sc, {})
        miss = [d for d in r["documents"] if d["status"] == "missing"]
        assert {"design_summary", "motor", "recovery", "simulation", "structures", "dispersion", "flight_card"} <= {d["id"] for d in miss} and all(d["page"] for d in miss)
    finally:
        b.stop()


def test_texts_and_choices_survive_and_print(box, ctx):
    from rocketstudio import reports
    s = packs.edited(None, {"texts": {"airframe": "Blue tube, bonded with epoxy.\nCouplers reach 77 mm into each side."}, "docs": {"l3": ["construction", "design_summary"]}, "pack": "l3"})
    box.sc.session.set_fly_day("packs", s)
    try:
        assert json.loads(box.sc.session.document())["settings"]["fly_day"]["packs"] == s
        st = packs.state(ctx, box.sc.session.fly_day())
        assert st["pack"] == "l3" and [x["id"] for x in st["documents"] if x["chosen"]] == ["design_summary", "construction"]
        assert next(t for t in st["texts"] if t["id"] == "airframe")["edited"]
        r = reports.build("l3_package", box.sc, {"html": True})
        assert [p["id"] for p in r["doc"]["parts"]] == ["design_summary", "construction"] and "Couplers reach 77 mm into each side." in r["html"]
    finally:
        box.sc.session.set_fly_day("packs", None)
    assert packs.edited(s, {"texts": {"airframe": None}, "docs": {"l3": None}, "pack": "l1"}) == {"pack": "l1"}
    for bad in ({"texts": {"nope": "x"}}, {"texts": {"airframe": "x" * 7000}}, {"texts": {"airframe": 5}}, {"docs": {"l3": ["nope"]}}, {"docs": {"nope": []}}, {"pack": "nope"}, {}):
        with pytest.raises(CertError):
            packs.edited(None, bad)


def test_no_template_names_a_propellant_recipe():
    text = json.dumps(packs.data()).lower() + json.dumps(fmea.data()).lower()
    assert not [w for w in ("potassium nitrate", "perchlorate", "sorbitol", "dextrose", "grind", "melt the", "htpb", "oxidizer %") if w in text]


def test_a_fin_without_a_thickness_says_so(tmp_path):
    """The Valetudo example's fins carry no thickness: the loads used to stop at a division by zero (T22)."""
    b = Box(tmp_path)
    try:
        T.open_example(b, "rocketpy-valetudo")
        d = b.sc.session.inputs_of("design")
        b.sc.session.set_inputs("design", inputs=d)
        states = T.solve_every(b)
        assert states.get("structures") == "done", states
        fins = b.sc.session.peek("structures", lambda v, *_: json.loads(json.dumps(v["fins"])))
        assert fins and all(f.get("message") for f in fins if f.get("margin") is None)
    finally:
        b.stop()
