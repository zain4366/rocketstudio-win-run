"""T17 design diff (UX-DF1, EXP-04): the changed inputs equal an independent comparison of the two documents; every key-result
delta is new - old; labels are readable; overlays share one time grid; the undo-checkpoint source has no results."""

from __future__ import annotations

import math

import pytest

from rocketstudio import diff as D
from t17_helpers import Box, fins_of, solve_all, starter


def _leaves(x, p=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from _leaves(v, f"{p}.{k}" if p else k)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _leaves(v, f"{p}[{i}]")
    else:
        yield p, x


@pytest.fixture(scope="module")
def two(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("t17diff")
    b = Box(tmp)
    starter(b, "diff")
    solve_all(b, solid=False)
    v1 = tmp / "v1.rocketstudio"
    b.req("POST", "/v1/project/save", {"path": str(v1)})
    f = fins_of(b)
    b.req("POST", "/v1/design/edit", {"command": {"op": "set", "ids": [f["id"]], "path": "span_m", "value": f["span_m"] + 0.02}})
    solve_all(b, solid=False)
    from rocketstudio import reports
    d = reports.run_diff(b.sc, {"a": {"path": str(v1)}, "b": {"current": True}})
    yield b, d, f
    b.stop()


def test_changed_equals_independent_comparison(two):
    _, d, f = two
    la = {f"{m}.{p}": v for m, x in (d["doc_a"]["modules"]).items() for p, v in _leaves((x or {}).get("inputs") or {})}
    lb = {f"{m}.{p}": v for m, x in (d["doc_b"]["modules"]).items() for p, v in _leaves((x or {}).get("inputs") or {})}
    want = {p for p in set(la) | set(lb) if la.get(p, D.ABSENT) != lb.get(p, D.ABSENT)}
    got = {c["path"] for c in d["changed"]}
    assert got == want and any(p.endswith("span_m") for p in got)
    span = next(c for c in d["changed"] if c["path"].endswith("span_m"))
    assert math.isclose(span["new"] - span["old"], 0.02, rel_tol=1e-9)
    assert "[" not in span["label"] and "span" in span["label"].lower()


def test_kpi_delta_is_new_minus_old(two):
    _, d, _ = two
    assert d["kpis"]
    for k in d["kpis"]:
        if k.get("old") is not None and k.get("new") is not None:
            assert math.isclose(k["delta"], k["new"] - k["old"], rel_tol=1e-12, abs_tol=1e-12), k


def test_overlays_share_a_grid(two):
    _, d, _ = two
    for o in d.get("overlays") or []:
        n = len(o["t"])
        assert n == 400 and len(o["baseline"]["values"]) == n == len(o["current"]["values"])
        assert all(b > a for a, b in zip(o["t"], o["t"][1:]))


def test_same_document_has_no_changes(two):
    _, d, _ = two
    same = D.diff(d["doc_b"], d["doc_b"])
    assert same["changed"] == [] and all((k.get("delta") in (0, 0.0, None)) for k in same["kpis"])


def test_undo_checkpoint_source(two):
    b, _, _ = two
    from rocketstudio import reports
    d = reports.run_diff(b.sc, {"a": {"undo": 1}, "b": {"current": True}})
    assert d["doc_a"]["results"] == {}
    st, r = b.req("POST", "/v1/diff", {"a": {"undo": 999}, "b": {"current": True}})
    assert st == 422


def test_saved_file_over_one_mib(two):
    """A saved project with stored Monte Carlo runs passes 1 MiB: the diff and report routes take it; other routes keep 1 MiB."""
    import json
    b, d, _ = two
    from rocketstudio.io import project_file
    doc = json.loads(project_file.dumps(project_file.loads(b.sc.session.document())))
    doc["project"]["description"] = "x" * (2 << 20)    # 2 MiB: the size of a project with many stored runs
    big = json.dumps(doc)
    st, r = b.req("POST", "/v1/diff", {"a": {"text": big, "name": "big"}, "b": {"current": True}})
    assert st == 200 and r["kpis"], (st, r)
    st, r = b.req("POST", "/v1/flycard/fields", {"card": {"notes": "x" * (2 << 20)}})
    assert st == 413
