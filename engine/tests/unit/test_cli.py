"""API-01: `python -m rocketstudio` command line (module registry, solve, status, units, golden list).

Runs the CLI in a subprocess, exactly as verify scripts and users do. Solving with real CEA is in
test_t5_cea.py; here the thermo solve is expected to fail cleanly when CEA is missing.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "engine" / "tests" / "data" / "projects"


def cli(*args, cwd=None):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-m", "rocketstudio", *args], cwd=cwd or ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=300)


def test_API_01_help_lists_commands():
    p = cli("--help")
    assert p.returncode == 0
    for c in ("solve", "status", "modules", "units", "golden", "runs"):
        assert c in p.stdout


def test_API_01_modules_lists_registry():
    p = cli("modules", "--json")
    assert p.returncode == 0, p.stderr
    mods = {m["id"]: m for m in json.loads(p.stdout)}
    assert mods["thermo"]["solver"] is True and mods["thermo"]["task"] == "T5"
    # T15: flight has its solver. T16: Monte Carlo has its solver (it reads the flight and what the flight reads); structures
    # (T22) has none yet. T22: structures has its solver and reads the flight and what the flight reads; Optimise (T30) has none
    # yet. T30: Optimise has its solver too. Intent unchanged: the listing shows solvers and dependencies as registered
    assert mods["flight"]["solver"] is True and mods["flight"]["task"] == "T15"
    assert mods["mc"]["solver"] is True and mods["mc"]["task"] == "T16" and "flight" in mods["mc"]["depends_on"]
    assert mods["structures"]["solver"] is True and mods["structures"]["task"] == "T22" and "flight" in mods["structures"]["depends_on"]
    assert mods["opt"]["solver"] is True and mods["opt"]["task"] == "T30" and set(mods["opt"]["depends_on"]) == {"flight"}


def test_API_01_units_parse():
    p = cli("units", "parse", "2 in + 5 mm", "length", "--json")
    assert p.returncode == 0, p.stderr
    d = json.loads(p.stdout)
    assert d["si"] == 0.0558 and d["unit"] == "m"
    p = cli("units", "parse", "5 kg", "length", "--json")
    assert p.returncode == 2 and json.loads(p.stdout)["error"]["code"] == "DIMENSION"


def test_API_01_status(tmp_path):
    f = tmp_path / "p4.rocketstudio"
    shutil.copy(DATA / "p4_pipeline_stale.rocketstudio", f)
    p = cli("status", str(f), "--json")
    assert p.returncode == 0, p.stderr
    st = json.loads(p.stdout)
    assert st["solid"]["status"] == "stale" and st["mc"]["status"] == "stale"
    assert st["design"]["status"] == "unsolved"


def test_API_01_bad_project_file(tmp_path):
    f = tmp_path / "bad.rocketstudio"
    f.write_text("{", encoding="utf-8")
    p = cli("status", str(f), "--json")
    assert p.returncode == 2 and json.loads(p.stdout)["error"]["code"] == "BAD_JSON"


def test_API_01_unknown_module(tmp_path):
    f = tmp_path / "p2.rocketstudio"
    shutil.copy(DATA / "p2_thermo_inputs.rocketstudio", f)
    p = cli("solve", "nope", str(f), "--json")
    assert p.returncode == 2 and json.loads(p.stdout)["error"]["code"] == "UNKNOWN_MODULE"
    p = cli("solve", "flight", str(f), "--json")
    assert p.returncode == 2 and json.loads(p.stdout)["error"]["code"] in ("NO_SOLVER", "NO_INPUTS")


def test_API_01_solve_with_bad_inputs_fails_cleanly(tmp_path):
    """Input validation runs before any engine import, so this behaves the same with or without CEA."""
    f = tmp_path / "p2.rocketstudio"
    doc = json.loads((DATA / "p2_thermo_inputs.rocketstudio").read_text(encoding="utf-8"))
    doc["modules"]["thermo"]["inputs"]["pe_Pa"] = 100000.0          # eps and pe both given
    f.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    p = cli("solve", "thermo", str(f), "--json", "--store", str(tmp_path / "runs.sqlite"))
    assert p.returncode == 1
    out = json.loads(p.stdout)
    assert out["outcomes"][-1]["status"] == "failed"
    assert out["outcomes"][-1]["error"]["code"] == "BAD_INPUTS"
    saved = json.loads(f.read_text(encoding="utf-8"))
    assert saved["results"]["thermo"]["status"] == "failed"


def test_QA_01_golden_list():
    p = cli("golden", "list", "--json")
    assert p.returncode == 0, p.stderr
    rows = json.loads(p.stdout)
    th = [r for r in rows if r["id"].startswith("V-THERMO-")]
    assert len(th) == 15 and all(r["runner"] for r in th)
