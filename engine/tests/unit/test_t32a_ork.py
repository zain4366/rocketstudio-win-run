"""DES-13 (T32a): the .ork export. Every kind of part comes back with the same mass, CG and CP; what the format has no place for is said; the file is the one OpenRocket writes in form (its own
reading of it is measured by tools/t32a/ork.py), and a solid tube of an imported file weighs what it weighs."""

import io
import math
import uuid
import xml.etree.ElementTree as ET
import zipfile

import pytest

from t24_helpers import designs
from rocketstudio.design import live, massprops as mp, model, ork, ork_write
from rocketstudio.design.interchange import ExchangeError

STUDIES = ("every-part", "clustered", "pods", "overrides", "ogive-secant", "elliptical-fins", "freeform-fins")
LAST = "Simulations, the launch site and every result stay in the project"


def numbers(d):
    r = live.compute(model.clone(d))
    return [r["mass"]["launch_kg"], r["cg_x_m"], r["cp_x_m"], r["length_m"]]


def part(d, kind):
    return next(c for c, _ in model.walk(d["rocket"]) if c["type"] == kind)


def tree(x):
    return ET.fromstring(x["xml"])


def said(x):
    return [ln["text"] for ln in x["report"]]


@pytest.mark.parametrize("name", STUDIES)
def test_every_kind_of_part_comes_back(name):
    d, _ = designs.case(name)
    x = ork_write.write(d)
    assert numbers(x["back"]) == pytest.approx(numbers(d), rel=1e-9)
    assert LAST in said(x) and not [t for t in said(x) if "set becomes set" in t or t.startswith("?")]


def test_the_file_is_a_zip_with_one_xml_and_the_same_bytes_every_time():
    d, _ = designs.case("every-part")
    a, b = ork_write.write(d), ork_write.write(d)
    assert a["data"] == b["data"]
    z = zipfile.ZipFile(io.BytesIO(a["data"]))
    assert z.namelist() == ["rocket.ork"] and z.read("rocket.ork") == a["xml"]
    root = tree(a)
    assert root.tag == "openrocket" and root.attrib["version"] == ork_write.FORMAT_VERSION
    ids = [e.text for e in root.iter("id")]
    assert len(set(ids)) == len(ids) and all(str(uuid.UUID(i)) == i for i in ids)


def test_an_id_that_is_no_uuid_gets_one_that_stays():
    u = str(uuid.uuid4())
    assert ork_write.uid(u) == u
    assert ork_write.uid("bt-1") == ork_write.uid("bt-1") != ork_write.uid("bt-2") and uuid.UUID(ork_write.uid("bt-1"))


def test_words_that_openrocket_reads_only_alone_stand_alone():
    """OpenRocket 24.12 answers "auto 0.8" for a drag coefficient, or for a ring's radius, with "Invalid parameter encountered"; a body tube's radius and a packed radius may carry a number."""
    d, _ = designs.case("every-part")
    part(d, "centering_ring").update(outer_radius_auto=True, inner_radius_auto=True)
    part(d, "parachute").update(cd_auto=True, packed_radius_auto=True)
    root = tree(ork_write.write(d))
    ring, chute = next(root.iter("centeringring")), next(root.iter("parachute"))
    assert (ring.find("outerradius").text, ring.find("innerradius").text, chute.find("cd").text) == ("auto", "auto", "auto")
    word, number = chute.find("packedradius").text.split()
    assert word == "auto" and float(number) > 0
    for tag in ("innertube", "tubecoupler", "engineblock"):
        assert all(e.find("instancecount") is None for e in root.iter(tag))


def test_a_material_is_of_the_kind_its_part_needs():
    d, _ = designs.case("every-part")
    part(d, "parachute")["material"] = {**model.MATERIAL, "name": "Sheet", "type": "bulk", "density": 0.05}
    chute = next(tree(ork_write.write(d)).iter("parachute"))
    assert chute.find("material").attrib["type"] == "surface" and chute.find("linematerial").attrib["type"] == "line"


def test_a_packed_part_with_an_automatic_radius_keeps_its_place():
    """Its volume stays, so a new radius is a new length, and the CG of what is packed moves with it."""
    d, _ = designs.case("every-part")
    c = part(d, "parachute")
    c.update(packed_radius_auto=True, packed_radius_m=0.5 * c["packed_radius_m"], packed_length_m=0.01)
    x = ork_write.write(d)
    assert numbers(x["back"]) == pytest.approx(numbers(d), rel=1e-9)


def test_what_the_format_cannot_hold_is_written_as_the_nearest_thing_and_said():
    d, _ = designs.case("every-part")
    fins = part(d, "trapezoid_fins")
    fins.update(cross_section="bevelled", bevel_length_m=0.01)
    part(d, "parachute")["deploy"]["event"] = "accelerometer"
    x = ork_write.write(d)
    texts = " ".join(said(x))
    assert "bevelled fin" in texts and "accelerometer" in texts and "add-on" in texts
    assert numbers(x["back"])[0] == pytest.approx(numbers(d)[0], rel=1e-9)
    root = tree(x)
    assert next(root.iter("trapezoidfinset")).find("crosssection").text == "airfoil" and next(root.iter("parachute")).find("deployevent").text == "apogee"
    names = {p for ln in x["report"] for p in ln["parts"]}
    assert {fins["name"], part(d, "parachute")["name"], part(d, "add_on")["name"]} <= names


def test_a_coupler_that_repeats_is_written_one_by_one():
    d, _ = designs.case("every-part")
    c = part(d, "tube_coupler")
    c.update(instance_count=3, instance_separation_m=0.03)
    x = ork_write.write(d)
    assert numbers(x["back"]) == pytest.approx(numbers(d), rel=1e-9)
    assert len([e for e in tree(x).iter("tubecoupler") if e.find("name").text == c["name"]]) == 3 and "repeats along the body" in " ".join(said(x))


def test_a_catalogue_link_stays_behind_and_is_said():
    d, _ = designs.case("every-part")
    part(d, "body_tube")["preset"] = {"type": "BODY_TUBE", "manufacturer": "A", "part_no": "B"}
    x = ork_write.write(d)
    assert b"<preset" not in x["xml"] and any("catalogue" in t for t in said(x))


def test_an_empty_rocket_is_refused():
    d = model.normalize_design({"rocket": model.component("rocket", "Empty", children=[model.component("stage", "Stage")])})
    with pytest.raises(ExchangeError) as e:
        ork_write.write(d)
    assert e.value.code == "NO_PARTS"


@pytest.mark.parametrize("bad", ["a\x00b", "a & <b>", "ключ 火箭", "]]>", '"quoted"'])
def test_any_name_makes_a_file_that_reads(bad):
    d, _ = designs.case("overrides")
    d["rocket"]["name"] = bad
    back = ork_write.write(d)["back"]
    assert back["rocket"]["name"] == bad.replace("\x00", "")


@pytest.mark.parametrize("name", ["l2-generic-j", "knsb-dual-deploy"])
def test_the_motors_of_the_project_go_along(name):
    d, ml = designs.case(name)
    x = ork_write.write_project(d, ml)
    root = tree(x)
    motors = list(root.iter("motor"))
    assert motors and all(m.find("designation").text and float(m.find("diameter").text) > 0 and float(m.find("length").text) > 0 for m in motors)
    confs = {c.attrib["configid"] for c in root.iter("motorconfiguration")}
    assert {m.attrib["configid"] for m in motors} <= confs and sum(c.attrib.get("default") == "true" for c in root.iter("motorconfiguration")) == 1
    assert x["back"]["configurations"] and x["back"]["configurations"][0]["mounts"]
    assert any("export its .eng file" in t for t in said(x)) and not any("becomes" in t for t in said(x))


def _tube_file(thickness: str) -> bytes:
    return f"""<?xml version='1.0' encoding='utf-8'?>
<openrocket version="1.10" creator="test"><rocket><name>R</name><subcomponents><stage><name>S</name><subcomponents>
<bodytube><name>Rod</name><material type="bulk" density="1000.0">Water</material><length>0.5</length><thickness>{thickness}</thickness><radius>0.01</radius></bodytube>
</subcomponents></stage></subcomponents></rocket></openrocket>""".encode()


def test_an_imported_solid_tube_is_solid():
    """OpenRocket writes "filled" for the wall of a solid part. Read as no thickness, the part weighed nothing."""
    d = ork.import_ork(_tube_file("filled"))
    assert part(d, "body_tube")["filled"] is True
    assert mp.structure({"rocket": d["rocket"]})["body"].m == pytest.approx(1000 * math.pi * 0.01**2 * 0.5, rel=1e-12)
    wall = ork.import_ork(_tube_file("0.002"))
    assert part(wall, "body_tube")["filled"] is False
    assert mp.structure({"rocket": wall["rocket"]})["body"].m == pytest.approx(1000 * math.pi * (0.01**2 - 0.008**2) * 0.5, rel=1e-12)
    assert b"<thickness>filled</thickness>" in ork_write.write(d)["xml"]
