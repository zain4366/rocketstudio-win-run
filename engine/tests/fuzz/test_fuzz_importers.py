"""QA-02: the motor-file importers never crash or hang on malformed input (short run; the
laptop run in tools/run_T8.py feeds >= 2000 inputs per importer)."""

import pytest

import fuzz_importers as fz


@pytest.mark.parametrize("kind", ["eng", "ric", "dxf"])
def test_importer_fuzz(kind):
    r = fz.run(kind, 300, seed=1)
    assert r["other_exceptions"] == 0, r["example"]
    assert r["timeouts"] == 0, r["slowest_s"]
    assert r["typed_errors"] > 0 and r["typed_errors"] + r["accepted"] == 300


def test_yaml_tags_are_refused_without_side_effects():
    r = fz.yaml_tag_probes()
    assert r["refused"] == r["probes"] >= 5, r
    assert r["side_effects"] == 0
