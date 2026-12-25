"""SET-01..SET-08 (T25): the settings list, the preferences, the settings file, the defaults of a new project, and the data folder."""

from __future__ import annotations

import json
import os
import sqlite3

import pytest

from rocketstudio import units
from rocketstudio.api.ui_routes import Prefs, RouteError
from rocketstudio.core import folders
from rocketstudio.core import settings_file as S
from rocketstudio.core.appinfo import user_data_dir

PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def other_values() -> dict:
    """A value that is not the default for every setting."""
    out = {}
    for s in S.SETTINGS:
        if s.key == "unit_overrides":
            v = {"length": "in", "pressure": "psi", "thrust": "lbf"}
        elif s.key == "atmosphere_default":
            v = {"model": "custom", "rows": [{"altitude_asl_m": 0, "pressure_Pa": 101000, "temperature_K": 290}, {"altitude_asl_m": 9000, "pressure_Pa": 31000, "temperature_K": 230}]}
        elif s.key == "report_defaults.logo":
            v = PNG
        elif s.key == "shortcuts":
            v = {"solve_page": "Ctrl+Shift+F9", "toggle_theme": ""}
        elif s.key == "report_defaults.sections":
            v = {"flight": ["summary", "curves"]}
        elif s.choices:
            v = next(c for c in s.choices if c != s.default)
        elif isinstance(s.default, bool):
            v = not s.default
        elif isinstance(s.default, str):
            v = "Ärger & <b>Söhne</b>"
        else:
            v = 0.5 * (s.lo + s.hi)
            v = int(v) if isinstance(s.default, int) and not isinstance(s.default, float) and s.key != "zoom" else v
        out[s.key] = v
    return out


def test_every_setting_has_a_place_a_default_and_words():
    assert len(S.SETTINGS) >= 40 and len(S.BY_KEY) == len(S.SETTINGS)
    p = Prefs(None).get()
    for s in S.SETTINGS:
        assert s.section in S.SECTIONS and s.label and s.what.endswith("."), s.key
        assert s.ok(s.default), s.key
        assert s.key.startswith("plugins.") or S.get(p, s.key) == s.default, s.key
    assert {k: v for k, v in S.default_prefs().items() if k not in S.GROUPS} == {k: p[k] for k in S.default_prefs() if k not in S.GROUPS}


def test_round_trip_and_each_value_really_changed(tmp_path):
    a = Prefs(tmp_path / "a")
    want = other_values()
    patch, limit = S.to_patch(want)
    a.update(patch)
    text = S.dumps(a.get(), limit, "1.2.3")
    b = Prefs(tmp_path / "b")
    patch, lim2 = S.to_patch(S.loads(text))
    b.update(patch)
    for s in S.SETTINGS:
        if s.key != "plugins.limit_s":
            assert S.get(b.get(), s.key) == want[s.key] != s.default, s.key
    assert lim2 == limit == want["plugins.limit_s"]
    assert not any(d in text for d in S.DOORS) and '"recent"' not in text
    assert Prefs(tmp_path / "b").get() == b.get()                                              # and after a restart


@pytest.mark.parametrize("text, code", [
    ("not json", "SETTINGS_NOT_JSON"), ("[" * 100000, "SETTINGS_NOT_JSON"), ('{"a": 1}', "SETTINGS_OTHER_FORMAT"), ("[]", "SETTINGS_OTHER_FORMAT"),
    (json.dumps({"format": S.FORMAT, "version": 99, "settings": {"theme": "dark"}}), "SETTINGS_NEWER"),
    (json.dumps({"format": S.FORMAT, "version": True, "settings": {"theme": "dark"}}), "SETTINGS_OTHER_FORMAT"),
    (json.dumps({"format": S.FORMAT, "version": 1, "settings": {}}), "SETTINGS_EMPTY"),
    (json.dumps({"format": S.FORMAT, "version": 1, "settings": {"online_data": True}}), "UNKNOWN_SETTING"),
    (json.dumps({"format": S.FORMAT, "version": 1, "settings": {"mcp_on": True}}), "UNKNOWN_SETTING"),
    (json.dumps({"format": S.FORMAT, "version": 1, "settings": {"theme": "pink"}}), "BAD_SETTING"),
    (json.dumps({"format": S.FORMAT, "version": 1, "settings": {"solver_defaults.mc_runs": 1e9}}), "BAD_SETTING"),
    (json.dumps({"format": S.FORMAT, "version": 1, "settings": {"solver_defaults.mc_runs": True}}), "BAD_SETTING"),
    ('{"format": "rocketstudio-settings", "version": 1, "settings": {"zoom": NaN}}', "BAD_SETTING"),
    ("x" * (S.MAX_BYTES + 1), "SETTINGS_TOO_LARGE")], ids=lambda v: v[:40])
def test_a_bad_file_is_refused_with_a_reason(text, code):
    with pytest.raises(S.SettingsError) as e:
        S.loads(text)
    assert e.value.code == code and e.value.message


@pytest.mark.parametrize("v", ["data:image/svg+xml;base64,PHN2Zz4=", "https://example.org/x.png", "data:image/png;base64,PHN2Zz4=", "x" * 800000, 5], ids=lambda v: str(v)[:40])
def test_only_a_small_picture_is_a_logo(v):
    with pytest.raises(S.SettingsError):
        S.check("report_defaults.logo", v)
    S.check("report_defaults.logo", PNG)
    S.check("report_defaults.logo", "")


def test_groups_change_one_entry_at_a_time(tmp_path):
    p = Prefs(tmp_path)
    p.update({"solver_defaults": {"mc_runs": 900}})
    p.update({"solver_defaults": {"mc_seed": 7}})
    assert p.get()["solver_defaults"] == {"mc_runs": 900, "mc_seed": 7}
    p.update({"solver_defaults": {"mc_runs": None}})
    assert p.get()["solver_defaults"] == {"mc_seed": 7}
    for bad in ({"solver_defaults": {"nothing": 1}}, {"solver_defaults": 5}, {"decimals": 9}, {"font_size": "huge"}, {"gpu": {"memory_percent": 99}}):
        with pytest.raises(RouteError):
            p.update(bad)
    assert p.get()["solver_defaults"] == {"mc_seed": 7}
    assert Prefs(None).get()["solver_defaults"] == {}                                          # one user's change never reaches the built-in defaults


@pytest.mark.parametrize("x, dec, want", [(1234.5678, 2, "1,234.57"), (5.0, 2, "5.00"), (0.0042, 1, "0.0042"), (0.042, 2, "0.042"), (12.345, 0, "12"), (3.0, 0, "3"),
                                          (0.5, 0, "0.50"), (1.5e7, 2, "1.500e7"), (2.0e-5, 2, "2.000e-5"), (0.0, 3, "0"), (-1234.5, 1, "-1,234.5"), (99.996, 2, "100.00")])
def test_decimal_places(x, dec, want):
    assert units.format_number(x, 4, decimals=dec) == want


def test_no_choice_of_decimals_changes_nothing():
    for x in (0.001234, 1.0, 12.3456, 99999.9, 1e-9, 7e6):
        assert units.format_number(x, 4) == units.format_number(x, 4, decimals=None)


def test_a_new_project_takes_the_defaults_and_an_untouched_user_gets_nothing():
    assert S.new_project_parts(Prefs(None).get()) == ({}, None)
    p = Prefs(None)
    p.update({"launch_site": {"elevation_m": 1400, "rail_length_m": 5.2}, "solver_defaults": {"mc_runs": 1000, "flight_rtol": 1e-8, "flight_max_step_s": 0.01},
              "report_defaults": {"author": "A", "page_size": "Letter"}})
    mods, rep = S.new_project_parts(p.get())
    assert mods == {"environment": {"site": {"elevation_m": 1400.0}, "rail": {"length_m": 5.2}}, "flight": {"integrator": {"rtol": 1e-8, "max_step_s": 0.01}}, "mc": {"runs": 1000}}
    assert rep == {"cover": {"author": "A"}, "page_size": "Letter"}
    from rocketstudio.flight.module import FlightInputs
    from rocketstudio.mc.module import McInputs
    assert FlightInputs.model_validate(mods["flight"]).integrator.rtol == 1e-8 and McInputs.model_validate(mods["mc"]).runs == 1000


# ------------------------------------------------------------------------------------------------ the data folder

@pytest.fixture()
def home(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(base))
    (base / "ui_prefs.json").write_text('{"theme": "light"}')
    (base / "motors").mkdir()
    (base / "motors" / "a.eng").write_text("x")
    (base / "autosave").mkdir()
    (base / "autosave" / "1.lock").write_text("")
    db = sqlite3.connect(base / "runs.sqlite")
    db.execute("create table t(a)")
    db.execute("insert into t values (5)")
    db.commit()
    yield base, db
    db.close()


def test_moving_the_data_folder(home, tmp_path):
    base, db = home
    to = tmp_path / "new place" / "daten"
    assert user_data_dir() == base
    r = folders.move(base, str(to))
    assert r["copied"] == 3 and (to / "motors" / "a.eng").read_text() == "x" and not (to / "autosave").exists()
    assert (base / "motors" / "a.eng").exists()                                                # the old files stay
    assert sqlite3.connect(to / "runs.sqlite").execute("select a from t").fetchone() == (5,)
    assert user_data_dir() == to
    (base / "ui_prefs.json").write_text('{"theme": "dark"}')                                   # this run still writes to the old place
    os.utime(base / "ui_prefs.json", (2e9, 2e9))
    assert folders.settle() == 1 and "dark" in (to / "ui_prefs.json").read_text()
    assert folders.settle() == 0
    (to / "motors" / "b.eng").write_text("y")
    folders.move(to, str(base))                                                                # and back
    assert folders.settle() == 0 and user_data_dir() == base and (base / "motors" / "b.eng").read_text() == "y" and not (base / "data_folder.json").exists()


def test_a_lost_folder_and_bad_targets(home, tmp_path):
    base, _ = home
    (base / "data_folder.json").write_text(json.dumps({"folder": str(tmp_path / "gone")}))
    assert user_data_dir() == base                                                             # a drive that is not plugged in: the app still starts
    full = tmp_path / "full"
    full.mkdir()
    (full / "mine.txt").write_text("x")
    for bad, code in (("", "NO_FOLDER"), ("rel/ative", "FOLDER_NOT_FULL"), (str(base), "SAME_FOLDER"), (str(base / "in"), "FOLDER_INSIDE"), (str(tmp_path), "FOLDER_INSIDE"),
                      (str(full), "FOLDER_NOT_EMPTY")):
        with pytest.raises(S.SettingsError) as e:
            folders.move(base, bad)
        assert e.value.code == code
    assert [p.name for p in full.iterdir()] == ["mine.txt"]


def test_listing_names_what_is_there(home):
    base, _ = home
    r = folders.listing(base)
    by = {x["id"]: x for x in r["libraries"]}
    assert r["folder"] == str(base) and by["motors"]["files"] == 1 and by["runs"]["bytes"] > 0 and by["plugins"]["exists"] is False


# ------------------------------------------------------------------------------------- what the cache of downloads holds (SET-06)

def test_the_cache_says_what_lies_in_it(tmp_path):
    from rocketstudio.weather.cache import Cache
    assert Cache(None).summary() == {} and Cache(tmp_path).summary() == {}
    c = Cache(tmp_path)
    for lat, day in ((30.0, "2026-12-01"), (31.0, "2026-12-03")):
        c.store({"source": "gfs", "lat": lat, "lon": 35.0, "valid_utc": f"{day}T12:00", "downloaded_utc": f"{day}T13:00Z", "levels": []})
    c.store({"source": "terrain", "lat": 30.0, "lon": 35.0, "downloaded_utc": "2026-12-02T00:00Z", "tile": {"name": "t", "number": 1}, "_head": b"h" * 10, "_raw": b"r" * 1000})
    s = c.summary()
    assert set(s) == {"gfs", "terrain"} and s["gfs"]["files"] == 2 and s["gfs"]["last_download_utc"] == "2026-12-03T13:00Z"
    assert s["gfs"]["bytes"] == sum(p.stat().st_size for p in (tmp_path / "cache" / "weather").glob("gfs_*.json"))
    assert s["terrain"]["files"] == 1 and s["terrain"]["bytes"] >= 1010
    assert c.remove() == 5 and c.summary() == {}
