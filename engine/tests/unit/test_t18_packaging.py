"""T18 installer and bundle: the runtime-import scan and the spec's stop, the NSIS post-install warm-up, --warmup itself, simplekml
as replaceable source, the licence collection (standard texts, UI packages, fonts, data, the source offer when simplekml is there)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "packaging"))

import runtime_imports  # noqa: E402


def test_runtime_imports_scan_and_check():
    got = runtime_imports.scan(ROOT)
    assert {"numpy", "scipy", "rocketpy", "reportlab", "pydantic", "matplotlib"} <= set(got)
    r = runtime_imports.check(["numpy.core", "scipy"], ROOT)
    assert r["checked"] and "reportlab" in r["missing"] and "numpy" not in r["missing"]


def test_spec_stops_on_missing_runtime_import_and_ships_simplekml_as_source():
    spec = (ROOT / "app" / "sidecar" / "rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    assert "runtime_imports.check(probe[\"modules\"])" in spec
    assert re.search(r"raise SystemExit\([^)]*runtime", spec)
    assert re.search(r"module_collection_mode\s*=\s*\{\s*\"simplekml\"\s*:\s*\"py\"\s*\}", spec)
    assert '(ROOT / "validation" / "cases").glob("*/case.yaml")' in spec


def test_nsis_hook_runs_warmup_in_the_app_data_folder():
    conf = json.loads((ROOT / "app" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    hook = conf["bundle"]["windows"]["nsis"]["installerHooks"]
    t = (ROOT / "app" / "src-tauri" / hook).read_text(encoding="utf-8")
    m = re.search(r"!macro NSIS_HOOK_POSTINSTALL(.*?)!macroend", t, re.S)
    assert m and "--warmup install" in m.group(1) and conf["identifier"] in m.group(1) and "sidecar\\rocketstudio-sidecar.exe" in m.group(1)


def test_warmup_writes_its_record(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"), MPLCONFIGDIR=str(tmp_path / "mpl"), MPLBACKEND="Agg")
    p = subprocess.run([sys.executable, "-m", "rocketstudio.api", "--warmup", "manual", "--log-dir", str(tmp_path / "logs")],
                       capture_output=True, text=True, env=env, cwd=str(tmp_path), timeout=600)
    assert p.returncode == 0, p.stderr[-2000:]
    w = json.loads((tmp_path / "logs" / "warmup.json").read_text(encoding="utf-8"))
    assert w["ran_at"] == "manual" and w["seconds"] > 0 and w["font_cache_files"] and "numpy" in w["imports"]


def test_collect_licences_writes_every_kind(tmp_path):
    probe = tmp_path / "probe.json"
    probe.write_text(json.dumps({"modules": ["numpy", "pydantic", "simplekml"]}), encoding="utf-8")
    out = tmp_path / "licenses"
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "packaging" / "collect_licences.py"), str(probe), str(out), str(tmp_path / "s.json")],
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    idx = json.loads((out / "licences_index.json").read_text(encoding="utf-8"))
    kinds = {e["kind"] for e in idx["entries"]}
    assert {"python", "ui", "font", "data"} <= kinds
    assert (out / "standard" / "GPL-3.0.txt").is_file() and (out / "standard" / "LGPL-3.0.txt").is_file()
    names = {e["name"] for e in idx["entries"]}
    assert {"numpy", "KaTeX", "Inter", "JetBrains Mono", "openrocket-database"} <= names
    sk = next((e for e in idx["entries"] if e["name"].lower() == "simplekml"), None)
    from importlib import metadata
    try:
        metadata.distribution("simplekml")
        has_dist = True
    except metadata.PackageNotFoundError:
        has_dist = False
    assert (sk is not None) == has_dist
    if sk is not None:
        assert "1.3" in sk["source_offer"] and sk["source_dir"] and any((out / sk["source_dir"]).rglob("*.py"))
