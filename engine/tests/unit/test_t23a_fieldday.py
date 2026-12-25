"""T23a FLT-24 (PLAN 8.8): the go/no-go check: each row's verdict, what is not known, the quick landing ellipse, and the weather it is flown in."""

from __future__ import annotations

import copy

import numpy as np
import pytest

pytest.importorskip("rocketpy")

from t23a_helpers import case  # noqa: E402
from rocketstudio.flight import fieldday as G  # noqa: E402
from rocketstudio.recovery import limits  # noqa: E402

NOW = "2026-12-24T12:00:00Z"
FIELD = [[-1000.0, -1000.0], [1000.0, -1000.0], [1000.0, 1000.0], [-1000.0, 1000.0]]
FINE = {"weather": {"source": "download", "title": "GFS", "valid_utc": "2026-12-24T12:00Z", "downloaded_utc": "2026-12-24T10:00:00Z", "observed": False}, "launch_utc": None, "now_utc": NOW,
        "surface_m_s": 3.0, "aloft_m_s": 8.0, "aloft_at_m": 300.0, "inclination_deg": 87.0, "ceiling_m": 1000.0, "ceiling_source": "site", "apogee_m": 500.0, "apogee_3sigma_m": 600.0,
        "landing_m": [100.0, 50.0], "field": FIELD, "ellipse": {"mean": [100.0, 50.0], "cov": [[900.0, 0.0], [0.0, 900.0]], "source": "quick"}, "require": None, "checks": []}


def judge(limits_=None, **over):
    f = copy.deepcopy(FINE)
    w = over.pop("weather", {})
    f.update(over)
    f["weather"].update(w)
    return G.assess(f, limits_)


def test_all_in_order_is_a_go_and_still_guidance():
    r = judge()
    assert r["verdict"] == "go" and r["reasons"] == [] and "range safety officer" in r["guidance"] and all(x["verdict"] == "go" for x in r["rows"])


@pytest.mark.parametrize("over, verdict, reasons", [
    ({"surface_m_s": 8.91}, "no_go", ["surface_wind"]), ({"surface_m_s": 8.9}, "caution", ["surface_wind"]), ({"surface_m_s": 6.7}, "go", []), ({"aloft_m_s": 15.1}, "caution", ["aloft_wind"]),
    ({"inclination_deg": 69.9}, "no_go", ["rail"]), ({"inclination_deg": 70.0}, "go", []), ({"landing_m": [1500.0, 0.0]}, "no_go", ["landing"]),
    ({"ellipse": {"mean": [900.0, 0.0], "cov": [[1600.0, 0.0], [0.0, 100.0]], "source": "mc"}}, "no_go", ["landing"]), ({"field": None}, "caution", ["landing"]), ({"ellipse": None}, "caution", ["landing"]),
    ({"ceiling_m": 499.0}, "no_go", ["ceiling"]), ({"ceiling_m": None}, "caution", ["ceiling"]), ({"apogee_3sigma_m": 1001.0}, "caution", ["apogee_3sigma"]),
    ({"weather": {"valid_utc": "2026-12-24T15:30Z"}}, "caution", ["weather_age"]), ({"weather": {"downloaded_utc": "2026-12-23T20:00Z"}}, "caution", ["weather_age"]),
    ({"weather": {"away_km": 50.1}}, "caution", ["weather"]), ({"weather": {"away_km": 20.0}}, "go", []), ({"weather": {"valid_utc": None}}, "caution", ["weather_age"]), ({"checks": [{"id": "stability", "title": "Stability", "why": "low", "verdict": "warn"}]}, "caution", ["checks"]),
    ({"checks": [{"id": "altitude_ceiling", "title": "Ceiling", "why": "high", "verdict": "warn"}]}, "go", []), ({"checks": None}, "caution", ["checks"]),
    ({"surface_m_s": 12.0, "field": None}, "no_go", ["surface_wind"]), ({"launch_utc": "2026-12-24T18:00"}, "caution", ["weather_age"])])
def test_the_worst_row_decides(over, verdict, reasons):
    r = judge(**over)
    assert (r["verdict"], r["reasons"]) == (verdict, reasons)


def test_nothing_known_is_never_a_go():
    r = judge(weather={"source": "none", "valid_utc": None}, surface_m_s=None, aloft_m_s=None)
    assert r["verdict"] == "caution" and r["reasons"][0] == "weather" and {"surface_wind", "aloft_wind"} <= set(r["reasons"])
    seen = judge(weather={"source": "none", "valid_utc": None, "observed": True}, surface_m_s=10.0, aloft_m_s=None)
    assert seen["verdict"] == "no_go" and seen["reasons"] == ["surface_wind"]


def test_own_limits_and_the_other_ellipse():
    r = judge({"surface_no_go_m_s": 2.0, "surface_caution_m_s": 1.0})
    assert r["verdict"] == "no_go" and next(x for x in r["rows"] if x["id"] == "surface_wind")["source"] == "your limit"
    e = {"mean": [900.0, 0.0], "cov": [[1600.0, 0.0], [0.0, 100.0]], "source": "mc"}
    assert judge(ellipse=e, require="1sigma")["verdict"] == "go" and judge(ellipse=e, require="3sigma")["verdict"] == "no_go"


def test_settings_are_checked_and_only_differences_stored():
    assert G.stored(G.settings(None)) is None and G.settings({})["limits"] == G.DEFAULTS
    s = G.settings({"observed": {"speed_m_s": 4, "from_deg": -90}, "launch_utc": "2026-12-24 15:00:33", "limits": {"valid_h": 6}})
    assert s["observed"]["from_deg"] == 270.0 and s["launch_utc"] == "2026-12-24T15:00" and G.stored(s)["limits"] == {"valid_h": 6.0}
    for bad in ({"observed": {"speed_m_s": -1}}, {"observed": 5}, {"launch_utc": "tomorrow"}, {"limits": {"surface_no_go_m_s": 5.0}}, {"limits": {"x": 1}}, {"limits": {"age_h": 1e9}}, {"place": 1}):
        with pytest.raises(G.FieldDayError):
            G.settings(bad)


def test_the_wind_at_the_pad_takes_the_lowest_level():
    env = {"wind": {"levels": [{"height_agl_m": 10.0, "speed_m_s": 3.0, "from_deg": 90.0}, {"height_agl_m": 500.0, "speed_m_s": 9.0, "from_deg": 100.0}]}}
    c = G.conditions(env, None, {"speed_m_s": 6.0, "from_deg": 180.0})
    assert [x["speed_m_s"] for x in c["env"]["wind"]["levels"]] == [6.0, 9.0] and c["weather"]["observed"] and env["wind"]["levels"][0]["speed_m_s"] == 3.0
    env["wind"]["levels"][0]["height_agl_m"] = 100.0
    c = G.conditions(env, None, {"speed_m_s": 6.0, "from_deg": 180.0})
    assert [x["height_agl_m"] for x in c["env"]["wind"]["levels"]] == [G.OBSERVED_AT_M, 100.0, 500.0]
    assert G.conditions({}, None, None)["weather"]["source"] == "none"


def test_a_download_for_another_place_is_noticed():
    import weather
    site = {"site": {"latitude_deg": 39.5, "longitude_deg": -8.3}}
    here, far = (G.conditions(site, weather.profile(3.0, lat=39.5, lon=lon), None)["weather"]["away_km"] for lon in (-8.3, -7.3))
    assert here == pytest.approx(0.0, abs=1e-6) and far == pytest.approx(111.32 * np.cos(np.radians(39.5)), rel=0.01)
    assert G.conditions({}, weather.profile(3.0), None)["weather"]["away_km"] is None
    assert G.conditions(site, weather.profile(3.0, lat=-39.5, lon=171.7), None)["weather"]["away_km"] > 19000


def test_the_quick_ellipse_adds_independent_errors():
    c = case("l1-generic-h", True)
    env = G.conditions(None, None, None)["env"]
    env = {**c["env"]}
    q = G.quick_ellipse(c, env)
    cov = sum(np.outer([p["east_m"], p["north_m"]], [p["east_m"], p["north_m"]]) for p in q["parts"])
    assert np.allclose(cov, q["cov"]) and q["flights"] == 2 * len(q["parts"]) and q["apogee_sd_m"] == pytest.approx(sum(p["apogee_m"] ** 2 for p in q["parts"]) ** 0.5)
    e = G.ellipses(q["mean"], q["cov"])
    assert [x["key"] for x in e][-1] and e[-1]["semi_major_m"] > e[0]["semi_major_m"] >= e[0]["semi_minor_m"]


def test_the_check_flies_the_project_and_keeps_its_facts():
    c = case("l1-generic-h", True)
    raw = {"site": {"field_boundary_m": FIELD, "ceiling_agl_m": 2000.0}, "rail": {"inclination_deg": 87.0}, "wind": {"levels": [{"height_agl_m": 10.0, "speed_m_s": 2.0, "from_deg": 270.0}]}}
    said = []
    r = G.check(c, G.conditions(raw, None, None), G.settings(None), limits.resolve(None), NOW, recovery=c["recovery"], progress=lambda f, m: said.append(f))
    assert r["flight"]["apogee_agl_m"] > 100 and r["map"]["track"] and r["map"]["source"] == "quick" and said[-1] == 1.0 and said == sorted(said)
    again = G.assess({**r["facts"], "now_utc": NOW}, r["limits"])
    assert again["rows"] == r["rows"] and again["verdict"] == r["verdict"]
