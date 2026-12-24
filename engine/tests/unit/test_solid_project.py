"""SOL-01..08 through the project: pipeline, stale, loss inputs from the project, CLI, cancel."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from rocketstudio.core import modules, pipeline, schema, state
from rocketstudio.io import project_file
from rocketstudio.solid import burnback, checks, project_link

ENGINE = Path(__file__).resolve().parents[2]
RIC = ENGINE / "tests" / "data" / "ric"


def project():
    p = schema.new_project("t8")
    p.modules["solid"] = schema.ModuleData(inputs=checks.demo_motors()["BATES x3"])
    return p


def test_solid_registered():
    spec = modules.Registry.default().get("solid")
    assert spec.solver is not None and spec.input_model is not None


def test_pipeline_solve_stale_and_loss_inputs():
    p = project()
    assert project_link.loss_inputs(p)["time_s"] is None
    out = pipeline.solve(p, "solid")
    assert out[-1].status == "solved", out[-1]
    res = p.results["solid"]
    assert res.values["badge"] == "ESTIMATE" and res.credibility
    li = project_link.loss_inputs(p)
    assert li["from"] == "project" and li["throat_diameter_m"] == 0.014
    assert li["time_s"] == pytest.approx(res.values["nominal"]["burn_time_s"])
    assert li["lstar_m"] > 0 and li["half_angle_rad"] > 0
    assert state.status(p, "solid") == "solved"
    p.modules["solid"].inputs["nozzle"]["throat_diameter_m"] = 0.015
    assert state.status(p, "solid") == "stale" and project_link.loss_inputs(p)["stale"]
    p.modules["solid"].inputs["nozzle"]["throat_diameter_m"] = 0.014
    assert state.status(p, "solid") == "solved"


def test_bad_inputs_become_result_errors():
    p = project()
    p.modules["solid"].inputs["nozzle"]["throat_diameter_m"] = -1
    out = pipeline.solve(p, "solid")
    assert out[-1].status == "failed"


def run_cli(*args, cwd):
    env = {"PYTHONPATH": str(ENGINE), "PATH": "", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    return subprocess.run([sys.executable, "-m", "rocketstudio", *args], capture_output=True, text=True, cwd=cwd, env=env)


def test_cli_commands(tmp_path):
    proj = tmp_path / "m.rocketstudio"
    r = run_cli("solid", "import-ric", str(RIC / "bates_knsb.ric"), "--project", str(proj), "--out", str(tmp_path / "in.json"), cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    r = run_cli("solve", "solid", str(proj), "--no-store", cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    r = run_cli("solid", "export", str(proj), "--out", str(tmp_path / "out"), cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert {p.name for p in (tmp_path / "out").iterdir()} == {"motor.eng", "motor.rse", "motor.csv", "motor_section.dxf", "motor_port.dxf"}
    r = run_cli("solid", "simulate", str(tmp_path / "in.json"), "--json", "--map-size", "128", cwd=tmp_path)
    assert r.returncode == 0 and json.loads(r.stdout)["summary"]["total_impulse_Ns"] > 0
    (tmp_path / "size.json").write_text(json.dumps({"propellant": checks.demo_propellant(),
                                                    "sizing": {"total_impulse_Ns": 1500, "burn_time_s": 1.8, "max_pc_Pa": 6e6, "grain_od_m": 0.06}}))
    r = run_cli("solid", "size", str(tmp_path / "size.json"), cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    (tmp_path / "bad.ric").write_text("data: !!python/object/apply:os.getcwd []\n")
    r = run_cli("solid", "import-ric", str(tmp_path / "bad.ric"), "--json", cwd=tmp_path)
    assert r.returncode == 2 and "RIC_UNSAFE_TAG" in r.stdout + r.stderr


@pytest.mark.parametrize("kind", ["burnback", "sizing"])
def test_cancel_is_fast_and_stores_nothing(kind):
    r = checks.cancel_samples(kind, 3, backend="auto", map_size=256)
    assert len(r["cancel_ms"]) == 3 and max(r["cancel_ms"]) <= 200.0, r
    assert r["ended"] == "cancelled" and r["result_stored"] is False


def _gap_ctx():
    """A job context that records when the cancel is checked: the longest gap between checks is the
    worst-case cancel latency of the job. Gaps are measured in this thread's CPU time (T12 decision, the
    T11 round 7 flake): the job's own work between two checks, which the load of other programs on the
    machine does not stretch, whereas a wall-clock gap measured 0.32 s once under the full suite's load."""
    import time

    class Ctx:
        def __init__(self):
            self.t = [time.thread_time()]
            self.where = set()

        def check_cancelled(self):
            import traceback
            self.t.append(time.thread_time())
            self.where.update(f.name for f in traceback.extract_stack(limit=8))

        progress = None
    return Ctx()


def test_cancel_reaches_every_long_step():
    """Round 2 on the laptop: one cancel took 269 ms. The steps without a check then (gas averaging,
    the ignition fill, 150k-cell contour chunks, the full run of a sizing proposal) now check."""
    import time
    from rocketstudio.solid import jobs as sj
    seg = dict(checks.SHAPE_EXAMPLES["finocyl"], core_diameter_m=0.0201)
    m = {"propellant": checks.demo_propellant(), "segments": [seg, dict(seg, length_m=0.1)],
         "nozzle": {"throat_diameter_m": 0.012, "exit_diameter_m": 0.034}}
    sj.job_simulate(_gap_ctx(), m, {"map_size": 128})            # warm the lazy imports
    burnback.clear_cache()
    c = _gap_ctx()
    sj.job_simulate(c, m, {"map_size": 512, "fmm_backend": "own"})
    c.t.append(time.thread_time())
    assert {"rhs", "burn_average_gas", "_levels_from_map"} <= c.where
    assert max(b - a for a, b in zip(c.t, c.t[1:])) < 0.2
    c = _gap_ctx()
    sj.job_size(c, {"propellant": checks.demo_propellant(),
                    "sizing": {"total_impulse_Ns": 2000.0, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.070}})
    c.t.append(time.thread_time())
    assert max(b - a for a, b in zip(c.t, c.t[1:])) < 0.2
