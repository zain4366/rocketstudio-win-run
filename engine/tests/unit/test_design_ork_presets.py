"""T11: DES-13 .ork import (our own test files written here, not OpenRocket's examples), QA-02 hostile
inputs and fuzz sample, RQ12 unsupported-field warnings; DES-06/CERT-06 presets; DES-04 materials."""

from __future__ import annotations

import gzip
import json
import math
import os
import random
import sys
import time
from pathlib import Path

import pytest

from rocketstudio.design import massprops, ork, presets

sys.path.insert(0, str(Path(__file__).resolve().parent))
import t11_fuzz_ork as fuzz_ork  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]

XML = """<?xml version='1.0' encoding='utf-8'?>
<openrocket version="1.10" creator="test writer">
  <rocket>
    <name>Test rocket</name><id>r1</id><designer>me</designer>
    <motorconfiguration configid="c1" default="true"><stage number="0" active="true"/></motorconfiguration>
    <motorconfiguration configid="c2"><stage number="0" active="true"/></motorconfiguration>
    <referencetype>maximum</referencetype>
    <subcomponents><stage><name>Sustainer</name><id>s1</id><subcomponents>
      <nosecone><name>Nose</name><id>n1</id><finish>smooth</finish>
        <material type="bulk" density="1050.0" group="Plastics">Polystyrene</material>
        <length>0.1</length><thickness>0.002</thickness><shape>ogive</shape><shapeparameter>1.0</shapeparameter>
        <aftradius>auto 0.0125</aftradius><aftshoulderradius>0.0115</aftshoulderradius><aftshoulderlength>0.02</aftshoulderlength>
        <aftshoulderthickness>0.002</aftshoulderthickness><aftshouldercapped>true</aftshouldercapped><isflipped>false</isflipped>
      </nosecone>
      <bodytube><name>Body</name><id>b1</id><material type="bulk" density="680.0">Cardboard</material>
        <length>0.3</length><thickness>0.0005</thickness><radius>auto 0.0125</radius>
        <overridemass>0.05</overridemass><overridesubcomponentsmass>false</overridesubcomponentsmass>
        <subcomponents>
          <parachute><name>Chute</name><id>p1</id><axialoffset method="top">0.03</axialoffset><position type="top">0.03</position>
            <packedlength>0.04</packedlength><packedradius>0.009</packedradius><cd>auto</cd>
            <material type="surface" density="0.067">Ripstop nylon</material><deployevent>apogee</deployevent>
            <deployaltitude>200</deployaltitude><deploydelay>1.5</deploydelay><diameter>0.3</diameter><linecount>6</linecount>
            <linelength>0.3</linelength><linematerial type="line" density="0.0018">Elastic cord</linematerial>
            <spillholediameter>0.05</spillholediameter>
            <deploymentconfiguration configid="c2"><deployevent>altitude</deployevent><deployaltitude>150</deployaltitude>
              <deploydelay>0</deploydelay></deploymentconfiguration>
          </parachute>
          <innertube><name>MMT</name><id>m1</id><axialoffset method="bottom">0.005</axialoffset>
            <material type="bulk" density="680.0">Cardboard</material><length>0.075</length><outerradius>0.0095</outerradius>
            <thickness>0.0005</thickness><clusterconfiguration>single</clusterconfiguration><clusterscale>1</clusterscale>
            <clusterrotation>0</clusterrotation><radialposition>0</radialposition><radialdirection>0</radialdirection>
            <motormount><ignitionevent>automatic</ignitionevent><ignitiondelay>0</ignitiondelay><overhang>0.003</overhang>
              <motor configid="c1"><type>single</type><manufacturer>Estes</manufacturer><digest>abc</digest>
                <designation>C6</designation><diameter>0.018</diameter><length>0.07</length><delay>5</delay></motor>
              <motor configid="c2"><type>single</type><manufacturer>Estes</manufacturer><digest>def</digest>
                <designation>B6</designation><diameter>0.018</diameter><length>0.07</length><delay>none</delay></motor>
            </motormount>
          </innertube>
          <centeringring><name>Ring</name><id>cr1</id><axialoffset method="bottom">0</axialoffset>
            <material type="bulk" density="680.0">Cardboard</material><length>0.002</length>
            <outerradius>auto</outerradius><innerradius>auto</innerradius></centeringring>
          <trapezoidfinset><name>Fins</name><id>f1</id><instancecount>3</instancecount><fincount>3</fincount>
            <radiusoffset method="surface">0</radiusoffset><angleoffset method="relative">0</angleoffset><rotation>0</rotation>
            <axialoffset method="bottom">0</axialoffset><material type="bulk" density="680.0">Cardboard</material>
            <thickness>0.002</thickness><crosssection>rounded</crosssection><cant>1.5</cant><filletradius>0</filletradius>
            <filletmaterial type="bulk" density="680.0">Cardboard</filletmaterial><rootchord>0.05</rootchord><tipchord>0.03</tipchord>
            <sweeplength>0.02</sweeplength><height>0.03</height><tabheight>0.005</tabheight><tablength>0.03</tablength>
            <tabposition relativeto="center">0</tabposition>
            <appearance><paint red="1" green="2" blue="3" alpha="255"/></appearance>
          </trapezoidfinset>
        </subcomponents></bodytube>
    </subcomponents></stage></subcomponents>
  </rocket>
  <simulations/>
</openrocket>
"""


def ork_bytes(xml: str = XML) -> bytes:
    return fuzz_ork.zip_xml(xml.encode("utf-8"), {"decals/x.png": b"\x89PNG"})


def test_DES_13_import_geometry_materials_overrides_motors_recovery():
    d = ork.import_ork(ork_bytes(), "test.ork")
    flat = {c["name"]: c for c, _ in ork.model.walk(d["rocket"])}
    assert flat["Nose"]["shape"] == "ogive" and flat["Nose"]["aft_radius_auto"] and flat["Nose"]["aft_shoulder"]["capped"]
    assert flat["Body"]["outer_radius_m"] == 0.0125 and flat["Body"]["overrides"]["mass_kg"] == 0.05
    assert flat["Fins"]["cant_rad"] == pytest.approx(math.radians(1.5)) and flat["Fins"]["cross_section"] == "rounded"
    assert flat["Fins"]["appearance"] == {"color": "#010203", "opacity": 1.0} and flat["Body"]["appearance"]["color"] == ""
    assert flat["Fins"]["tab"]["position"]["method"] == "middle" and flat["Fins"]["tab"]["height"] == 0.005
    assert flat["Chute"]["material"] == {"name": "Ripstop nylon", "type": "surface", "density": 0.067, "source": "imported from .ork"}
    assert flat["Chute"]["deploy"] == {"event": "apogee", "altitude_m": 200.0, "delay_s": 1.5}
    assert flat["Chute"]["deploy_by_config"]["c2"]["event"] == "altitude"
    mm = flat["MMT"]["motor_mount"]
    assert mm["overhang_m"] == 0.003 and mm["motors"]["c1"]["designation"] == "C6" and mm["motors"]["c2"]["delay"] == "plugged"
    assert [c["id"] for c in d["configurations"]] == ["c1", "c2"] and d["configurations"][0]["default"]
    assert d["configurations"][0]["mounts"]["m1"]["designation"] == "C6"
    assert d["counts"] == {"geometry": 6, "materials": 6, "overrides": 1, "motor_configs": 2, "recovery": 1}
    assert d["source"]["kind"] == "ork" and len(d["source"]["sha256"]) == 64
    r = massprops.compute(d)
    assert r["structure"]["mass_kg"] > 0.05


def test_RQ12_unsupported_field_warned_by_name_and_component():
    d = ork.import_ork(ork_bytes(), "test.ork")
    assert any("spillholediameter" in w and "'Chute'" in w for w in d["warnings"])
    assert not any("appearance" in w for w in d["warnings"])
    d2 = ork.import_ork(ork_bytes(XML.replace("<cant>1.5</cant>", "<cant>1.5</cant><wobble>3</wobble>")), "t")
    assert any("'wobble'" in w and "'Fins'" in w for w in d2["warnings"])


def test_DES_13_unresolved_and_resolved_motors():
    d = ork.import_ork(ork_bytes(), "t")
    assert d["unresolved_motors"] == ["Estes B6", "Estes C6"]
    assert any("Estes C6" in w and "not in your motor library" in w for w in d["warnings"])
    d = ork.import_ork(ork_bytes(), "t", lookup=lambda mf, des: {"key": f"user:{des}"} if des == "C6" else None)
    assert d["unresolved_motors"] == ["Estes B6"]
    assert d["configurations"][0]["mounts"]["m1"]["library_key"] == "user:C6"


def test_DES_13_gzip_and_plain_xml():
    for data in (gzip.compress(XML.encode()), XML.encode()):
        d = ork.import_ork(data, "old.ork")
        assert d["rocket"]["name"] == "Test rocket"


@pytest.mark.parametrize("kind", fuzz_ork.HOSTILE_KINDS)
def test_QA_02_hostile_inputs_refused(kind, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data = fuzz_ork.hostile(kind)[kind]
    with pytest.raises(ork.OrkError):
        ork.import_ork(data, kind)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("xml,code", [("<x/>", "ORK_NOT_ORK"), ("<openrocket/>", "ORK_NO_ROCKET"),
                                      ("<openrocket><rocket><name>x</name></rocket></openrocket>", "ORK_NO_STAGE"),
                                      ("<openrocket><rocket", "ORK_BAD_XML")])
def test_DES_13_typed_errors(xml, code):
    with pytest.raises(ork.OrkError) as e:
        ork.import_ork(xml.encode(), "x")
    assert e.value.code == code


def test_QA_02_fuzz_sample_no_crash():
    rng = random.Random(5)
    data, xml = ork_bytes(), XML.encode()
    for _ in range(150):
        inp = fuzz_ork.mutate(data, xml, rng)
        t = time.perf_counter()
        try:
            d = ork.import_ork(inp, "f")
            r = massprops.compute(d)
            assert math.isfinite(r["structure"]["mass_kg"])
        except ork.OrkError:
            pass
        assert time.perf_counter() - t < 2.0


def test_QA_02_hostile_kinds_listed():
    assert tuple(fuzz_ork._BUILD) == fuzz_ork.HOSTILE_KINDS


def test_RQ12_coverage_table_statuses():
    t = ork.coverage_table()
    assert t["trapezoidfinset/cant"]["status"] == "used" and t["parachute/spillholediameter"]["status"] == "unsupported"
    assert all(v["status"] in ("used", "read-only", "ignored", "unsupported") for v in t.values())
    assert ork.status("bodytube", "appearance/paint@red")[0] == "read-only"           # T24: the views' colour
    assert ork.status("bodytube", "appearance/decal@name")[0] == "ignored"
    assert ork.status("bodytube", "mystery")[0] == "unsupported"


# ------------------------------------------------------------------------------------------- presets

USER_ORC = """<?xml version='1.0' encoding='UTF-8'?>
<OpenRocketComponent><Version>0.1</Version><Materials>
<Material UnitsOfMeasure="kg/m3"><Name>Test fibre</Name><Density>1111</Density><Type>BULK</Type></Material></Materials>
<Components><BodyTube><Manufacturer>{mf}</Manufacturer><PartNumber>{pn}</PartNumber><Description>USER COPY</Description>
<Material Type="BULK">Test fibre</Material><InsideDiameter Unit="in">1.0</InsideDiameter><OutsideDiameter Unit="mm">27</OutsideDiameter>
<Length Unit="cm">30</Length><Mass Unit="oz">1.0</Mass></BodyTube></Components></OpenRocketComponent>
"""


def test_CERT_06_bundled_presets_parse():
    P = presets.Presets()
    assert P.parse_errors == [] and P.counts["bundled"] > 3000
    assert all(r["manufacturer"] and r["part_no"] and r["type"] for r in P.records)
    hit = P.search("BT-20", "body_tube")
    assert hit and all("bt-20" in (h["part_no"] + h["description"]).lower() for h in hit)


def test_CERT_06_user_folder_newer_wins_both_ways(tmp_path):
    P = presets.Presets()
    tgt = P.search(type_="body_tube")[0]
    f = tmp_path / "mine.orc"
    f.write_text(USER_ORC.format(mf=tgt["manufacturer"], pn=tgt["part_no"]), encoding="utf-8")
    os.utime(f, (time.time(), time.time()))
    u = presets.Presets(user_dirs=[tmp_path])
    r = next(x for x in u.records if x["part_no"] == tgt["part_no"] and x["type"] == "body_tube")
    assert r["description"] == "USER COPY" and r["material"]["density"] == 1111.0
    assert r["inner_diameter_m"] == pytest.approx(0.0254) and r["outer_diameter_m"] == pytest.approx(0.027)
    assert r["length_m"] == pytest.approx(0.30) and r["mass_kg"] == pytest.approx(0.028349523125)
    old = time.mktime((2000, 1, 1, 0, 0, 0, 0, 0, -1))
    os.utime(f, (old, old))
    u = presets.Presets(user_dirs=[tmp_path])
    r = next(x for x in u.records if x["part_no"] == tgt["part_no"] and x["type"] == "body_tube")
    assert r["description"] == tgt["description"]


def test_CERT_06_malformed_user_file_skipped(tmp_path):
    (tmp_path / "bad.orc").write_text("<OpenRocketComponent><Components>", encoding="utf-8")
    (tmp_path / "dtd.orc").write_text("<!DOCTYPE x [<!ENTITY a 'b'>]><OpenRocketComponent/>", encoding="utf-8")
    u = presets.Presets(bundled=None, user_dirs=[tmp_path])
    assert len(u.warnings) == 2 and u.records == []


def test_DES_06_preset_to_component():
    from rocketstudio.design import model
    P = presets.Presets()
    nc = next(r for r in P.records if r["type"] == "nose_cone" and r.get("shoulder_diameter_m"))
    c = model.normalize(presets.to_component(nc))
    assert c["aft_radius_m"] == pytest.approx(nc["outer_diameter_m"] / 2) and c["preset"]["part_no"] == nc["part_no"]
    bt = model.normalize(presets.to_component(P.search(type_="body_tube")[0]))
    assert bt["thickness_m"] > 0


def test_DES_04_materials_file():
    d = json.loads((ROOT / "data" / "materials.json").read_text(encoding="utf-8"))
    recs = d["records"]
    assert len(recs) >= 30 and {r["type"] for r in recs} == {"bulk", "surface", "line"}
    assert all(r["density"] > 0 and r["source"] for r in recs)
    assert next(r for r in recs if r["name"] == "Cardboard")["density"] == 680.0
