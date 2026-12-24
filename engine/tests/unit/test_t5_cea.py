"""API-01 / EXP-03 / QA-01 with the real NASA CEA (laptop).

Skipped where `cea` is not installed (the cloud workspace), unless ROCKET_REQUIRE_CEA=1, which
tools/verify_T5.py sets on the laptop so that a missing package fails loudly.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
P2 = ROOT / "engine" / "tests" / "data" / "projects" / "p2_thermo_inputs.rocketstudio"
HAVE_CEA = importlib.util.find_spec("cea") is not None

if not HAVE_CEA:
    if os.environ.get("ROCKET_REQUIRE_CEA") == "1":
        def test_cea_installed():
            pytest.fail("ROCKET_REQUIRE_CEA=1 but the 'cea' package is not importable")
    else:
        pytestmark = pytest.mark.skip(reason="NASA CEA ('cea') not installed here")


def cli(*args):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-m", "rocketstudio", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=300)


def test_API_01_solve_thermo_equals_direct_call(tmp_path):
    from rocketstudio import thermo
    from rocketstudio.io import project_file

    f = tmp_path / "p.rocketstudio"
    shutil.copy(P2, f)
    p = cli("solve", "thermo", str(f), "--json", "--store", str(tmp_path / "runs.sqlite"))
    assert p.returncode == 0, p.stdout + p.stderr
    v = project_file.load(f).results["thermo"].values
    r = thermo.rocket({"fuel": [["RP-1", 1.0, 298.15]], "oxidizer": [["O2(L)", 1.0, 90.17]]},
                      2.6, 7.0e6, eps=20.0, model="shifting", ambient_p=101325.0)
    for k, x in r.summary().items():
        assert v[k] == x, k


def test_EXP_03_cache_hit_identical_values(tmp_path):
    f = tmp_path / "p.rocketstudio"
    shutil.copy(P2, f)
    db = str(tmp_path / "runs.sqlite")
    a = cli("solve", "thermo", str(f), "--json", "--store", db)
    va = json.loads(f.read_text(encoding="utf-8"))["results"]["thermo"]["values"]
    shutil.copy(P2, f)
    b = cli("solve", "thermo", str(f), "--json", "--store", db)
    vb = json.loads(f.read_text(encoding="utf-8"))["results"]["thermo"]["values"]
    assert a.returncode == 0 and b.returncode == 0
    assert json.loads(a.stdout)["outcomes"][-1]["cache_hit"] is False
    assert json.loads(b.stdout)["outcomes"][-1]["cache_hit"] is True
    assert va == vb


def test_QA_01_golden_run_one_case(tmp_path):
    out = tmp_path / "g.json"
    p = cli("golden", "run", "--only", "V-THERMO-30", "--out", str(out), "--json")
    assert p.returncode == 0, p.stdout + p.stderr
    g = json.loads(out.read_text(encoding="utf-8"))
    c = g["cases"][0]
    assert c["id"] == "V-THERMO-30" and c["reference"]["status"] == "pass"
    assert c["golden"]["status"] == "pass"
