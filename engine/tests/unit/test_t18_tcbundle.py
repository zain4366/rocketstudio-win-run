"""MOT-07 (T18, owner's decision 2026-11-28; ADR-010 amendment 2, ADR-018 decision 21): the ThrustCurve.org snapshot shipped
with the app, with ThrustCurve.org's written permission. Built with the app's own downloader (fixture transport here), checked
file by file, read by the library as its own origin until the user downloads, kept as ThrustCurve data in a project, listed in
About with each file's licence class and the permission wording (e-mail addresses removed)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "packaging"))

import collect_licences  # noqa: E402
import thrustcurve_bundle as tb  # noqa: E402
from rocketstudio.api import t10  # noqa: E402
from rocketstudio.motors import thrustcurve  # noqa: E402
from rocketstudio.motors.library import BUNDLED, Library  # noqa: E402
from rocketstudio.net import Client, OnlineSettings, grant_for_button  # noqa: E402
from rocketstudio.net.fixture import FixtureTransport  # noqa: E402

PERMISSION = ("ThrustCurve.org permission, 2026-11-27: you may include the ThrustCurve.org motor database with your app.\n"
              "From: someone@example.org\n")


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    d = tmp_path_factory.mktemp("tcb")
    perm = d / "permission.txt"
    perm.write_text(PERMISSION, encoding="utf-8")
    info = tb.build(perm, d / "thrustcurve_bundle", transport=FixtureTransport(motors=24))
    return d / "thrustcurve_bundle", info


def _bundle_dir(tmp_path: Path, snap: Path) -> Path:
    b = tmp_path / "bundle_motors"
    shutil.copytree(ROOT / "data" / "motors" / "generic", b / "generic")
    shutil.copytree(snap, b / "thrustcurve")
    return b


def test_build_writes_a_checked_snapshot_without_addresses(snapshot):
    d, info = snapshot
    r = tb.check(d)
    assert r["ok"], r["problems"]
    assert info["schema"] == tb.SCHEMA and info["files"] == r["files"] > 0 and info["records"] == r["records"] >= info["files"]
    assert sum(info["licence_counts"].values()) == info["files"]
    text = (d / "PERMISSION.txt").read_text(encoding="utf-8")
    assert "@" not in text and "[address removed]" in text and "ThrustCurve.org permission" in text
    assert info["permission"]["summary"].startswith("ThrustCurve.org permission")


def test_check_finds_a_changed_file_and_an_address(snapshot, tmp_path):
    d, _ = snapshot
    c = tmp_path / "c"
    shutil.copytree(d, c)
    f = next((c / "files").rglob("*.*"))
    f.write_bytes(f.read_bytes() + b"; changed\n")
    assert any("changed" in p for p in tb.check(c)["problems"])
    shutil.rmtree(c)
    shutil.copytree(d, c)
    (c / "PERMISSION.txt").write_text(PERMISSION, encoding="utf-8")
    probs = tb.check(c)["problems"]
    assert any("PERMISSION.txt" in p for p in probs)


def test_permission_needs_wording(tmp_path):
    p = tmp_path / "p.txt"
    p.write_text("ok\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        tb.read_permission(p)


def test_library_lists_the_snapshot_until_a_download(snapshot, tmp_path):
    d, info = snapshot
    b = _bundle_dir(tmp_path, d)
    lib = Library(tmp_path / "user", bundle_dir=b)
    recs = [r for r in lib.records() if r["origin"] == BUNDLED]
    assert len(recs) == info["records"]
    assert all(r["key"].startswith("tc:") and r["licence"]["class"] in ("PD", "free", "other", "unknown") for r in recs)
    assert all("in the app" in r["labels"] and r["source"]["bundled"] and r["source"]["snapshot_utc"] == info["snapshot_utc"] for r in recs)
    q = lib.query({"origins": [BUNDLED]})
    assert q["matches"] == info["records"] and q["facets"]["origins"][BUNDLED] == info["records"]
    st = thrustcurve.status(lib)
    assert st["files"] == 0 and st["bundled"]["records"] == info["records"] and st["bundled"]["shown"] is True
    assert "@" not in str(st["bundled"]["permission"])
    k = recs[0]["key"]
    assert lib.get(k)["origin"] == BUNDLED
    # the user's own download replaces the snapshot (the fresher, complete list)
    s = OnlineSettings(tmp_path / "user")
    s.set_enabled(True)
    thrustcurve.run_download(lib, Client(grant_for_button("thrustcurve.download", s), transport=FixtureTransport(motors=10), min_gap_s=0.0))
    after = lib.records()
    assert not any(r["origin"] == BUNDLED for r in after) and any(r["origin"] == "thrustcurve" for r in after)
    assert thrustcurve.status(lib)["bundled"]["shown"] is False


def test_no_snapshot_no_bundled_origin(tmp_path):
    b = tmp_path / "bundle_motors"
    shutil.copytree(ROOT / "data" / "motors" / "generic", b / "generic")
    lib = Library(tmp_path / "user", bundle_dir=b)
    assert not any(r["origin"] == BUNDLED for r in lib.records())
    assert thrustcurve.status(lib)["bundled"] is None


def test_a_bundled_motor_is_thrustcurve_data_in_the_project(snapshot, tmp_path):
    d, _ = snapshot
    lib = Library(tmp_path / "user", bundle_dir=_bundle_dir(tmp_path, d))
    r = next(r for r in lib.records() if r["origin"] == BUNDLED)
    e = t10._embed(r)
    assert e["origin"] == "thrustcurve" and e["licence"] == r["licence"]["class"] and e["points"] == r["points"]


def test_about_lists_the_database_with_the_permission(snapshot, tmp_path):
    d, info = snapshot
    rows = collect_licences.data_rows(tmp_path / "lic", tc_bundle=d)
    row = next(r for r in rows if r["name"] == "ThrustCurve.org motor database")
    assert "written permission" in row["licence"] and row["files"] == ["data/thrustcurve/LICENSE.txt"]
    text = (tmp_path / "lic" / "data" / "thrustcurve" / "LICENSE.txt").read_text(encoding="utf-8")
    assert "ThrustCurve.org permission" in text and "@" not in text and str(info["files"]) in text
    assert all(f"{k} {v}" in text for k, v in info["licence_counts"].items())
    assert not any(r["name"] == "ThrustCurve.org motor database" for r in collect_licences.data_rows(tmp_path / "lic2", tc_bundle=tmp_path / "none"))
