"""T6 sidecar routes for the UI: units (UX-NF1 display and SH-13 input through the T5 functions),
UI preferences, credibility data, local crash log and diagnostic info (QA-03), export (RPT-04)."""

import json
from pathlib import Path

import pytest

from rocketstudio import units
from t6_helpers import req, start, stop


@pytest.fixture()
def srv(tmp_path):
    httpd, sc, eng = start(tmp_path)
    yield httpd.server_port, sc, tmp_path
    stop(httpd)


def test_format_uses_the_t5_functions(srv):
    port, _, _ = srv
    items = [
        {"value": 2068427.1864, "kind": "pressure"},
        {"value": 2068427.1864, "kind": "pressure", "system": "Imperial"},
        {"value": 0.1016, "kind": "length", "unit": "in"},
        {"value": 245.31, "kind": "isp"},
        {"value": 1.6234, "kind": "stability"},
        {"value": 3e-5, "kind": "length", "unit": "m"},
        {"value": 7.0e6, "kind": "pressure", "overrides": {"pressure": "bar"}},
        {"format": "duration", "value": 95.4, "style": "flight"},
        {"format": "motor", "impulse": 1032.0, "thrust": 412.4},
        {"format": "number", "value": 1234567.0, "sig": 3},
    ]
    st, body = req(port, "POST", "/v1/units/format", {"items": items})
    assert st == 200
    got = [i.get("text") for i in body["items"]]
    want = [
        units.format_quantity(2068427.1864, "pressure"),
        units.format_quantity(2068427.1864, "pressure", "Imperial"),
        units.format_quantity(0.1016, "length", unit="in"),
        units.format_quantity(245.31, "isp"),
        units.format_quantity(1.6234, "stability"),
        units.format_quantity(3e-5, "length", unit="m"),
        units.format_quantity(7.0e6, "pressure", overrides={"pressure": "bar"}),
        units.format_duration(95.4, "flight"),
        units.motor_label(1032.0, 412.4),
        units.format_number(1234567.0, 3),
    ]
    assert got == want
    first = body["items"][0]
    assert first["unit"] == "MPa" and first["value_in_unit"] == units.from_si(2068427.1864, "MPa", "pressure")


def test_format_errors_are_per_item(srv):
    port, _, _ = srv
    st, body = req(port, "POST", "/v1/units/format", {"items": [{"value": 1.0, "kind": "nope"},
                                                                {"value": 1.0, "kind": "mass"}]})
    assert st == 200
    assert body["items"][0]["error"]["code"] == "UNKNOWN_KIND"
    assert body["items"][1]["text"] == units.format_quantity(1.0, "mass")


@pytest.mark.parametrize("text,quantity,unit", [
    ("4 in", "length", None), ("300 psi", "pressure", None), ("2 in + 5 mm", "length", None),
    ("1.2 kg - 85 g", "mass", None), ("101.6", "length", "mm"), ("1e5 Pa", "pressure", None),
])
def test_parse_equals_the_t5_parser(srv, text, quantity, unit):
    port, _, _ = srv
    st, body = req(port, "POST", "/v1/units/parse", {"text": text, "quantity": quantity, "unit": unit})
    assert st == 200, body
    assert body["value_si"] == units.parse(text, quantity, unit)


def test_parse_errors_have_the_error_shape(srv):
    port, _, _ = srv
    st, body = req(port, "POST", "/v1/units/parse", {"text": "5 kg", "quantity": "length", "field": "throat"})
    assert st == 422 and body["code"] == "DIMENSION" and body["field"] == "throat" and body["fix"]
    st, body = req(port, "POST", "/v1/units/parse", {"text": "", "quantity": "length"})
    assert st == 422 and body["code"] == "EMPTY"


def test_units_table(srv):
    port, _, _ = srv
    st, body = req(port, "GET", "/v1/units/table")
    assert st == 200 and body["systems"] == ["SI", "Imperial"]
    q = body["quantities"]["pressure"]
    assert q["si_unit"] == "MPa" and q["imperial_unit"] == "psi"
    assert {"symbol": "psi", "display": units.display_text("psi")} in q["units"]
    assert body["kinds"]["isp"] == {"quantity": "specific_impulse", "sig": 4}


def test_prefs_round_trip_and_persist(srv):
    port, sc, tmp = srv
    st, body = req(port, "GET", "/v1/prefs")
    assert st == 200 and body["theme"] == "dark" and body["zoom"] == 1.0 and body["density"] == "comfortable"
    st, body = req(port, "PUT", "/v1/prefs", {"theme": "light", "accent": "teal", "zoom": 1.2,
                                               "layout": {"thermo": {"input_px": 400}}})
    assert st == 200 and body["theme"] == "light" and body["layout"]["thermo"]["input_px"] == 400
    saved = json.loads((tmp / "user" / "ui_prefs.json").read_text(encoding="utf-8"))
    assert saved["accent"] == "teal"
    st, body = req(port, "PUT", "/v1/prefs", {"zoom": 3.0})
    assert st == 400 and body["field"] == "zoom"
    st, body = req(port, "PUT", "/v1/prefs", {"theme": "pink"})
    assert st == 400 and body["field"] == "theme"


def test_crash_log_and_diagnostics(srv):
    port, sc, tmp = srv
    st, body = req(port, "POST", "/v1/diagnostics/crash", {"source": "ui", "message": "TypeError: x is undefined",
                                                           "stack": "at f (app.js:1)", "url": "/#/gallery"})
    assert st == 200 and body["ok"]
    lines = (tmp / "logs" / "crash.log").read_text(encoding="utf-8").strip().splitlines()
    assert json.loads(lines[-1])["message"].startswith("TypeError")
    st, body = req(port, "GET", "/v1/diagnostics/crashes")
    assert body["crashes"][-1]["source"] == "ui"
    st, d = req(port, "GET", "/v1/diagnostics")
    assert st == 200
    for k in ("app", "sidecar", "engines", "platform", "paths", "crashes_recent", "generated_utc"):
        assert k in d
    assert d["crashes_recent"] >= 1 and "token" not in json.dumps(d).lower()


def test_credibility_methods(srv):
    port, _, _ = srv
    st, body = req(port, "GET", "/v1/credibility/methods")
    assert st == 200 and any(m["method_id"].startswith("thermo.") for m in body["methods"])


def test_export_save(srv):
    port, _, tmp = srv
    st, body = req(port, "POST", "/v1/export/save", {"filename": "../plot.csv", "text": "t_s,F_N\n0,1\n"})
    assert st == 200
    p = Path(body["path"])
    assert p.parent == tmp / "exports" and p.name == "plot.csv" and p.read_text() == "t_s,F_N\n0,1\n"
    st, body = req(port, "POST", "/v1/export/save", {"filename": "plot.csv", "base64": "iVBORw0KGgo="})
    assert st == 200 and Path(body["path"]).name == "plot (1).csv"
    st, body = req(port, "POST", "/v1/export/save", {"filename": "x.exe", "text": "MZ"})
    assert st == 400 and body["code"] == "BAD_EXTENSION"
