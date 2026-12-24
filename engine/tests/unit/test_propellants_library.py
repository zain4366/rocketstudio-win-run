"""PRP-04, PRP-05, PRP-07: the bundled propellant library, the custom library file and the
performance-data-only guard. Runs without NASA CEA."""

import json
from pathlib import Path

import pytest

from rocketstudio.propellants import library as L, sources, tables

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data" / "propellants"
SRC = "Supplier data sheet, revision B, 2025, table 2"


def test_PRP_04_every_record_has_a_source():
    lib = json.loads((DATA / "library.json").read_text(encoding="utf-8"))
    n = 0
    for group in ("liquids", "hybrid_pairs", "solids"):
        assert lib[group], group
        for rec in lib[group]:
            n += 1
            assert isinstance(rec.get("source"), str) and len(rec["source"]) >= 12, rec.get("id")
    for f in ("ingredients.json", "ingredients_ext.json"):
        for rec in json.loads((DATA / f).read_text(encoding="utf-8"))["ingredients"]:
            assert rec.get("source"), rec["id"]
    for t in tables.tables().values():
        assert t["source"]
    assert n >= 21


def test_PRP_04_required_entries_present():
    lib = L.bundled()["library"]
    liquids = {r["id"] for r in lib["liquids"]}
    assert {"LOX", "RP-1", "LH2", "methane", "ethanol", "IPA", "N2O", "H2O2", "NTO", "MMH", "UDMH", "Aerozine-50"} <= liquids
    assert {r["id"] for r in lib["hybrid_pairs"]} >= {"N2O/HTPB", "N2O/paraffin", "N2O/ABS", "GOX/HTPB", "GOX/PMMA"}
    assert {r["id"] for r in lib["solids"]} >= {"KNSB", "KNDX", "KNER", "APCP generic"}


def test_PRP_04_library_reactants_resolve():
    """Every reactant of a cea=true record is a CEA database name or a known, resolved ingredient;
    unavailable records say why."""
    lib = L.bundled()["library"]
    ing = L.all_ingredients(L.empty_custom())
    for r in lib["hybrid_pairs"] + lib["solids"]:
        if not r["cea"]:
            assert r["status"] == "unavailable" and r["reason"]
            with pytest.raises(sources.SourceError) as e:
                sources.expand({"fuel": r["fuel"], "oxidizer": r["oxidizer"]}, L.empty_custom())
            assert e.value.code == "INGREDIENT_UNRESOLVED"
            continue
        ex = sources.expand({"fuel": r["fuel"], "oxidizer": r["oxidizer"]}, L.empty_custom())
        for role in ("fuel", "oxidizer"):
            for name, frac, _T in ex[role]:
                assert frac > 0
                if isinstance(name, dict):
                    assert name["formula"] and name["source"] and name["id"] in ing
    # the validated T1 definitions are the library's (same key -> VERIFIED badge and table)
    from rocketstudio.core.credibility import propellant_key
    knsb = next(r for r in lib["solids"] if r["id"] == "KNSB")
    assert propellant_key({"fuel": knsb["fuel"], "oxidizer": knsb["oxidizer"]}) == "fuel=sorbitol@298.15;oxidizer=KNO3@298.15"


def test_PRP_04_t7_ingredients_are_passed_inline_and_t1_ones_are_not():
    assert L.inline_reactant("HTPB", L.empty_custom()) is None          # thermo resolves ingredients.json itself
    d = L.inline_reactant("dextrose", L.empty_custom())
    assert d["formula"] == {"C": 6, "H": 12, "O": 6} and d["dHf_kJ_per_mol"] == -1273.3
    assert L.inline_reactant("O2(L)", L.empty_custom()) is None


def test_PRP_07_bundled_files_are_performance_data_only():
    files = [DATA / "library.json", DATA / "ingredients.json", DATA / "ingredients_ext.json", DATA / "loss_methods.json",
             *sorted((DATA / "tables").glob("*.json"))]
    for f in files:
        assert L.prp07_violations(json.loads(f.read_text(encoding="utf-8"))) == [], f.name


def test_PRP_07_guard_rejects_formulation_and_manufacturing_fields():
    assert len(L.PRP07_PROBES) >= 12
    for probe in L.PRP07_PROBES:
        v = L.prp07_violations(probe)
        assert v, f"guard accepted {probe['id']}: {sorted(probe)}"
    # the same record without the planted field is accepted
    clean = {k: v for k, v in L.PRP07_PROBES[0].items() if k != "formulation"}
    assert L.prp07_violations(clean) == []
    # nested and camel-case spellings, and fields hidden inside a data map
    assert L.prp07_violations({"propellants": [{"id": "x", "CastingNotes": "t"}]})
    assert L.prp07_violations({"constants": {"mixing_time": 3}})
    assert L.prp07_violations({"values": {"Tc_K": ["text"]}})


def test_PRP_07_custom_records_with_such_fields_are_refused(tmp_path):
    f = tmp_path / "custom.json"
    rec = {"id": "MyKN", "kind": "solid", "source": SRC, "of_default": 1.9,
           "oxidizer": [{"name": "KNO3"}], "fuel": [{"name": "sorbitol"}], "casting": "pour at ..."}
    with pytest.raises(L.LibraryError) as e:
        L.upsert_custom("propellant", rec, f)
    assert e.value.code == "PRP07" and not f.exists()
    doc = dict(L.empty_custom(), propellants=[dict(rec)])
    with pytest.raises(L.LibraryError) as e:
        L.import_custom(json.dumps(doc), f)
    assert e.value.code == "PRP07" and not f.exists()


def test_PRP_05_custom_ingredient_and_propellant_round_trip_through_a_shareable_file(tmp_path):
    mine, theirs = tmp_path / "mine.json", tmp_path / "theirs.json"
    ing = L.upsert_custom("ingredient", {"id": "xylitol", "name": "Xylitol", "phase": "solid",
                                         "formula": {"C": 5, "H": 12, "O": 5}, "dHf_kJ_per_mol": -1118.5,
                                         "density_kg_m3": 1520.0, "source": SRC}, mine)
    assert ing["T_K"] == 298.15 and ing["status"] == "verified"
    prop = L.upsert_custom("propellant", {"id": "KNXY", "kind": "solid", "of_default": 1.857, "of_range": [1.2, 2.6],
                                          "oxidizer": [{"name": "KNO3", "fraction": 1.0, "T_K": 298.15}],
                                          "fuel": [{"name": "xylitol", "fraction": 1.0, "T_K": 298.15}], "source": SRC}, mine)
    assert prop["cea"] is True
    text = mine.read_text(encoding="utf-8")
    assert json.loads(text)["schema"] == L.SCHEMA
    # someone else imports the file and gets the same records
    assert L.import_custom(text, theirs) == {"ingredients": 1, "propellants": 1}
    assert L.load_custom(theirs) == L.load_custom(mine)
    # saving again gives the same bytes; the ingredient reaches the solver inline
    L.save_custom(L.load_custom(mine), mine)
    assert mine.read_text(encoding="utf-8") == text
    custom = L.load_custom(mine)
    ex = sources.expand({"fuel": prop["fuel"], "oxidizer": prop["oxidizer"]}, custom)
    assert ex["fuel"][0][0]["id"] == "xylitol" and ex["oxidizer"][0][0] == "KNO3"
    assert L.remove_custom("propellant", "KNXY", mine) and not L.remove_custom("propellant", "KNXY", mine)


def test_PRP_05_validation_errors_name_the_field(tmp_path):
    f = tmp_path / "c.json"
    cases = [
        ("ingredient", {"id": "a", "formula": {"C": 1}, "dHf_kJ_per_mol": 1.0}, "source"),
        ("ingredient", {"id": "a", "formula": {"Xx1": 1}, "dHf_kJ_per_mol": 1.0, "source": SRC}, "formula"),
        ("ingredient", {"id": "a", "formula": {"C": 1}, "source": SRC}, "dHf_kJ_per_mol"),
        ("propellant", {"id": "p", "kind": "solid", "source": SRC}, "fuel"),
        ("propellant", {"id": "p", "kind": "gas", "fuel": [{"name": "RP-1"}], "of_default": 1, "source": SRC}, "kind"),
        ("propellant", {"id": "KNSB", "kind": "solid", "fuel": [{"name": "sorbitol"}], "oxidizer": [{"name": "KNO3"}],
                        "of_default": 1.8, "source": SRC}, "id"),
        ("propellant", {"id": "p", "kind": "solid", "reference_performance": {"Tc_K": 3000, "M_kg_mol": 0.025, "gamma": 2.5,
                                                                              "pc_Pa": 7e6, "source": SRC}, "source": SRC},
         "reference_performance.gamma"),
    ]
    for kind, rec, field in cases:
        with pytest.raises(L.LibraryError) as e:
            L.upsert_custom(kind, rec, f)
        assert e.value.field == field, (rec, e.value.as_dict())
    assert not f.exists()


def test_PRP_05_broken_custom_file_is_reported_not_dropped(tmp_path):
    f = tmp_path / "c.json"
    f.write_text("{not json", encoding="utf-8")
    with pytest.raises(L.LibraryError) as e:
        L.load_custom(f)
    assert e.value.code == "LIBRARY_UNREADABLE"
    f.write_text(json.dumps({"schema": "something/1"}), encoding="utf-8")
    with pytest.raises(L.LibraryError) as e:
        L.load_custom(f)
    assert e.value.code == "BAD_LIBRARY"
