"""Thermo engine worker against the real NASA CEA (K6 in development form): the worker process
gives T1's smoke_lox_rp1 values to <= 1e-9 relative. The frozen app repeats this in verify_T2 K6.

Skipped where `cea` is not installed (the cloud workspace), unless ROCKET_REQUIRE_CEA=1, which
tools/verify_T2.ps1 sets on the laptop so that a missing package fails loudly."""

import importlib.util
import json
import math
import os
from pathlib import Path

import pytest

from rocketstudio.api import paths
from rocketstudio.api.engines import EngineProcess

ROOT = Path(__file__).resolve().parents[3]
HAVE_CEA = importlib.util.find_spec("cea") is not None
if not HAVE_CEA:
    if os.environ.get("ROCKET_REQUIRE_CEA") == "1":
        def test_cea_installed():
            pytest.fail("ROCKET_REQUIRE_CEA=1 but the 'cea' package is not importable")
    else:
        pytestmark = pytest.mark.skip(reason="NASA CEA ('cea') not installed here")

SMOKE = {"propellants": {"fuel": [["RP-1", 1, 298.15]], "oxidizer": [["O2(L)", 1, 90.17]]},
         "of": 2.6, "pc": 7.0e6, "eps": 20.0, "model": "shifting"}


@pytest.fixture(scope="module")
def thermo():
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    e = EngineProcess("thermo", paths.worker_argv("thermo"), env=env, ready_timeout=120.0)
    e.start()
    assert e.wait_ready(120.0), e.status()
    yield e
    e.stop()


def _max_rel(got, ref):
    worst = 0.0
    for k, v in ref.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            g = got[k]
            worst = max(worst, abs(g - v) / abs(v) if v else abs(g - v))
            assert math.isfinite(g), k
    return worst


def test_PRP_01_worker_ready_info(thermo):
    info = thermo.status()["info"]
    assert info["source"].startswith("NASA CEA ")
    assert Path(info["cea_data_dir"]).name == "data"


def test_PRP_01_worker_fresh_solve_equals_T1_smoke(thermo):
    ref = json.loads((ROOT / "results/T1/env.json").read_text(encoding="utf-8"))["smoke_lox_rp1"]
    out = thermo.request("rocket", dict(SMOKE, fresh=True))
    assert out["summary"]["source"] == ref["source"]
    assert _max_rel(out["summary"], ref) <= 1e-9


def test_PRP_01_worker_bad_input_is_error_not_crash(thermo):
    from rocketstudio.api.engines import EngineError
    with pytest.raises(EngineError):
        thermo.request("rocket", dict(SMOKE, propellants={"fuel": [["NOT-A-SPECIES", 1, 298.15]],
                                                          "oxidizer": [["O2(L)", 1, 90.17]]}))
    assert thermo.request("rocket", SMOKE)["summary"]["Tc_K"] > 3000
