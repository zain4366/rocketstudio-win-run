"""The hybrid module through the project pipeline, the stale graph, the CLI and the /v1/hybrid routes (SH-06; T19)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from t19_helpers import grids, motor, require_coolprop  # noqa: F401

require_coolprop()

from rocketstudio.core import modules, pipeline, schema, state  # noqa: E402

ENGINE = Path(__file__).resolve().parents[2]


def project():
    p = schema.new_project("t19")
    p.modules["hybrid"] = schema.ModuleData(inputs=motor("constant"))
    return p


def test_hybrid_registered():
    spec = modules.Registry.default().get("hybrid")
    assert spec.solver is not None and spec.input_model is not None and spec.task == "T19"


def test_pipeline_solve_and_stale_on_throat_and_thermo(grids):
    p = project()
    p.modules["thermo"] = schema.ModuleData(inputs={"propellants": {"fuel": [{"name": "HTPB", "fraction": 1.0, "T_K": 298.15}],
                                                                    "oxidizer": [{"name": "N2O", "fraction": 1.0, "T_K": 298.15}]},
                                                    "of": 6.0, "pc_Pa": 3e6, "eps": 8.0})
    out = pipeline.solve(p, "hybrid", upstream=False)
    assert out[-1].status == "solved", out[-1]
    assert state.status(p, "hybrid") == "solved"
    p.modules["hybrid"].inputs["nozzle"]["throat_diameter_m"] *= 1.01
    assert state.status(p, "hybrid") == "stale"
    p.modules["hybrid"].inputs["nozzle"]["throat_diameter_m"] /= 1.01
    assert state.status(p, "hybrid") == "solved"
    p.modules["thermo"].inputs["of"] = 6.5
    assert state.status(p, "hybrid") == "stale"


def test_flight_depends_on_a_hybrid_motor():
    reg = modules.Registry.default()
    p = project()
    p.modules["flight"] = schema.ModuleData(inputs={"motor": {"source": "hybrid"}})
    assert "hybrid" in reg.deps_of(p, "flight")


def test_bad_inputs_fail_without_compute(grids):
    p = project()
    p.modules["hybrid"].inputs["grain"]["length_m"] = -1
    assert pipeline.solve(p, "hybrid")[-1].status == "failed"


def test_api_routes(tmp_path, monkeypatch, grids):
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, _ = start(tmp_path, engines=DownEngines())
    try:
        port = httpd.server_port
        req(port, "POST", "/v1/project/new", {"name": "t19"})
        for path in ("/v1/hybrid/defaults", "/v1/hybrid/laws", "/v1/hybrid/review"):
            st, body = req(port, "GET", path)
            assert st == 200, (path, body)
        st, body = req(port, "POST", "/v1/hybrid/law_curve", {"law_id": "ZK06-01"})
        assert st == 200 and len(body["gox_kg_m2s"]) > 20
        st, body = req(port, "POST", "/v1/hybrid/injector", {"T1_K": 280.0, "P1_Pa": 4.955e6, "dp_Pa": [1e6, 2e6, 3e6], "cd": 0.77,
                                                              "holes": 1, "hole_diameter_m": 0.0015})
        assert st == 200 and len(body["points"]) == 3 and all("spi_kg_s" in r and "hem_kg_s" in r for r in body["points"])
        st, body = req(port, "POST", "/v1/hybrid/inputs", {"inputs": motor("constant")})
        assert st == 200, body
        st, body = req(port, "POST", "/v1/hybrid/inputs", {"inputs": {"mode": "simulate"}})
        assert st == 422
        st, body = req(port, "POST", "/v1/hybrid/n2o", {"T_K": 290.0})
        assert st == 200 and body["p_Pa"] > 4e6
    finally:
        stop(httpd)


def test_cli_solves_hybrid(tmp_path, grids):
    from rocketstudio.io import project_file
    p = project()
    f = tmp_path / "h.rocketstudio"
    f.write_text(project_file.dumps(p), encoding="utf-8")
    code = ("import sys, json; from rocketstudio.hybrid import grid as G; from pathlib import Path; "
            f"G.grids_dir = lambda: Path({str(grids)!r}); "
            "from rocketstudio.cli.main import main; sys.exit(main(sys.argv[1:]))")
    r = subprocess.run([sys.executable, "-c", code, "solve", "hybrid", str(f), "--json", "--no-store"], capture_output=True, text=True,
                       env={**__import__("os").environ, "PYTHONPATH": str(ENGINE) + __import__("os").pathsep + __import__("os").environ.get("PYTHONPATH", "")})
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
