"""T27: what the Liquid Engine page shows, from a solved engine (liquid/view.py; UX-L1 to UX-L7, LIQ-17)."""

from __future__ import annotations

import copy
import json
import math

import pytest
from rocketstudio.liquid import module, view
from rocketstudio.units.format import format_quantity

PRESETS = ("pressure_fed", "gas_generator", "expander", "storable")
SOLVED: dict = {}


def solved(name, **groups):
    key = json.dumps([name, groups], sort_keys=True)
    if key not in SOLVED:
        d = module.default_inputs(name)
        for g, v in groups.items():
            d[g] = {**(d.get(g) or {}), **v}
        r = module.solve(module.LiquidInputs.model_validate(d), {}, {}, None)
        SOLVED[key] = (r.values, d, view.results(copy.deepcopy(r.values), d, warnings=r.warnings))
    return SOLVED[key]


@pytest.mark.parametrize("name", PRESETS)
def test_headline_numbers_are_the_engines(name):
    v, _, r = solved(name)
    k = {x["id"]: x["value"] for x in r["kpis"]}
    assert k["thrust_vac"] == v["engine"]["thrust_vac_N"] and k["cstar"] == v["performance"]["cstar_m_s"] and k["mdot_ox"] + k["mdot_fuel"] == pytest.approx(k["mdot"], rel=1e-12)
    assert ("thrust" in k) == (v["operating"]["ambient_p_Pa"] > 0)                                       # no "at ambient" in a vacuum


def test_every_number_can_be_shown_in_both_unit_systems():
    for name in PRESETS:
        r, seen = solved(name)[2], []

        def walk(o):
            if isinstance(o, dict):
                if isinstance(o.get("kind"), str) and "title" in o and isinstance(o.get("value"), (int, float)) and o["kind"] != "text":
                    seen.append(o)
                for x in o.values():
                    walk(x)
            elif isinstance(o, list):
                for x in o:
                    walk(x)
        walk(r)
        assert len(seen) > 40
        for o in seen:
            for system in ("SI", "Imperial"):
                assert "nan" not in format_quantity(o["value"], o["kind"], system, o.get("unit") or (o.get("unit_si") if system == "SI" else None)), o


@pytest.mark.parametrize("name", PRESETS)
def test_the_pressure_budget_steps_down_to_the_chamber(name):
    v, _, r = solved(name)
    for s in r["feed"]["streams"]:
        steps = s["steps"]
        assert steps[0]["kind"] == steps[-1]["kind"] == "level" and steps[0]["to_Pa"] == s["supply_Pa"] and steps[-1]["to_Pa"] == pytest.approx(v["performance"]["pc_Pa"], rel=1e-9)
        for a, b in zip(steps, steps[1:-1]):
            assert b["from_Pa"] == a["to_Pa"] and b["from_Pa"] - b["to_Pa"] == pytest.approx(b["dp_Pa"], abs=1e-6)
        assert steps[-2]["to_Pa"] - s["left_over_Pa"] == pytest.approx(s["chamber_Pa"], abs=1.0)


def test_a_cooling_jacket_is_marked_not_validated_on_every_tab_that_shows_its_drop():
    for name, has in (("gas_generator", True), ("expander", True), ("pressure_fed", False), ("storable", False)):
        r = solved(name)[2]
        notes = [r["feed"].get("jacket_note"), r["thermal"].get("jacket_note"), r["cycle"].get("jacket_note")]
        assert all(n and "not validated" in n and "226 psi" in n for n in notes) if has else not any(notes)
        bars = [p for s in r["feed"]["streams"] for p in s["steps"] if p["id"] == "jacket"]
        assert [p["validated"] for p in bars] == ([False] if has else [])


@pytest.mark.parametrize("name", ["gas_generator", "expander"])
def test_power_balance_and_flow_diagram(name):
    v, _, r = solved(name)
    c, b = r["cycle"], r["cycle"]["balance"]
    parts = [x["value"] for x in b if x["role"] not in ("sum", "total", "left")]
    assert abs(math.fsum(parts)) < 1e-6 * max(map(abs, parts)) and max(parts) > 0 > min(parts) and "screening" in c["label"]
    d = c["diagram"]
    ids = {n["id"] for n in d["nodes"]}
    assert len(ids) == len(d["nodes"]) >= 6 and sum(n["shape"] == "pump" for n in d["nodes"]) == 2 and any(n["shape"] == "chamber" for n in d["nodes"])
    assert all(0 <= x <= d["w"] and 0 <= y <= d["h"] for p in d["pipes"] for x, y in p["points"]) and all(0 <= n["x"] and n["x"] + n["w"] <= d["w"] and n["y"] + n["h"] <= d["h"] for n in d["nodes"])
    boxes = [(n["x"], n["y"], n["x"] + n["w"], n["y"] + n["h"]) for n in d["nodes"]]
    assert not any(a[0] < q[2] and q[0] < a[2] and a[1] < q[3] and q[1] < a[3] for i, a in enumerate(boxes) for q in boxes[i + 1:])                      # no box over another


def test_an_engine_without_pumps_says_so():
    c = solved("pressure_fed")[2]["cycle"]
    assert c["kind"] is None and "pressure in its tanks" in c["text"] and len(c["kinds"]) == 5


def test_checks_and_warnings_agree():
    v, _, r = solved("pressure_fed")
    assert r["injector"]["warned"] == 0 and all(c["ok"] for c in r["injector"]["checks"])
    v, _, r = solved("pressure_fed", injector={"oxidizer": {"dp_over_pc": 0.05}})
    bad = {c["id"]: c for c in r["injector"]["checks"] if not c["ok"]}
    assert "dp_oxidizer" in bad and bad["dp_oxidizer"]["value"] == pytest.approx(0.05) and "chugging" in bad["dp_oxidizer"]["why"] and r["injector"]["warned"] == len(bad)
    assert r["stability"]["stiffness"][0]["ok"] is False


@pytest.mark.parametrize("element", ["doublet", "like_doublet", "triplet", "showerhead", "coaxial_swirl", "pintle"])
def test_the_face_carries_every_opening_inside_the_chamber(element):
    v, _, r = solved("pressure_fed", injector={"element": element})
    f = r["injector"]["face"]
    drawn = {s: sum(o["stream"] == s for o in [*f["holes"], *f.get("slots", []), *f["annuli"]]) for s in ("oxidizer", "fuel")}
    assert all(math.hypot(o["x_m"], o["y_m"]) + o["radius_m"] <= f["radius_m"] for o in f["holes"])
    if element not in ("coaxial_swirl", "pintle"):
        assert drawn == {s["stream"]: s["orifices"] for s in v["injector"]["streams"]}
    assert min(drawn.values()) >= 1


@pytest.mark.parametrize("name", PRESETS)
def test_taken_values_solve_to_the_same_engine(name):
    """An empty field shows the value the app took: typed in, it must give the same engine."""
    v, d, r = solved(name)
    assert all(math.isfinite(x) for x in r["taken"].values()) and {"efficiency.cstar", "chamber.lstar_m", "injector.oxidizer.cd"} <= r["taken"].keys() and ("injector.impingement_rad" in r["taken"]) == (d["injector"].get("element", "doublet") in ("doublet", "triplet"))
    full = copy.deepcopy(d)
    for path in ("efficiency.cstar", "efficiency.nozzle", "chamber.lstar_m", "chamber.contraction_ratio", "injector.oxidizer.cd", "injector.fuel.cd", "injector.oxidizer.dp_over_pc", "injector.fuel.dp_over_pc"):
        *groups, last = path.split(".")
        o = full
        for g in groups:
            o = o.setdefault(g, {}) if o.get(g) is not None else o.__setitem__(g, {}) or o[g]
        if o.get(last) is None and not (last == "dp_over_pc" and (o.get("area_m2") or o.get("orifices"))):
            o[last] = r["taken"][path]
    again = module.solve(module.LiquidInputs.model_validate(full), {}, {}, None).values
    for k in ("thrust_vac_N", "isp_vac_s", "throat_diameter_m", "mdot_oxidizer_kg_s"):
        assert again["performance"][k] == pytest.approx(v["performance"][k], rel=1e-9)


@pytest.mark.parametrize("kind", ["mass_flow", "throat_diameter", "injector", "tank_pressure"])
def test_each_target_gives_the_same_engine_back(kind):
    v, d, r = solved("pressure_fed")
    row = next(x for x in r["targets"]["rows"] if x["id"] == kind)
    again = module.solve(module.LiquidInputs.model_validate({**copy.deepcopy(d), "target": {"kind": kind, "value": row["value"]}}), {}, {}, None).values
    assert again["performance"]["thrust_vac_N"] == pytest.approx(v["performance"]["thrust_vac_N"], rel=1e-6)
    assert [x["id"] for x in r["targets"]["rows"] if x["asked"]] == ["vacuum_thrust"]


def test_a_pump_fed_engine_has_no_tank_pressure_target():
    row = next(x for x in solved("gas_generator")[2]["targets"]["rows"] if x["id"] == "tank_pressure")
    assert row["value"] is None and row["note"] == view.PUMPED


def test_solve_summary_says_converged_balanced_or_not():
    assert solved("pressure_fed")[2]["solve"]["state"] == "converged" and solved("pressure_fed")[2]["solve"]["warnings"] == 1
    e = solved("expander")[2]["solve"]
    assert e["ok"] and e["title"] == "Balanced by the pump cycle"
    n = solved("pressure_fed", tanks={"oxidizer_Pa": 5e6, "fuel_Pa": 2.1e6})[2]["solve"]
    assert n["state"] == "not_converged" and not n["ok"] and "holds the chamber" in n["text"]


def test_dimensions_of_the_drawing_are_the_chambers():
    v, _, r = solved("gas_generator")
    d = {x["id"]: x["value_m"] for x in r["drawing"]["dimensions"]}
    c = v["chamber"]
    assert d["throat_diameter"] == c["throat_diameter_m"] and d["exit_diameter"] == c["exit_diameter_m"] and d["nozzle_length"] == pytest.approx(c["nozzle_length_m"])
    assert d["length_to_throat"] + d["nozzle_length"] == pytest.approx(d["total_length"], rel=1e-12)
    for m in r["drawing"]["dimensions"]:
        assert math.dist(m["from"], m["to"]) == pytest.approx(m["value_m"], rel=1e-9) or m["along"] == "x" and abs(m["to"][0] - m["from"][0]) == pytest.approx(m["value_m"], rel=1e-9)


def test_dry_mass_adds_up():
    m = solved("gas_generator")[2]["mass"]
    assert math.fsum(x["mass_kg"] for x in m["rows"]) == pytest.approx(m["total_kg"], rel=1e-12) and "estimate" in (m["label"] + m["note"]).lower()
