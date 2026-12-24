"""PRP-06: the fallback chain NASA CEA -> embedded table -> screening estimate, with the source
named on every result and ESTIMATE on every fallback result (PLAN 8.13). Runs without NASA CEA:
the solver is the fake of test_thermo_wrapper_fake, or is taken away."""

import json
import math
from pathlib import Path

import pytest

from rocketstudio.core import credibility as cr, pipeline, schema
from rocketstudio.propellants import ideal, library as L, sources, tables
from rocketstudio.thermo import api
from test_thermo_wrapper_fake import FakeCea, FakeSolver

ROOT = Path(__file__).resolve().parents[3]
LOX_RP1 = {"fuel": [["RP-1", 1.0, 298.15]], "oxidizer": [["O2(L)", 1.0, 90.17]]}
KNSB = {"fuel": [["sorbitol", 1.0, 298.15]], "oxidizer": [["KNO3", 1.0, 298.15]]}
T1 = json.loads((ROOT / "results" / "T1" / "cea_grid.json").read_text(encoding="utf-8"))
SRC = "Supplier data sheet, revision B, 2025, table 2"


@pytest.fixture()
def fake_cea(monkeypatch):
    monkeypatch.setattr(api, "_CEA", FakeCea)
    api.clear_cache()
    FakeSolver.calls.clear()
    yield
    api.clear_cache()


@pytest.fixture()
def no_cea(monkeypatch):
    def missing():
        raise api.ThermoError("CEA_MISSING", "NASA CEA (pip package 'cea') is not installed")
    monkeypatch.setattr(api, "_cea", missing)
    # Without CEA installed, api._CEA is None. An earlier test in the same process may have loaded
    # the real CEA (T10's motor tests solve a solid motor in-process); then propellants.module.engines()
    # asked the patched _cea for the version and the solve failed CEA_MISSING (T10 laptop round 1,
    # verify_T1 V2 and verify_T5 T1, not seen in the cloud where CEA is absent).
    monkeypatch.setattr(api, "_CEA", None)


def project(props, of, pc, eps=20.0, model="shifting"):
    p = schema.new_project("t7", created_utc="1970-01-01T00:00:00.000Z")
    comp = lambda role: [{"name": c[0], "fraction": c[1], "T_K": c[2]} for c in props.get(role, [])]   # noqa: E731
    p.modules["thermo"] = schema.ModuleData(inputs={"propellants": {"fuel": comp("fuel"), "oxidizer": comp("oxidizer")},
                                                    "of": of, "pc_Pa": pc, "eps": eps, "pe_Pa": None, "model": model,
                                                    "ambient_p_Pa": 101325.0, "options": {}})
    return p


def test_PRP_06_cea_answers_first_and_is_named(fake_cea):
    ev = sources.evaluate(LOX_RP1, 2.6, 7e6, eps=20.0)
    assert ev.kind == "cea" and ev.label == "NASA CEA 3.3.4" and ev.values["source"] == "NASA CEA 3.3.4"
    assert "source_kind" not in ev.values              # a NASA CEA result is unchanged from T5
    assert sources.source_kind(ev.values) == "cea" and ev.tried == []


def test_PRP_06_table_answers_when_cea_is_missing_and_is_named(no_cea):
    ev = sources.evaluate(LOX_RP1, 2.6, 7e6, eps=20.0, ambient_p_Pa=0.0)
    assert ev.kind == "table" and ev.method_id == sources.TABLE_METHOD
    assert ev.values["source_kind"] == "table"
    assert "Embedded table" in ev.values["source"] and "NASA CEA 3.3.4" in ev.values["source"]
    assert ev.tried and ev.tried[0].startswith("NASA CEA")
    # at a table node the stored T1 value comes back (to rounding), at the table's area ratio
    ref = next(p for c in T1["cantera_cases"] if c["id"] == "V-THERMO-10" for p in c["points"]
               if p["model"] == "shifting" and p["of"] == 2.6 and p["pc_Pa"] == 7e6)
    for q in ("Tc_K", "M_kg_mol", "gamma", "cstar_m_s", "Cf_vac", "Isp_vac_s"):
        assert ev.values[q] == pytest.approx(ref[q], rel=1e-12), q
    # what a table cannot give is null, never a made-up number
    assert ev.values["mu_Pa_s"] is None and ev.values["stations"]["chamber"]["mole_fractions"] == {}


def test_PRP_06_table_interpolation_is_close_to_cea_off_the_nodes(no_cea):
    """T1's SP-125 points were not used to build the table: an independent check of interpolation."""
    pub = next(p for p in T1["published"] if p["id"] == "V-THERMO-20")
    worst = 0.0
    for pt in pub["points"]:
        ev = sources.evaluate(LOX_RP1, pt["of"], pt["pc_Pa"], pe_Pa=pt["pe_Pa"], ambient_p_Pa=pt["pe_Pa"])
        assert ev.kind == "table"
        for q in ("Tc_K", "cstar_m_s", "Isp_amb_s"):
            worst = max(worst, abs(ev.values[q] - pt[q]) / pt[q])
    assert worst < 0.01, worst              # reported in results/T7 on the laptop; an estimate either way


def test_PRP_06_screening_answers_when_there_is_no_table_and_is_named(no_cea, tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path))
    L.upsert_custom("propellant", {"id": "Vendor X", "kind": "solid", "source": SRC,
                                   "reference_performance": {"Tc_K": 2900.0, "M_kg_mol": 0.0245, "gamma": 1.21,
                                                             "pc_Pa": 6.9e6, "source": SRC}})
    props = {"fuel": [["ref:Vendor X", 1.0, None]], "oxidizer": []}
    ev = sources.evaluate(props, 0.0, 5e6, eps=8.0)
    assert ev.kind == "screening" and ev.values["source_kind"] == "screening"
    assert "Screening estimate" in ev.values["source"] and SRC in ev.values["source"]
    assert ev.values["cstar_m_s"] == pytest.approx(ideal.cstar(2900.0, 0.0245, 1.21), rel=1e-14)
    assert ev.values["Isp_vac_s"] == pytest.approx(ideal.cf_vac(8.0, 1.21) * ev.values["cstar_m_s"] / ideal.G0, rel=1e-12)
    assert any("not modelled" in w for w in ev.warnings)
    # the same propellant never reaches CEA or a table, even when CEA is there
    assert any("reference performance only" in t for t in ev.tried)


def _of_max(name):
    from rocketstudio.core.appinfo import data_dir
    t = json.loads((data_dir() / "propellants" / "tables" / name).read_text(encoding="utf-8"))
    return max(t["axes"]["of"])


def test_PRP_06_no_source_is_an_error_that_says_what_was_tried(no_cea):
    # a pair with no embedded table (the tables cover the library pairs; T8: these tests no longer
    # assume which tables exist or how far they reach, since run_T7 replaces them with NASA CEA ones)
    with pytest.raises(sources.SourceError) as e:
        sources.evaluate({"fuel": [["CH4(L)", 1.0, 111.643]], "oxidizer": [["N2O4(L)", 1.0, 298.15]]}, 3.0, 7e6, eps=20.0)
    assert e.value.code == "NO_DATA_SOURCE"
    assert "NASA CEA" in e.value.why and "embedded table" in e.value.why and "screening" in e.value.why
    with pytest.raises(sources.SourceError):                      # outside the table's O/F range
        sources.evaluate(LOX_RP1, _of_max("lox_rp_1.json") + 1.4, 7e6, eps=20.0)


def test_PRP_06_physics_refusals_are_never_replaced_by_a_fallback(monkeypatch):
    def refuse(*a, **k):
        raise api.ThermoError("FROZEN_CONDENSED_UNSUPPORTED", "frozen flow is not available for propellants with condensed products")
    from rocketstudio import thermo
    monkeypatch.setattr(thermo, "rocket", refuse)
    with pytest.raises(api.ThermoError) as e:
        sources.evaluate(KNSB, 1.857, 3e6, eps=8.0, model="frozen_chamber")
    assert e.value.code == "FROZEN_CONDENSED_UNSUPPORTED"
    # and with CEA missing a frozen model is not answered from a shifting table
    monkeypatch.setattr(thermo, "rocket", lambda *a, **k: (_ for _ in ()).throw(api.ThermoError("CEA_MISSING", "x")))
    with pytest.raises(sources.SourceError) as e2:
        sources.evaluate(KNSB, 1.857, 3e6, eps=8.0, model="frozen_chamber")
    assert "shifting-equilibrium values only" in e2.value.why


def test_PRP_06_unresolved_ingredient_stays_an_error(no_cea):
    with pytest.raises(sources.SourceError) as e:
        sources.evaluate({"fuel": [["PMMA", 1.0, 298.15]], "oxidizer": [["O2", 1.0, 298.15]]}, 1.6, 3e6, eps=8.0)
    assert e.value.code == "INGREDIENT_UNRESOLVED"


def test_PRP_06_sources_setting_and_badges_through_the_pipeline(no_cea):
    p = project(LOX_RP1, 2.4, 5e6)
    out = pipeline.solve(p, "thermo", store=None, use_cache=False, settings={"thermo_sources": ["table", "screening"]})[-1]
    assert out.status == "solved", out.error
    r = p.results["thermo"]
    assert r.values["source_kind"] == "table" and r.values["source"].startswith("Embedded table")
    c = r.credibility[0]
    assert c.badge == cr.ESTIMATE and c.method_id == "thermo.table.interpolated" and c.validation_case is None
    assert c.input_sources["fuel RP-1"].startswith("NASA CEA database")
    assert r.provenance.settings == {"thermo_sources": ["table", "screening"]}
    assert any("embedded table used" in w for w in r.warnings)
    # a wrong tier name is refused
    p2 = project(LOX_RP1, 2.4, 5e6)
    out = pipeline.solve(p2, "thermo", store=None, use_cache=False, settings={"thermo_sources": ["web"]})[-1]
    assert out.status == "failed" and out.error["code"] == "BAD_SOURCES"


def test_PRP_06_cea_result_through_the_pipeline_is_unchanged(fake_cea):
    p = project(LOX_RP1, 2.6, 7e6)
    out = pipeline.solve(p, "thermo", store=None, use_cache=False)[-1]
    assert out.status == "solved", out.error
    r = p.results["thermo"]
    assert r.values["source"] == "NASA CEA 3.3.4" and "source_kind" not in r.values
    assert r.credibility[0].method_id == "thermo.cea.rocket.shifting" and r.credibility[0].badge == cr.VERIFIED
    assert r.provenance.engines["NASA CEA"] == "3.3.4"


def test_PRP_06_every_fallback_result_is_an_estimate(no_cea):
    n = 0
    for t in tables.tables().values():
        ofs, pcs = t["axes"]["of"], t["axes"]["pc_Pa"]
        props = {"fuel": [], "oxidizer": []}
        for part in t["propellant_key"].split(";"):
            role, rest = part.split("=")
            name, T = rest.rsplit("@", 1)
            props[role].append([name, 1.0, float(T)])
        p = project(props, 0.5 * (ofs[0] + ofs[-1]), math.sqrt(pcs[0] * pcs[-1]), eps=float(t["eps_ref"]))
        out = pipeline.solve(p, "thermo", store=None, use_cache=False)[-1]
        assert out.status == "solved", (t["pair"], out.error)
        assert p.results["thermo"].credibility[0].badge == cr.ESTIMATE
        assert p.results["thermo"].values["source_kind"] == "table"
        n += 1
    assert n >= 6


def test_ideal_relations():
    g = 1.2
    assert ideal.mach_from_area_ratio(1.0, g) == 1.0
    ma = ideal.mach_from_area_ratio(20.0, g)
    assert ideal.area_ratio(ma, g) == pytest.approx(20.0, rel=1e-12)
    assert ideal.gamma_from_cf_vac(ideal.cf_vac(20.0, 1.17), 20.0) == pytest.approx(1.17, abs=1e-10)
    nz = ideal.nozzle(g, 7e6, pe=101325.0, pa=101325.0)
    assert nz["pe_Pa"] == pytest.approx(101325.0, rel=1e-12) and nz["Cf_amb"] == pytest.approx(nz["Cf_mom"], rel=1e-14)
    # Sutton & Biblarz table values for k = 1.20: Gamma-based c* factor and optimum Cf at p1/p2 = 68.06
    assert ideal.big_gamma(1.2) == pytest.approx(0.6485, abs=2e-4)


def test_tables_are_exact_at_nodes_and_refuse_extrapolation():
    for t in tables.tables().values():
        for i, of in enumerate(t["axes"]["of"]):
            for j, pc in enumerate(t["axes"]["pc_Pa"]):
                v = tables.interpolate(t, of, pc)
                for q in tables.QUANTITIES:
                    assert v[q] == t["values"][q][i][j]
        with pytest.raises(tables.TableError):
            tables.interpolate(t, t["axes"]["of"][-1] * 1.2, t["axes"]["pc_Pa"][0])
