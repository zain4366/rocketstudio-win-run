"""verify_T23 Q2: results/T23 may hold results from GitHub's Windows machines under their own labels, and none from any other GitHub machine."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import verify_T23 as V  # noqa: E402


@pytest.fixture
def tree(tmp_path):
    for rel in ("tools/run_T23.ps1", "PLAN.md", "shared/constants.json"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, tmp_path / rel)
    (tmp_path / "results" / "T23").mkdir(parents=True)
    return tmp_path


@pytest.mark.parametrize("label, ok", [("laptop", True), ("github-windows", True), ("github-windows-online", True), ("github-windows-webview2", True),
                                       ("github-actions", False), ("github-linux", False), ("github-windows-2", False)])
def test_only_the_windows_labels_are_taken(tree, label, ok):
    (tree / "results" / "T23" / "engine.json").write_text(json.dumps({"source": label}, indent=1), encoding="utf-8")
    passed, msg = V.q2(tree)
    assert passed is ok, msg
