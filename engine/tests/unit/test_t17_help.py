"""T17 offline help (HLP-01, HLP-02, HLP-05, HLP-07, UX-HE1): methods pages cite references in the bibliography; the glossary has
the required terms; every KPI's Show calculation has a formula, references and its inputs; the About page discloses the network
exceptions exactly as docs/offline.md; KaTeX is vendored with SHA-256 pins and its licence."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from rocketstudio.help import calc as C
from rocketstudio.help import content

ROOT = Path(__file__).resolve().parents[3]


def _refs(x):
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "refs":
                yield from v
            else:
                yield from _refs(v)
    elif isinstance(x, list):
        for v in x:
            yield from _refs(v)


def test_methods_pages_cite_known_references():
    bib = content.bibliography()
    pages = content.methods_pages()
    assert len(pages) >= 9
    for p in pages:
        refs = list(_refs(p))
        assert refs and all(r in bib for r in refs), (p["module"], refs)
        assert any(b.get("type") == "equation" and b.get("tex") for b in p["blocks"]), p["module"]
    for r in bib.values():
        assert r["source"].strip() and r["section"].strip()


def test_glossary_terms():
    g = content.glossary()
    names = " ".join((x["term"] + " " + x["name"]).lower() for x in g)
    assert len(g) >= 25
    for t in ("stability", "pressure", "impulse", "apogee", "rail"):
        assert t in names, t
    assert all(x["text"].strip() for x in g)
    bib = content.bibliography()
    assert all(r in bib for x in g for r in x.get("refs") or [])


def test_every_calc_entry_complete():
    bib = content.bibliography()
    assert len(C.CALCS) >= 40
    for cid, e in C.CALCS.items():
        assert e["tex"].strip() and e["title"].strip(), cid
        assert e["refs"] and all(r in bib for r in e["refs"]), cid


def _norm(s):
    return " ".join(str(s).split())


def test_about_matches_offline_md():
    about = content.about()
    md = (ROOT / "docs" / "offline.md").read_text(encoding="utf-8")
    exc = json.loads((ROOT / "shared" / "offline_exceptions.json").read_text(encoding="utf-8"))["exceptions"]
    shown = {e["id"]: e for e in about["network_exceptions"]}
    assert "EX-01" in shown
    for e in exc:
        a = shown[e["id"]]
        row = next(ln for ln in md.splitlines() if ln.startswith(f"| {e['id']} |"))
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        assert [_norm(a["what"]), _norm(a["why"]), _norm(a["decided"])] == [_norm(c) for c in cells[1:4]], e["id"]


def test_katex_pinned_and_licensed():
    shell = ROOT / "app" / "ui" / "shell"
    man = json.loads((shell / "vendor" / "manifest.json").read_text(encoding="utf-8"))
    pk = next(p for p in man["packages"] if p["name"] == "KaTeX")
    assert pk["version"] == "0.19.1" and pk["licence"] == "MIT" and (shell / pk["licence_file"]).is_file()
    for f in pk["files"]:
        data = (shell / f["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == f["sha256"] and len(data) == f["bytes"], f["path"]
    for f in (shell / "vendor" / "katex").rglob("*.css"):
        assert not re.search(r"https?://", f.read_text(encoding="utf-8")), f


def test_calc_from_the_solved_result(tmp_path):
    from t17_helpers import Box, solve_all, starter
    b = Box(tmp_path)
    try:
        starter(b, "calc")
        solve_all(b, solid=False)
        ap = b.sc.session.status()  # noqa: F841 - solved
        r = C.calc(b.sc, "fl-kpi-apogee", None, "altitude", {})
        st, s = b.req("GET", "/v1/flight/state")
        assert r["source"] == "the solved result" and r["references"] and r["formula"]
        assert abs(r["result"]["value"] - s["result"]["summary"]["apogee_agl_m"]) < 1e-9
        st, x = b.req("POST", "/v1/help/calc", {"id": "no-such-kpi"})
        assert st in (404, 422)
    finally:
        b.stop()
