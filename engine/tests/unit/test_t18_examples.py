"""T18 SH-09 v0.1 examples: the index, the files (inputs only, our own motors, the validated flight cited), the values a golden holds."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "t18"))

from rocketstudio import examples  # noqa: E402
from rocketstudio.io import project_file  # noqa: E402

IDS = {"knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo"}


def test_index_lists_the_five_examples():
    # T20 adds the hybrid examples (verify_T20 S1), T23 the three-stage one (verify_T23 X2), T27 the liquid engines (verify_T27 E1)
    xs = [x for x in examples.listing() if not x["id"].startswith(("hybrid-", "liquid-")) and x["id"] != "three-stage-model"]
    assert {x["id"] for x in xs} == IDS
    for x in xs:
        assert x["title"] and x["description"] and x["difficulty"] in ("beginner", "intermediate", "advanced")
        assert x["level"] in ("L1", "L2", "L3") and x["tutorial"]


def test_every_example_opens_with_inputs_only_and_round_trips():
    for eid in IDS:
        name, text = examples.text_of(eid)
        p = project_file.loads(text)
        doc = json.loads(text)
        assert not doc.get("results"), eid
        assert project_file.dumps(p) == text, eid                     # byte-identical save (PLAN 8.12)
        assert "motor_library" in doc["modules"] and "design" in doc["modules"] and "flight" in doc["modules"]


def test_motors_are_ours_except_the_cited_validated_flight():
    ix = {x["id"]: x for x in examples.index()["examples"]}
    for eid in IDS:
        _, text = examples.text_of(eid)
        ml = json.loads(text)["modules"]["motor_library"]["inputs"]
        keys = [m["motor"] for c in ml["configurations"] for s in c["stages"] for m in s["mounts"]]
        if eid == "rocketpy-valetudo":
            assert ix[eid]["third_party"] and all(t["licence"].startswith("MIT") for t in ix[eid]["third_party"])
        else:
            assert keys and all(k.startswith(("generic:", "project:solid")) for k in keys), (eid, keys)
            assert not ix[eid]["third_party"]
    _, knsb = examples.text_of("knsb-dual-deploy")
    assert json.loads(knsb)["modules"]["solid"]["inputs"]["propellant"]["name"] == "KNSB"


def test_values_keep_scalars_and_drop_timings_and_series():
    doc = {"modules": {"flight": {}, "design": {}}, "results": {
        "flight": {"status": "solved", "values": {"run_s": 3.2, "summary": {"apogee_agl_m": 812.5, "t": [0.0, 1.0]}, "network": {"attempts": 0},
                                                  "label": "x", "ok": True}},
        "design": {"status": "stale", "values": {"mass_kg": 1.0}}}}
    v = examples.values(doc)
    assert v == {"flight.summary.apogee_agl_m": 812.5}
    assert examples.states(doc) == {"design": "stale", "flight": "solved"}


def test_unknown_example_is_refused():
    try:
        examples.text_of("nope")
    except KeyError:
        return
    raise AssertionError("an unknown example opened")


def test_sources_lists_source_kind_of_solved_modules():
    """examples.sources: every source_kind text of the solved modules (what a golden records next to its values)."""
    doc = {"results": {
        "solid": {"status": "solved", "values": {"thermo": {"source_kind": "cea", "Tc_K": 1600.0}, "nominal": {"x": 1.0}}},
        "flight": {"status": "solved", "values": {"summary": {"apogee_m": 800.0}}},
        "nozzle": {"status": "stale", "values": {"thermo": {"source_kind": "table"}}}}}
    assert examples.sources(doc) == {"solid.thermo.source_kind": "cea"}
    assert examples.sources(json.dumps(doc)) == {"solid.thermo.source_kind": "cea"}
    assert "solid.thermo.source_kind" not in examples.values(doc)
