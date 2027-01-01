"""T30a: the page's words, its help, and what the build needs to know about pySerial."""

from __future__ import annotations

import json
import re

import pytest

from rocketstudio.help import content
from t30a_helpers import ROOT

SHELL = ROOT / "app" / "ui" / "shell"
PAGE = "\n".join((SHELL / "js" / "pages" / f).read_text(encoding="utf-8") for f in ("bench.js", "bench_parts.js"))


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_the_page_is_in_the_flight_group_and_hidden_in_simple_mode():
    line = next(ln for ln in read("app/ui/shell/js/nav.js").splitlines() if re.search(r'id: "bench"|\bbench:', ln))
    assert "Flight Computer Bench" in line and "Start test" in line and "simple: false" in line
    assert "benchPage" in read("app/ui/shell/js/main.js")


def test_the_page_names_no_address_and_no_product():
    assert not re.search(r"https?://", PAGE) and not re.search(r"OpenRocket|RocketPy|RockSim|RASAero", PAGE)


def test_every_colour_exists():
    css = read("app/ui/shell/css/components.css")
    known = set(re.findall(r"(--[\w-]+)\s*:", read("app/ui/shell/css/tokens.css") + css))
    used = set(re.findall(r"var\((--[\w-]+)", "\n".join(ln for ln in css.splitlines() if "hb-" in ln))) | set(re.findall(r'"(--[a-z][\w-]+)"', PAGE))
    assert len(used) > 5 and not used - known


def test_every_class_of_the_page_has_a_style_or_is_shared():
    css = "\n".join(f.read_text(encoding="utf-8") for f in (SHELL / "css").glob("*.css"))
    own = set(re.findall(r"\.(hb-[a-z-]+)", PAGE))
    assert own and not {c for c in own if f".{c}" not in css}


def test_help_page_and_terms():
    p = next(q for q in json.loads(read("data/help/methods.json"))["pages"] if q["module"] == "bench")
    kinds = [b["type"] for b in p["blocks"]]
    assert "equation" in kinds and "range" in kinds and any(b.get("title") == "Left out" and len(b["items"]) >= 4 for b in p["blocks"])
    bib = content.bibliography()
    assert all(r in bib for b in p["blocks"] for r in b.get("refs", []))
    mine = [t for t in content.glossary() if re.search(r"bench|MAVLink|baud|loop-back|hardware", t["term"], re.I)]
    assert len(mine) >= 3 and all(len(t["text"]) > 40 for t in mine)


def test_its_record_is_an_estimate():
    m = next(q for q in json.loads(read("data/credibility/methods.json"))["methods"] if q["method_id"] == "flight.bench")
    assert m["kind"] == "estimate" and m["verification"] and m["notes"] and m["validation"] == []


def test_pyserial_is_pinned_licensed_and_shipped_without_its_network_parts():
    assert "\npyserial==3.5\n" in read("engine/requirements.txt")
    assert re.search(r"\| pyserial \| BSD-3-Clause \| Chris Liechti \|", read("NOTICE.md")) and re.search(r"\| pySerial .*BSD-3-Clause.*3\.5", read("docs/licences.md"))
    text, = (ROOT / "data" / "licences" / "pyserial").glob("*.txt")
    assert "Chris Liechti" in text.read_text(encoding="utf-8") and "Redistributions in binary form" in text.read_text(encoding="utf-8")
    spec = read("app/sidecar/rocketstudio-sidecar.spec")
    unused = re.search(r"_SERIAL_UNUSED = \((.*?)\)", spec).group(1)
    assert "serial.urlhandler" in unused and "serial.rfc2217" in unused and "*_SERIAL_UNUSED" in spec.split("excludes=")[1]
    assert "bench/pyserial" in read("tools/packaging/probe_imports.py")


@pytest.mark.parametrize("word", ["Take every igniter", "loop-back", "HIL_SENSOR", "{t_ms}", "CRC-16/CCITT-FALSE", "no network connection"])
def test_the_format_document_says(word):
    assert word in read("docs/flight_computer_bench.md")
