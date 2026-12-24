"""Which computers' results count (owner's decision 2026-12-24, ADR-020 decision 20): the laptop's, and the same measurements from a named run
on GitHub's Windows machines under their own labels. Linux, unnamed runs and every other label stay dry runs."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import measured_on as M  # noqa: E402

RUN = {"run_id": "51520944037", "os": "Windows-2025Server-10.0.26100-SP0"}
# the check scripts that T20 to T23 repeat or are, and that take GitHub's Windows results
TASKS = (6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23)


@pytest.mark.parametrize("label", sorted(M.GITHUB))
def test_the_laptop_and_a_named_windows_run_count(label):
    assert M.counts({"source": label}, label)
    assert M.counts({"source": M.GITHUB[label], "ci": dict(RUN)}, label)


@pytest.mark.parametrize("label", sorted(M.GITHUB))
def test_everything_else_stays_a_dry_run(label):
    gh = M.GITHUB[label]
    assert not M.counts({"source": gh}, label)                                                         # no run named
    assert not M.counts({"source": gh, "ci": {"os": RUN["os"]}}, label)
    assert not M.counts({"source": gh, "ci": dict(RUN, run_id="local")}, label)
    assert not M.counts({"source": gh, "ci": dict(RUN, os="Linux-6.18.5-x86_64")}, label)              # Linux never counts
    for other in ("github-actions", "cloud-dry-run", "chrome-cloud", "dev", None, "laptop "):
        assert not M.counts({"source": other, "ci": dict(RUN)}, label)
    for wrong in set(M.GITHUB) - {label}:                                                              # an engine label is not a page label
        assert not M.counts({"source": M.GITHUB[wrong], "ci": dict(RUN)}, label)
    assert not M.counts(None, label) and not M.counts([], label)


def test_github_labels_never_read_as_the_laptop():
    assert len(set(M.GITHUB.values())) == len(M.GITHUB)
    assert all(v.startswith("github-windows") and v not in M.GITHUB for v in M.GITHUB.values())


def _need(v, d, label):
    """Every script's own gate, whatever the order of its arguments."""
    if hasattr(v, "from_laptop"):
        return v.from_laptop(d, "x")[0]
    if v.__name__ in ("verify_T19", "verify_T20", "verify_T21", "verify_T22", "verify_T23"):
        return v.need(dict(d, part={"a": 1}), "part")[0] is not None
    try:
        return v.need(d, "x", label)[0]
    except TypeError:
        return False


@pytest.mark.parametrize("n", TASKS)
def test_the_check_scripts_take_both(n):
    v = importlib.import_module(f"verify_T{n}")
    label = getattr(v, "ENGINE_SOURCE", None) or getattr(v, "REQUIRED_SOURCE", None) or v.SOURCE
    call = (lambda d: v.need(d, label, "x")[0]) if n in (7, 8, 9, 10) else (lambda d: _need(v, d, label))
    gh = M.GITHUB[label]
    assert call({"source": label}) and call({"source": gh, "ci": dict(RUN)})
    assert not call({"source": gh}) and not call({"source": gh, "ci": dict(RUN, os="Linux")}) and not call({"source": "github-actions", "ci": dict(RUN)})


def test_the_golden_runs_and_t19s_label_check_take_both():
    import verify_T8 as v8
    import verify_T19 as v19
    good = {"source": "github-windows", "ci": dict(RUN), "cases": []}
    assert "measured in" not in v8.a1(good)[1] and "golden run from" not in v19.a1(good)[1]
    assert v19.t1(good, good)[0] and v19.t1({"source": "laptop"}, good)[0]
    for bad in (dict(good, ci={}), dict(good, ci=dict(RUN, os="Linux")), dict(good, source="github-actions")):
        assert "measured in" in v8.a1(bad)[1] and "golden run from" in v19.a1(bad)[1]
        assert not v19.t1(bad, good)[0] and not v19.t1(good, bad)[0]


def test_labels_are_only_written_on_a_github_windows_machine(tmp_path, monkeypatch):
    f = tmp_path / "engine.json"
    f.write_text(json.dumps({"source": "github-windows", "value": 1.25}), encoding="utf-8")
    for k in ("GITHUB_ACTIONS", "GITHUB_RUN_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(M.platform, "system", lambda: "Windows")
    assert M.github_run() is None
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_RUN_ID", "51520944037")
    monkeypatch.setattr(M.platform, "system", lambda: "Linux")
    assert M.github_run() is None
    monkeypatch.setattr(M.platform, "system", lambda: "Windows")
    monkeypatch.setattr(M.platform, "platform", lambda: RUN["os"])
    run = M.github_run()
    assert run["run_id"] == "51520944037"
    assert M.stamp([tmp_path], run) == [f]
    d = json.loads(f.read_text(encoding="utf-8"))
    assert d["value"] == 1.25 and M.counts(d, "laptop")
    assert M.stamp([tmp_path], run) == []                                                              # a named result keeps its run


def test_a_laptop_label_is_never_relabelled(tmp_path):
    f = tmp_path / "engine.json"
    f.write_text(json.dumps({"source": "laptop"}), encoding="utf-8")
    with pytest.raises(SystemExit):
        M.stamp([f], dict(RUN))
    assert json.loads(f.read_text(encoding="utf-8")) == {"source": "laptop"}


def test_the_page_launcher_says_which_computer_drove_the_app():
    s = (ROOT / "tools" / "t6" / "launch_T6.ps1").read_text(encoding="utf-8")
    assert "if ($env:GITHUB_ACTIONS -eq 'true') { 'github-windows-webview2' } else { 'webview2' }" in s
    assert "'--source', $source" in s and "'--source', 'webview2'" not in s
