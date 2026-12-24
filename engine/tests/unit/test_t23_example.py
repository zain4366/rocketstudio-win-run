"""SH-09 (T23): the three-stage example opens, flies with both engines and every stage comes down; the file is what its script writes."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("rocketpy")

ROOT = Path(__file__).resolve().parents[3]


def test_the_file_is_what_the_script_writes():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "t23" / "make_examples.py"), "--check"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("engine", ["6dof", "3dof"])
def test_it_flies(engine):
    from t15_helpers import solve_flight
    from rocketstudio import examples
    from rocketstudio.io import project_file
    p = project_file.loads(examples.text_of("three-stage-model")[1])
    assert not p.results
    v = solve_flight(p, {**p.modules["flight"].inputs, "engine": engine})
    st = v["staging"]
    kinds = [e["kind"] for e in v["events"]]
    print(engine, {k: v["summary"].get(k) for k in ("apogee_agl_m", "max_speed_m_s", "rail_exit_speed_m_s", "min_stability_margin_cal", "impact_speed_m_s")}, v["warnings"], [(p["name"], p["landing"]) for p in st["parts"]])
    assert len(st["burns"]) == 3 and len(st["parts"]) == 2 and kinds.count("separation") == 2 and kinds.count("ignition") == 3
    assert 150 < v["summary"]["apogee_agl_m"] < 900 and v["summary"]["rail_exit_speed_m_s"] > 10
    if engine == "6dof":                                     # a point mass has no margin
        assert 1.0 < v["summary"]["min_stability_margin_cal"]
    s = v["series"]
    assert s["t"][-1] == pytest.approx(v["summary"]["flight_time_s"], abs=0.06) and abs(s["vars"]["altitude"][-1]) < 0.5      # drawn down to the ground
    assert v["summary"]["impact_speed_m_s"] < 7.0
