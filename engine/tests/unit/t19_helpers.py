"""Helpers for the T19 hybrid tests: a synthetic thermochemistry grid (smooth closed-form stand-in values, NOT data) so the motor
tests do not depend on the laptop-generated CEA grids, demo motors for each feed, and CoolProp presence.

The synthetic grid's numbers are invented shapes with plausible magnitudes (an N2O/HTPB-like c* peak near O/F 7); they exist only
to exercise the code. verify_T19 G1 checks the real grids against NASA CEA on the laptop."""

from __future__ import annotations

import importlib.util
import json
import math
import os
from pathlib import Path

import pytest

from rocketstudio.hybrid import grid as G
from rocketstudio.propellants import ideal


def require_coolprop():
    if importlib.util.find_spec("CoolProp") is None:
        if os.environ.get("ROCKET_REQUIRE_COOLPROP"):
            raise RuntimeError("CoolProp is required (ROCKET_REQUIRE_COOLPROP=1)")
        pytest.skip("CoolProp not installed", allow_module_level=True)


def synthetic_values(of: float, pc: float) -> dict[str, float]:
    Tc = 1400.0 + 1900.0 * math.exp(-((of - 7.0) / 4.5) ** 2) + 30.0 * math.log(pc / 1e6)
    M = 0.0180 + 0.0012 * of - 0.00002 * of * of + 0.0002 * math.log(pc / 1e6)
    g = 1.26 - 0.006 * of + 0.0002 * of * of - 0.002 * math.log(pc / 1e6)
    cstar = ideal.cstar(Tc, M, g)
    cf = ideal.cf_vac(8.0, g)
    return {"Tc_K": Tc, "M_kg_mol": M, "gamma": g, "cstar_m_s": cstar, "Cf_vac": cf}


def write_synthetic_grid(folder: Path, pair: str = "N2O/HTPB") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    pcs, ts = G.DEFAULT_PC, [i / 59 for i in range(60)]             # one block: the invented shapes are smooth
    vals = {q: [[synthetic_values(G.node_of(0.5, G.OF_MAX, t), p)[q] for p in pcs] for t in ts] for q in G.QUANTITIES}
    doc = {"schema": G.SCHEMA, "pair": pair, "model": "shifting", "eps_ref": G.EPS_REF, "axes": {"pc_Pa": pcs},
           "of_edges": [[0.5] * len(pcs), [G.OF_MAX] * len(pcs)], "blocks": [{"t": ts, "values": vals}],
           "source": "SYNTHETIC test grid (closed-form shapes, not data)", "generated_by": "t19_helpers",
           "generator_code_hash": "synthetic", "cea_version": "none", "generated_source": "test"}
    p = folder / f"{G.PAIRS[pair]}.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    G._load.cache_clear()
    return p


FEEDS = ("constant", "n2o_blowdown", "gox_regulated", "n2o_pressurant")


def motor(feed: str) -> dict:
    from rocketstudio.hybrid import golden
    return golden.demo_motor(feed)


@pytest.fixture()
def grids(tmp_path, monkeypatch):
    """Synthetic grids for both demo pairs, installed as the app's grid folder for the test."""
    folder = tmp_path / "grids"
    write_synthetic_grid(folder, "N2O/HTPB")
    write_synthetic_grid(folder, "GOX/HTPB")
    monkeypatch.setattr(G, "grids_dir", lambda: folder)
    G._load.cache_clear()
    yield folder
    G._load.cache_clear()
