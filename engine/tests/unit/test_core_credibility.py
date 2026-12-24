"""HLP-07 (data) and PLAN 8.13 badge logic.

PLAN 8.13: VERIFIED = the computing method has a validation case passing its tolerance and every
input is inside that case's validated range; ESTIMATE = no passing validation case (screening,
correlations); OUTSIDE VALIDATED RANGE = validated method, at least one input outside the range.
"""

import pytest

from rocketstudio.core import credibility as cr


def method(passed=True, kind="validated", cases=None):
    cases = cases if cases is not None else [cr.ValidationRef(case_id="V-X-01", reference="independent code", passed=passed,
                                       error={"q": 0.001}, tolerance={"q": 0.005},
                                       range={"of": [2.0, 3.0], "propellants": ["A|B"], "eps": [20.0, 20.0]})]
    return cr.MethodRecord(method_id="m.test", title="test method", module="thermo", kind=kind,
                           reference="RP-1311", verification=["V-X-00"], validation=cases)


def test_HLP_07_verified_inside_range():
    r = cr.evaluate(method(), {"of": 2.6, "propellants": "A|B", "eps": 20.0}, {"of": "user input"})
    assert r.badge == cr.VERIFIED and r.validation_case == "V-X-01" and not r.out_of_range
    assert r.error == {"q": 0.001} and r.tolerance == {"q": 0.005}
    assert r.input_sources == {"of": "user input"} and r.verification == ["V-X-00"]


def test_HLP_07_bounds_inclusive():
    assert cr.evaluate(method(), {"of": 3.0, "propellants": "A|B", "eps": 20.0}).badge == cr.VERIFIED


@pytest.mark.parametrize("inputs,bad", [
    ({"of": 3.5, "propellants": "A|B", "eps": 20.0}, "of"),
    ({"of": 2.5, "propellants": "C|D", "eps": 20.0}, "propellants"),
    ({"of": 2.5, "propellants": "A|B", "eps": 10.0}, "eps"),
    ({"of": 2.5, "propellants": "A|B"}, "eps"),
])
def test_HLP_07_outside_validated_range(inputs, bad):
    r = cr.evaluate(method(), inputs)
    assert r.badge == cr.OUTSIDE and r.validation_case is None
    assert any(s.startswith(bad) for s in r.out_of_range), r.out_of_range


def test_HLP_07_estimate_without_passing_case():
    assert cr.evaluate(method(passed=False), {"of": 2.5, "propellants": "A|B", "eps": 20.0}).badge == cr.ESTIMATE
    assert cr.evaluate(method(kind="estimate"), {"of": 2.5, "propellants": "A|B", "eps": 20.0}).badge == cr.ESTIMATE
    assert cr.evaluate(method(cases=[]), {"of": 2.5}).badge == cr.ESTIMATE


def test_HLP_07_second_case_can_verify():
    c1 = cr.ValidationRef(case_id="V-1", reference="r", passed=True, error={}, tolerance={},
                          range={"of": [1.0, 2.0]})
    c2 = cr.ValidationRef(case_id="V-2", reference="r", passed=True, error={}, tolerance={},
                          range={"of": [4.0, 5.0]})
    r = cr.evaluate(method(cases=[c1, c2]), {"of": 4.5})
    assert r.badge == cr.VERIFIED and r.validation_case == "V-2"


def test_HLP_07_failing_case_never_verifies():
    c1 = cr.ValidationRef(case_id="V-1", reference="r", passed=False, error={}, tolerance={},
                          range={"of": [1.0, 2.0]})
    c2 = cr.ValidationRef(case_id="V-2", reference="r", passed=True, error={}, tolerance={},
                          range={"of": [4.0, 5.0]})
    r = cr.evaluate(method(cases=[c1, c2]), {"of": 1.5})
    assert r.badge == cr.OUTSIDE


def test_HLP_07_bundled_thermo_methods():
    ms = cr.load_methods()
    sh = ms["thermo.cea.rocket.shifting"]
    assert sh.kind == "validated"
    ids = {c.case_id for c in sh.validation}
    assert {"V-THERMO-10", "V-THERMO-11", "V-THERMO-12", "V-THERMO-13", "V-THERMO-14",
            "V-THERMO-15", "V-THERMO-20", "V-THERMO-21"} <= ids
    assert all(c.passed for c in sh.validation)
    assert all(c.error and c.tolerance and c.range for c in sh.validation)
    fc = ms["thermo.cea.rocket.frozen_chamber"]
    assert "V-THERMO-15" not in {c.case_id for c in fc.validation}       # refused (FR-T1-02)
    assert ms["thermo.cea.rocket.frozen_throat"].kind == "estimate"
    lox_rp1 = cr.propellant_key({"fuel": [{"name": "RP-1", "fraction": 1.0, "T_K": 298.15}],
                                 "oxidizer": [{"name": "O2(L)", "fraction": 1.0, "T_K": 90.17}]})
    ok = {"propellants": lox_rp1, "of": 2.6, "pc_Pa": 7e6, "eps": 20.0, "species_options": "default"}
    r = cr.evaluate(sh, ok)
    assert r.badge == cr.VERIFIED and r.validation_case == "V-THERMO-10"
    assert cr.evaluate(sh, {**ok, "pc_Pa": 25e6}).badge == cr.OUTSIDE
    # The cases used CEA's default product list: restricted/inserted species or ions are a different model.
    assert cr.evaluate(sh, {**ok, "species_options": "custom"}).badge == cr.OUTSIDE


def test_HLP_07_record_round_trips_as_dict():
    r = cr.evaluate(method(), {"of": 2.6, "propellants": "A|B", "eps": 20.0})
    d = r.model_dump(mode="json")
    assert list(d) == ["method_id", "badge", "validation_case", "reference", "error", "tolerance",
                       "validated_range", "out_of_range", "verification", "input_sources"]
    assert cr.CredibilityRecord.model_validate(d) == r
