"""T32: the engine's own notes without the plan's numbers (help/words.py), and the page's copy of the same rules (js/dom.js plainWords)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from rocketstudio.help import validation
from rocketstudio.help.words import FEATURE, plain, plain_values

ROOT = Path(__file__).resolve().parents[3]
PAIRS = (("Equations of the ascent (PLAN 8.7)", "Equations of the ascent"), ("safety checks (STR-05, STR-09) and more", "safety checks and more"),
         ("(AER-09: on the High angle tab only)", "(on the High angle tab only)"), ("RocketPy (pinned 1.13.0, ADR-006)", "RocketPy (pinned 1.13.0)"),
         ("the T12 sample fin at Mach 2", "the sample fin at Mach 2"), ("Tolerance 0.5 % (T8 prompt: impulse = Isp m g)", "Tolerance 0.5 % (impulse = Isp m g)"),
         ("a venv (Cantera), output results/T1/cantera_ref.json. Independent", "a venv (Cantera). Independent"), ("PLAN v1.1.2, checked", "checked"), ("16 x 10 grid computed by tools/t7/make_tables.py --cea; includes the T1 nodes of V-THERMO-15", "16 x 10 grid; includes the nodes of V-THERMO-15"),
         ("measured against T11's OpenRocket reference", "measured against the OpenRocket reference"),
         ("The tank empties at 4.8 s, 17 % high (FR-T19-02).", "The tank empties at 4.8 s, 17 % high (FR-T19-02)."), ("a T10 torx screw in an AT-12 case", "a T10 torx screw in an AT-12 case"),
         ("NACA TM 1299, Table 3 (Mach 0.8)", "NACA TM 1299, Table 3 (Mach 0.8)"), ("4130 steel, 6061-T6 tube, E-12 motor (AL-20)", "4130 steel, 6061-T6 tube, E-12 motor (AL-20)"))


@pytest.mark.parametrize("before, after", PAIRS)
def test_a_note_keeps_its_words_and_loses_the_number(before, after):
    assert plain(before) == after and plain(after) == after


def test_nested_values_keep_their_keys_and_numbers():
    assert plain_values({"PLAN 8.7": ["drag (AER-09)", 3.5, None, ("x (T7)", True)]}) == {"PLAN 8.7": ["drag", 3.5, None, ["x", True]]}


def test_the_page_has_the_same_rules():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node on this machine; the page run compares the same pairs")
    src = (ROOT / "app/ui/shell/js/dom.js").read_text(encoding="utf-8")
    part = src[src.index("const PLAN_NO"):src.index("/** The engine's reasons")].replace("export ", "")
    got = subprocess.run([node, "-e", part + f"\nconsole.log(JSON.stringify({json.dumps([a for a, _ in PAIRS])}.map(plainWords)))"], capture_output=True, text=True, timeout=30)
    assert json.loads(got.stdout) == [b for _, b in PAIRS], got.stderr[-400:]


def test_the_validation_page_says_no_task_or_paragraph_number():
    number = re.compile(rf"\b(?<!V-)(?:{FEATURE}|ADR-\d{{3}}|PLAN \d|UX-[A-Z]+\d+|T\d{{1,2}}(?: check| item| prompt))\b")
    for r in validation.rows():
        for k in ("title", "source", "quantity", "reference", "ours", "note", "error_text", "tolerance_text"):
            assert not number.search(str(r.get(k) or "")), (r["key"], k, r.get(k))


def test_every_case_has_a_value_an_error_and_no_place_holder():
    rows = validation.rows()
    assert not [r["key"] for r in rows if r["status"] == "not measured" or "?" in r["quantity"] or r["error_text"] in ("", "—")]
    assert not [r["key"] for r in rows if r["status"] == "fail"]
    assert validation.page()["known_failures"] == ["FR-T20-01"]                  # T32a closed FR-T15-01 and FR-T19-02
    assert all(r["source"] and not r["source"].startswith(("Citation", "Source")) for r in rows)
