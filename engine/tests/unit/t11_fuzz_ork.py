"""QA-02 / DES-13: mutated .ork inputs for the importer, and hostile files (T11).

Mutations are deterministic for a seed. Byte level: flips, truncation, inserted junk, swapped zip
bytes. XML level (re-zipped): numbers replaced by negative, huge, NaN, empty or text; elements
deleted, duplicated or renamed; attributes changed; component tags swapped; subtrees moved; points
removed. Every input must end in a design or the importer's typed error (OrkError), never another
exception, within 2 s (verify_T11 F1).
"""

from __future__ import annotations

import io
import random
import re
import zipfile
import xml.etree.ElementTree as ET

NUM = re.compile(r"^-?\d+(\.\d+)?([eE]-?\d+)?$")
BAD_NUMBERS = ["-1", "1e308", "NaN", "Infinity", "", "abc", "auto", "auto -5", "0", "-0.0", "1e-320", "99999999", "auto 1e9"]
TAGS = ["bodytube", "nosecone", "transition", "innertube", "centeringring", "bulkhead", "trapezoidfinset", "freeformfinset",
        "ellipticalfinset", "tubefinset", "parachute", "streamer", "masscomponent", "podset", "parallelstage", "stage", "launchlug",
        "railbutton", "shockcord", "engineblock", "tubecoupler", "unknownthing"]


def zip_xml(xml: bytes, extra: dict | None = None) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("rocket.ork", xml)
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    return b.getvalue()


def _xml_mutate(xml: bytes, rng: random.Random) -> bytes:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return xml
    rk = root.find("rocket")
    if rk is None:
        return xml
    els = list(rk.iter())
    for _ in range(rng.randint(1, 6)):
        e = rng.choice(els)
        k = rng.random()
        if k < 0.35 and e.text and NUM.match(e.text.strip()):
            e.text = rng.choice(BAD_NUMBERS)
        elif k < 0.45 and e.text and e.text.strip().startswith("auto"):
            e.text = rng.choice(BAD_NUMBERS)
        elif k < 0.55:
            for p in rk.iter():
                if e in list(p):
                    p.remove(e)
                    break
        elif k < 0.65:
            for p in rk.iter():
                if e in list(p):
                    p.append(e)          # duplicate reference (same element twice)
                    break
        elif k < 0.75:
            e.tag = rng.choice(TAGS)
        elif k < 0.85 and e.attrib:
            a = rng.choice(list(e.attrib))
            e.set(a, rng.choice(BAD_NUMBERS + ["top", "bottom", "nonsense", "absolute", "surface", "x" * 300]))
        elif k < 0.92:
            sub = ET.SubElement(e, rng.choice(TAGS + ["subcomponents", "length", "radius"]))
            sub.text = rng.choice(BAD_NUMBERS)
        else:
            e.text = "x" * rng.randint(0, 5000)
    try:
        return ET.tostring(root, encoding="utf-8")
    except Exception:  # noqa: BLE001 - a broken tree is kept as the original
        return xml


def mutate(data: bytes, xml: bytes, rng: random.Random) -> bytes:
    """One mutated input from an .ork file (`data`) and its XML (`xml`)."""
    k = rng.random()
    if k < 0.15:
        b = bytearray(data)
        for _ in range(rng.randint(1, 20)):
            if b:
                i = rng.randrange(len(b))
                b[i] = rng.randrange(256)
        return bytes(b)
    if k < 0.22:
        return data[: rng.randrange(max(len(data), 1))]
    if k < 0.27:
        return bytes(xml[: rng.randrange(max(len(xml), 1))])
    if k < 0.32:
        return b"\x1f\x8b" + data[2:] if rng.random() < 0.5 else data[::-1][:2000]
    return zip_xml(_xml_mutate(xml, rng))


HOSTILE_KINDS = ("entity_expansion", "external_entity", "dtd", "zip_bomb", "oversize_entry", "absolute_path", "parent_path",
                 "not_zip", "no_rocket")


def hostile(only: str | None = None) -> dict[str, bytes]:
    """Files built to attack an XML or zip reader (each must be refused with OrkError). `only` builds one."""
    out = {}
    for k in HOSTILE_KINDS:
        if only is None or k == only:
            out[k] = _BUILD[k]()
    return out


def _lol() -> bytes:
    return zip_xml(b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
                   b'<!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">]><openrocket><rocket><name>&lol3;</name></rocket></openrocket>')


def _zip(entries: dict, method=zipfile.ZIP_DEFLATED) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", method) as z:
        for k, v in entries.items():
            z.writestr(k, v)
    return b.getvalue()


_BUILD = {
    "entity_expansion": _lol,
    "external_entity": lambda: (b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
                                b'<openrocket><rocket><name>&x;</name></rocket></openrocket>'),
    "dtd": lambda: zip_xml(b'<?xml version="1.0"?><!DOCTYPE openrocket SYSTEM "http://example.invalid/x.dtd"><openrocket><rocket/></openrocket>'),
    "zip_bomb": lambda: _zip({"rocket.ork": b"<openrocket>" + b" " * 60_000_000 + b"</openrocket>"}),
    "oversize_entry": lambda: _zip({"rocket.ork": b"<openrocket><rocket>" + b"<x/>" * 13_000_000 + b"</rocket></openrocket>"},
                                   zipfile.ZIP_STORED),
    "absolute_path": lambda: _zip({"/tmp/evil.ork": b"<openrocket><rocket/></openrocket>", "/etc/also.xml": b"<x/>"}),
    "parent_path": lambda: _zip({"../../evil.ork": b"<openrocket><rocket/></openrocket>"}),
    "not_zip": lambda: b"MZ\x90\x00 this is not an ork file",
    "no_rocket": lambda: _zip({"decals/a.png": b"\x89PNG"}),
}
