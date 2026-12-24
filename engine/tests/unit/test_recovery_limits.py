"""SET-09, STR-08, STR-13 (T14): the safety-check engine reads every limit from settings (PLAN 8.8 defaults, editable),
pass/warn labelled as guidance; the Rocket Designer's stability bar reads the same limit; limits are written to the project
only when set, so old files stay byte-identical (verify_T14 L1, B1)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PROJECTS = ROOT / "engine" / "tests" / "data" / "projects"

MEASURES = {"margin_cal": 1.8, "rail_exit_m_s": 19.0, "thrust_weight": 8.0, "max_mach": 0.6, "max_q_Pa": 25000.0, "main_descent_m_s": 6.0,
            "drogue_descent_m_s": 22.0, "landing_ke_J": [40.0, 60.0], "landing_parts": ["Nose and main bay", "Booster"],
            "main_deploy_m_s": 20.0, "apogee_m": 900.0, "motor_class": "H"}


def test_SET_09_defaults_are_PLAN_8_8():
    from rocketstudio.recovery import limits
    r = limits.resolve(None)
    assert (r["stability"]["min_cal"], r["stability"]["max_cal"]) == (1.0, 3.0)
    assert r["rail_exit"]["min_m_s"] == 15.0 and r["thrust_weight"]["min"] == 5.0
    assert r["max_mach"]["warn_above"] == 0.8 and r["max_mach"]["ceiling"] is None
    assert (r["main_descent"]["min_m_s"], r["main_descent"]["max_m_s"]) == (4.5, 7.6)
    assert (r["drogue_descent"]["min_m_s"], r["drogue_descent"]["max_m_s"]) == (15.0, 30.0)
    assert r["landing_ke"]["max_J"] == 102.0 and r["main_deploy_speed"]["max_m_s"] == 40.0
    assert r["altitude_ceiling"]["max_m"] is None and r["max_q"]["max_Pa"] is None
    assert all(c["enabled"] for c in r.values())


def _verdicts(measures, lim):
    from rocketstudio.recovery import safety
    return {c["id"]: c for c in safety.evaluate(measures, lim)}


FLIPS = {  # check id, field, a value that makes the check warn for MEASURES (the default or a set value passes)
    ("stability", "min_cal"): 2.0, ("stability", "max_cal"): 1.5, ("rail_exit", "min_m_s"): 20.0, ("thrust_weight", "min"): 9.0,
    ("max_mach", "warn_above"): 0.5, ("max_mach", "ceiling"): 0.55, ("max_q", "max_Pa"): 20000.0, ("main_descent", "min_m_s"): 6.5,
    ("main_descent", "max_m_s"): 5.5, ("drogue_descent", "min_m_s"): 23.0, ("drogue_descent", "max_m_s"): 21.0,
    ("landing_ke", "max_J"): 50.0, ("main_deploy_speed", "max_m_s"): 19.0, ("altitude_ceiling", "max_m"): 850.0,
    ("motor_class", "max_class"): "G",
}
PASS_SET = {("max_mach", "ceiling"): 2.0, ("max_q", "max_Pa"): 50000.0, ("altitude_ceiling", "max_m"): 2000.0, ("motor_class", "max_class"): "I"}


@pytest.mark.parametrize("key", sorted(FLIPS, key=str))
def test_SET_09_each_limit_moves_its_verdict(key):
    from rocketstudio.recovery import limits
    cid, fld = key
    base = {cid: {fld: PASS_SET[key]}} if key in PASS_SET else None
    if cid == "motor_class":
        base = {"motor_class": {"level": "L1", "max_class": PASS_SET[key]}}
    before = _verdicts(MEASURES, limits.resolve(base))[cid]
    assert before["verdict"] == "pass", before
    stored = copy.deepcopy(base or {})
    stored.setdefault(cid, {})[fld] = FLIPS[key]
    after = _verdicts(MEASURES, limits.resolve(stored))[cid]
    assert after["verdict"] == "warn", after
    assert _verdicts(MEASURES, limits.resolve(base))[cid]["verdict"] == "pass"
    # the limit shown is the one in force
    assert str(FLIPS[key]) in json.dumps(after["limit"]) or FLIPS[key] in after["limit"].values()


def test_SET_09_checks_switch_off_and_na():
    from rocketstudio.recovery import limits
    c = _verdicts(MEASURES, limits.resolve({"rail_exit": {"enabled": False}}))
    assert c["rail_exit"]["verdict"] == "off"
    c = _verdicts(dict(MEASURES, drogue_descent_m_s=None), limits.resolve(None))
    assert c["drogue_descent"]["verdict"] == "na"
    c = _verdicts(MEASURES, limits.resolve(None))
    assert c["altitude_ceiling"]["verdict"] == "na" and c["motor_class"]["verdict"] == "na"   # not set: no site ceiling, no level


def test_STR_08_guidance_label_and_every_check_present():
    from rocketstudio.recovery import limits, safety
    cs = safety.evaluate(MEASURES, limits.resolve(None))
    assert {c["id"] for c in cs} == set(limits.DEFAULTS)
    assert all(c["guidance"] == "guidance — follow your club's safety code" for c in cs)
    assert safety.GUIDANCE == "guidance — follow your club's safety code"


def test_STR_13_landing_energy_names_the_worst_part():
    from rocketstudio.recovery import limits
    c = _verdicts(dict(MEASURES, landing_ke_J=[40.0, 150.0]), limits.resolve(None))["landing_ke"]
    assert c["verdict"] == "warn" and "Booster" in c["why"]


def test_SET_09_patch_validation_and_minimal_storage():
    from rocketstudio.recovery import limits
    assert limits.merge(None, {"rail_exit": {"min_m_s": 15.0}}) is None          # equal to the default: nothing stored
    s = limits.merge(None, {"rail_exit": {"min_m_s": 20.0}})
    assert s == {"rail_exit": {"min_m_s": 20.0}}
    assert limits.merge(s, {"rail_exit": {"min_m_s": 15.0}}) is None
    for bad in ({"rail_exit": {"min_m_s": -1}}, {"nope": {"x": 1}}, {"rail_exit": {"nope": 1}}, {"rail_exit": {"min_m_s": "x"}},
                {"stability": {"min_cal": 3.5, "max_cal": 3.0}}, {"motor_class": {"max_class": "Z"}}):
        with pytest.raises(limits.LimitError):
            limits.merge(None, bad)


def test_SET_09_designer_stability_bar_reads_the_limit():
    from rocketstudio.design import edit, live
    from rocketstudio.recovery import limits
    d = edit.starter()
    r = live.compute(d, None)
    m = r["margin_cal"]
    assert r["guide"] == limits.stability_guide(limits.resolve(None))
    g = limits.stability_guide(limits.resolve({"stability": {"min_cal": m + 0.5, "max_cal": m + 2.0}}))
    r2 = live.compute(d, None, guide=g)
    assert r2["guide"] == g and r2["stability_status"] == "amber"
    g = limits.stability_guide(limits.resolve({"stability": {"min_cal": max(0.0, m - 0.5), "max_cal": m + 2.0}}))
    assert live.compute(d, None, guide=g)["stability_status"] == "green"


def test_SH_03_old_files_byte_identical_and_limits_written_only_when_set(tmp_path):
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    from rocketstudio.recovery import limits
    reg = Registry.default()
    files = sorted(PROJECTS.glob("*.rocketstudio"))
    assert len(files) >= 5
    for f in files:
        raw = f.read_bytes()
        assert project_file.dumps(project_file.loads(raw.decode("utf-8")), reg).encode("utf-8") == raw, f.name
    p = project_file.loads(files[0].read_text(encoding="utf-8"))
    before = project_file.dumps(p, reg)
    p.settings.safety = limits.merge(p.settings.safety, {"landing_ke": {"max_J": 75.0}})
    changed = project_file.dumps(p, reg)
    assert '"safety"' in changed and changed != before
    assert project_file.dumps(project_file.loads(changed), reg) == changed
    p.settings.safety = limits.merge(p.settings.safety, {"landing_ke": {"max_J": 102.0}})
    assert p.settings.safety is None and project_file.dumps(p, reg) == before
