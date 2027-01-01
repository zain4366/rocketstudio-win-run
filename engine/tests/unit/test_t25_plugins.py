"""FLT-16 (T25): what makes a plugin fly or not, what each hook does, what the guard refuses, and the marks its results carry."""

from __future__ import annotations

import math
import time

import numpy as np
import pytest

pytest.importorskip("rocketpy")

from t25_helpers import EXAMPLES, Ctx, fly, flight_project, make_link, project_with, ref, solve_flight, user_with  # noqa: E402

from pydantic import ValidationError  # noqa: E402

from rocketstudio.flight.module import FlightInputs  # noqa: E402
from rocketstudio.plugins import PluginError, host, marks_of  # noqa: E402
from rocketstudio.plugins.api import HOOKS  # noqa: E402
from rocketstudio.plugins.trust import Store, inspect  # noqa: E402

NO_FAIL = {"failure": {"enabled": False}}
BRAKES = {"enabled": True, "cd_full": 1.5}


@pytest.fixture(scope="module")
def plain():
    return solve_flight(flight_project(flight=NO_FAIL))


# ------------------------------------------------------------------------------------------------ trust

def test_off_by_default_and_nothing_flies(tmp_path):
    s = user_with(tmp_path, {"cold_motor.py": "example"}, enabled=False)
    assert Store(tmp_path).enabled() is False
    v, err, _ = fly(s, project_with([ref(s, "cold_motor.py")]))
    assert v is None and err["code"] == "PLUGINS_OFF"


def test_a_user_without_a_home_folder_has_no_plugins(monkeypatch):
    """The command line of a service's account on Windows: nothing says where its data would be."""
    from rocketstudio.core import appinfo

    def nowhere():
        raise RuntimeError("Could not determine home directory.")
    monkeypatch.setattr(appinfo, "user_data_dir", nowhere)
    monkeypatch.setattr(host, "_PERMIT", None)
    with host.as_user():
        assert host._PERMIT["enabled"] is False and host._PERMIT["trusted"] == {} and host._PERMIT["folder"] is None
    assert host._PERMIT is None


@pytest.mark.parametrize("text", ['{"enabled": "true"}', '{"enabled": 1}', "[]", "{not json", ""])
def test_a_damaged_switch_file_means_off(tmp_path, text):
    (tmp_path / "plugins.json").write_text(text)
    assert Store(tmp_path).enabled() is False and Store(tmp_path).trusted() == {}


def test_trust_is_for_exact_bytes(tmp_path):
    s = user_with(tmp_path, {"cold_motor.py": "example"}, trust=False)
    r = ref(s, "cold_motor.py")
    assert fly(s, project_with([r]))[1]["code"] == "PLUGIN_NOT_TRUSTED"
    s.trust("cold_motor.py", r["sha256"])
    assert fly(s, project_with([r]))[1] is None
    f = s.folder / "cold_motor.py"
    f.write_bytes(f.read_bytes() + b" ")
    assert fly(s, project_with([r]))[1]["code"] == "PLUGIN_CHANGED"
    assert next(x for x in s.files())["state"] == "changed"
    with pytest.raises(PluginError) as e:                                       # the hash that was shown no longer fits the file
        s.trust("cold_motor.py", r["sha256"])
    assert e.value.code == "PLUGIN_CHANGED"
    s.trust("cold_motor.py", ref(s, "cold_motor.py")["sha256"])
    assert fly(s, project_with([r]))[1]["code"] == "PLUGIN_OTHER_VERSION"       # the project still names the old text


@pytest.mark.parametrize("name", ["../x.py", "a/b.py", "x.txt", "x.pyc", "x.py.exe", ".py", "C:\\x.py", "x"])
def test_only_py_files_directly_in_the_folder(tmp_path, name):
    s = user_with(tmp_path, {"cold_motor.py": "example"})
    (tmp_path / "x.py").write_text("def thrust(t, force, api): return force\n")
    with pytest.raises(PluginError) as e:
        s.trust(name, "0" * 64)
    assert e.value.code == "PLUGIN_NOT_PY"
    with pytest.raises(ValidationError):                                        # nor can a project name it
        FlightInputs.model_validate({"plugins": [{"name": name, "sha256": "0" * 64}]})


def test_a_link_is_refused(tmp_path):
    s = user_with(tmp_path, {})
    out = tmp_path / "elsewhere" / "x.py"
    out.parent.mkdir()
    out.write_text("def thrust(t, force, api): return force\n")
    make_link(s.folder / "link.py", out)
    (s.folder / "folder.py").mkdir()
    for n in ("link.py", "folder.py"):
        with pytest.raises(PluginError) as e:
            s.text(n)
        assert e.value.code == "PLUGIN_LINK"
    assert {x["state"] for x in s.files()} == {"refused"}


def test_reading_a_plugin_never_runs_it(tmp_path):
    flag = tmp_path / "ran"
    s = user_with(tmp_path, {"bad.py": f"open({str(flag)!r}, 'w').write('x')\nPARAMS = {{'a': 1}}\ndef thrust(t, force, api):\n    return force\n"})
    assert s.files()[0]["hooks"] == ["thrust"] and s.text("bad.py")["params"] == {"a": 1} and not flag.exists()


@pytest.mark.parametrize("src, word", [("def thrust(t, api): return 1", "arguments"), ("x = 1", "no hook"), ("def (", "not readable"),
                                       ("PARAMS = {'a': open}\ndef thrust(t, f, api): return f", "PARAMS"), ("PARAMS = {'a': [1]}\ndef thrust(t, f, api): return f", "PARAMS")])
def test_a_broken_plugin_says_what_is_wrong(src, word):
    assert word in inspect(src.encode())["problem"]


# ------------------------------------------------------------------------------------------------ the hooks

def test_every_hook_has_a_shipped_example():
    assert set(HOOKS) == {"air_brakes", "drag", "thrust", "wind", "results"}
    for k, h in HOOKS.items():
        info = inspect((EXAMPLES / h["example"]).read_bytes())
        assert info["problem"] is None and k in info["hooks"] and info["what"]


def test_plugin_air_brake_is_the_built_in_one(tmp_path):
    want = solve_flight(flight_project(flight={**NO_FAIL, "air_brakes": {**BRAKES, "law": {"kind": "target_apogee", "target_agl_m": 600.0}}}))
    s = user_with(tmp_path, {"hold_apogee.py": "example"})
    from rocketstudio.flight.airbrakes import BISECTIONS
    v, err, _ = fly(s, project_with([ref(s, "hold_apogee.py", target_m=600.0, halvings=BISECTIONS)], {"air_brakes": BRAKES}))
    assert err is None
    for k, x in want["summary"].items():
        y = v["summary"][k]
        assert y == x or isinstance(x, float) and abs(y - x) <= 1e-9 * max(1.0, abs(x)), k
    assert v["air_brakes"]["track"] == want["air_brakes"]["track"] and v["air_brakes"]["plugin"] == "hold_apogee.py"
    assert want["badge"] != "ESTIMATE" and v["badge"] == "ESTIMATE"


def test_drag_thrust_and_wind_reach_the_flight(tmp_path, plain):
    s = user_with(tmp_path, {"cold_motor.py": "example", "sea_breeze.py": "example", "more_drag.py": "def drag(mach, cd, motor_on, api):\n    return 2 * cd\n"})
    v, err, _ = fly(s, project_with([ref(s, "cold_motor.py", factor=0.9)]))
    assert err is None and v["summary"]["apogee_agl_m"] < plain["summary"]["apogee_agl_m"]
    t, f = (np.array(v["series"]["vars"]["thrust"] if k else v["series"]["t"], float) for k in (0, 1))
    t0, f0 = (np.array(plain["series"]["vars"]["thrust"] if k else plain["series"]["t"], float) for k in (0, 1))
    assert np.nanmax(f) == pytest.approx(0.9 * np.nanmax(f0), rel=2e-3)
    v, err, _ = fly(s, project_with([ref(s, "more_drag.py")]))
    assert err is None and v["summary"]["apogee_agl_m"] < 0.95 * plain["summary"]["apogee_agl_m"]
    v, err, _ = fly(s, project_with([ref(s, "sea_breeze.py", towards_east=9.0, depth_m=5000.0)]))
    assert err is None and abs(v["summary"]["landing_distance_m"] - plain["summary"]["landing_distance_m"]) > 5.0


def test_doing_nothing_is_the_plain_flight(tmp_path, plain):
    """A plugin that hands back what it was given: the same numbers, so the hooks themselves add nothing."""
    src = ("def drag(mach, cd, motor_on, api):\n    return cd\ndef thrust(t, force, api):\n    return force\n")
    s = user_with(tmp_path, {"same.py": src})
    v, err, _ = fly(s, project_with([ref(s, "same.py")]))
    assert err is None and v["summary"] == plain["summary"] and v["series"] == plain["series"]


def test_results_hook_and_its_file(tmp_path, plain):
    s = user_with(tmp_path, {"energy_report.py": "example"})
    v, err, _ = fly(s, project_with([ref(s, "energy_report.py")]))
    assert err is None and v["summary"] == plain["summary"]
    p = v["plugins"][0]
    assert p["files"] == ["energy.csv"] and p["results"]["Potential energy at apogee"]["unit"] == "J" and "energy.csv" in p["log"][0]
    m = np.interp(plain["summary"]["apogee_t_s"], plain["series"]["t"], np.array(plain["series"]["vars"]["mass"], float))
    assert p["results"]["Potential energy at apogee"]["value"] == pytest.approx(m * 9.80665 * plain["summary"]["apogee_agl_m"], rel=5e-3)
    files = list(s.output.rglob("energy.csv"))
    assert len(files) == 1 and str(s.root) not in str(v)                        # no path of this computer in the result


def test_a_plugin_law_needs_brakes_and_only_one_moves_them(tmp_path):
    s = user_with(tmp_path, {"hold_apogee.py": "example", "other.py": "def air_brakes(state, api):\n    return 0\n"})
    assert fly(s, project_with([ref(s, "hold_apogee.py")]))[1]["code"] == "PLUGIN_NO_BRAKES"
    assert fly(s, project_with([ref(s, "hold_apogee.py"), ref(s, "other.py")], {"air_brakes": BRAKES}))[1]["code"] == "PLUGIN_TWO_LAWS"


# ------------------------------------------------------------------------------------------------ what goes wrong

@pytest.mark.parametrize("body, code, word", [
    ("def thrust(t, force, api):\n    return float('nan')\n", "PLUGIN_VALUE", "thrust"),
    ("def drag(mach, cd, motor_on, api):\n    return -1\n", "PLUGIN_VALUE", "drag"),
    ("def wind(height, east, north, api):\n    return 5\n", "PLUGIN_VALUE", "wind"),
    ("def thrust(t, force, api):\n    return force / 0\n", "PLUGIN_FAILED", "line 2"),
    ("import nothing_like_this\ndef thrust(t, force, api):\n    return force\n", "PLUGIN_FAILED", "nothing_like_this"),
    ("import sys\ndef thrust(t, force, api):\n    sys.exit(0)\n", "PLUGIN_FAILED", "SystemExit"),
    ("import os\ndef thrust(t, force, api):\n    os._exit(0)\n", "PLUGIN_CRASHED", "thrust")])
def test_a_failing_plugin_is_named(tmp_path, body, code, word):
    s = user_with(tmp_path, {"p.py": body})
    v, err, _ = fly(s, project_with([ref(s, "p.py")]))
    assert v is None and err["code"] == code and "p.py" in err["message"] and word in err["message"]


LOOPS = {"python_loop": "    while True:\n        pass\n", "holds_interpreter": "    return len(str(3 ** (10 ** 9)))\n", "sleep": "    import time\n    time.sleep(600)\n"}


@pytest.mark.parametrize("kind", sorted(LOOPS))
def test_a_looping_plugin_is_stopped(tmp_path, kind):
    s = user_with(tmp_path, {"p.py": "def thrust(t, force, api):\n" + LOOPS[kind]}, limit_s=1.0)
    t = time.monotonic()
    v, err, _ = fly(s, project_with([ref(s, "p.py")]))
    assert v is None and err["code"] == "PLUGIN_TIMEOUT" and "p.py" in err["message"] and "1 s" in err["message"]
    assert time.monotonic() - t < 60


def test_a_flight_with_plugins_can_be_cancelled(tmp_path):
    import threading

    from rocketstudio.core.jobs import JobCancelled
    s = user_with(tmp_path, {"p.py": "import time\ndef thrust(t, force, api):\n    time.sleep(50)\n    return force\n"}, limit_s=60.0)
    c = Ctx()
    threading.Timer(6.0, c.cancel).start()
    t = time.monotonic()
    with pytest.raises(JobCancelled):
        fly(s, project_with([ref(s, "p.py")]), c)
    assert time.monotonic() - t < 30


GUARDED = {
    "connect": "import socket\n    s = socket.socket()\n    s.connect(('127.0.0.1', 9))",
    "dns": "import socket\n    socket.getaddrinfo('example.org', 80)",
    "udp": "import socket\n    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('127.0.0.1', 9))",
    "url": "import urllib.request\n    urllib.request.urlopen('http://127.0.0.1:9/')",
    "process": "import subprocess, sys\n    subprocess.run([sys.executable, '-c', '1'])",
    "system": "import os\n    os.system('echo x')",
    "write_outside": "open(api.output.parent.parent / 'out.txt', 'w').write('x')",
    "remove_outside": "import os\n    os.remove(api.output.parent.parent / 'keep.txt')",
    "rename_outside": "import os\n    (api.output / 'a').write_text('x')\n    os.replace(api.output / 'a', api.output.parent.parent / 'out.txt')",
    "sqlite_outside": "import sqlite3\n    sqlite3.connect(api.output.parent.parent / 'out.txt')",
    "ctypes": "import ctypes, os\n    ctypes.CDLL('kernel32.dll' if os.name == 'nt' else None)"}


@pytest.mark.parametrize("kind", sorted(GUARDED))
def test_the_guard_refuses(tmp_path, kind):
    s = user_with(tmp_path, {"p.py": f"def results(flight, api):\n    {GUARDED[kind]}\n"})
    (tmp_path / "keep.txt").write_text("x")
    v, err, _ = fly(s, project_with([ref(s, "p.py")]))
    assert v is None and err["code"] == "PLUGIN_BLOCKED" and "p.py" in err["message"]
    assert (tmp_path / "keep.txt").exists() and not (tmp_path / "out.txt").exists()


def test_a_refusal_that_the_plugin_hides_is_still_logged(tmp_path):
    src = ("import socket\ndef results(flight, api):\n    try:\n        socket.create_connection(('127.0.0.1', 9), 1)\n    except OSError:\n        pass\n    return {'ok': 1}\n")
    s = user_with(tmp_path, {"p.py": src})
    v, err, _ = fly(s, project_with([ref(s, "p.py")]))
    assert err is None and v["plugins"][0]["results"] == {"ok": {"value": 1.0, "unit": ""}}
    assert v["plugins"][0]["refused"] and all(r["what"] == "connect to anything" for r in v["plugins"][0]["refused"])


def test_a_thread_of_the_plugin_is_guarded_too(tmp_path):
    src = ("import socket, threading\nseen = []\ndef go():\n    try:\n        socket.create_connection(('127.0.0.1', 9), 1)\n    except Exception as e:\n        seen.append(type(e).__name__)\n"
           "def results(flight, api):\n    t = threading.Thread(target=go)\n    t.start()\n    t.join()\n    return {'seen': seen[0]}\n")
    s = user_with(tmp_path, {"p.py": src})
    v, err, _ = fly(s, project_with([ref(s, "p.py")]))
    assert err is None and v["plugins"][0]["results"]["seen"]["value"] == "PluginBlocked"


def test_what_the_documents_promise_can_be_imported(tmp_path):
    """At the top of the file and first of all inside a hook, where the guard watches; the text of docs/plugins.md names each."""
    from pathlib import Path

    from rocketstudio.plugins.api import IMPORTS
    text = "".join(f"import {m}\n" for m in IMPORTS)
    s = user_with(tmp_path, {"top.py": text + "\ndef results(flight, api):\n    return {'mean': statistics.mean([1.0, 2.0]), 'n': scipy.interpolate.interp1d([0, 1], [0, 2])(0.5)}\n",
                             "late.py": "def results(flight, api):\n" + "".join(f"    import {m}\n" for m in IMPORTS) + "    return {'n': scipy.optimize.brentq(math.cos, 1, 2)}\n"})
    v, err, _ = fly(s, project_with([ref(s, "top.py"), ref(s, "late.py")]))
    assert err is None, err
    assert [p["results"]["n"]["value"] for p in v["plugins"]] == [1.0, pytest.approx(math.pi / 2)] and not any(p["refused"] for p in v["plugins"])
    doc = (Path(__file__).resolve().parents[3] / "docs" / "plugins.md").read_text(encoding="utf-8")
    assert [m for m in IMPORTS if f"`{m.split('.')[-1]}`" not in doc] == []


# ------------------------------------------------------------------------------------------------ where the marks go, and who refuses

def test_marks_and_the_dependants(tmp_path):
    from rocketstudio.core import pipeline
    s = user_with(tmp_path, {"cold_motor.py": "example"})
    r = ref(s, "cold_motor.py")
    v, err, p = fly(s, project_with([r]))
    mark = f"modified by plugin cold_motor.py {r['sha256'][:12]}"
    assert err is None and marks_of(v) == [mark] and mark in v["warnings"] and v["badge"] == "ESTIMATE"
    from rocketstudio.core.schema import ModuleData
    p.modules["structures"] = ModuleData(inputs={})
    p.modules["mc"] = ModuleData(inputs={"runs": 10})
    out = pipeline.solve(p, "structures", upstream=False)
    assert out[0].status == "solved" and marks_of(p.results["structures"].values) == [mark]
    out = pipeline.solve(p, "mc", upstream=False)
    assert out[0].status == "failed" and out[0].error["code"] == "PLUGINS_NOT_HERE"            # a Monte Carlo flies them only where plugins may run (test_t32a_plugins.py)


def test_no_other_way_flies_a_plugin(tmp_path):
    """The pipeline in this process, the 3-DOF engine: refused, never flown without the plugin."""
    from rocketstudio.core import pipeline
    s = user_with(tmp_path, {"cold_motor.py": "example"})
    p = project_with([ref(s, "cold_motor.py")])
    out = pipeline.solve(p, "flight")
    assert out[-1].status == "failed" and out[-1].error["code"] == "PLUGINS_NOT_HERE"
    assert fly(s, project_with([ref(s, "cold_motor.py")], {"engine": "3dof"}))[1]["code"] == "PLUGINS_6DOF_ONLY"


def test_failure_modes_fly_with_the_plugin(tmp_path):
    s = user_with(tmp_path, {"cold_motor.py": "example"})
    v, err, _ = fly(s, project_with([ref(s, "cold_motor.py")], {"failure": {"enabled": True, "modes": ["no_parachute"]}}))
    assert err is None
    m = v["failure"]["modes"][0]
    assert "error" not in m["6dof"] and "plugins" in m["3dof"]["error"]


def test_a_project_without_plugins_keeps_its_result(plain):
    assert "plugins" not in plain and "plugins" not in plain["flown_inputs"]
    assert math.isfinite(plain["summary"]["apogee_agl_m"])
