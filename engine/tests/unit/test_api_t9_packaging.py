"""Every data folder the engine reads at run time is bundled into the installed sidecar.

T9 laptop round 1: the Nozzle page worked from the repository but not in the installed app,
because data/nozzle (the Rao angle table) was not listed in app/sidecar/rocketstudio-sidecar.spec,
so /v1/nozzle/defaults failed there. This test reads the engine's data_dir() uses and the spec's
data entries and fails when a folder is read but not shipped."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "app" / "sidecar" / "rocketstudio-sidecar.spec"
USE = re.compile(r'(?<![\w.])data_dir\(\)\s*/\s*"([A-Za-z0-9_.-]+)"')
BUNDLED = re.compile(r'"data"\s*/\s*"([A-Za-z0-9_.-]+)"')


def test_every_data_folder_read_by_the_engine_is_in_the_sidecar_spec():
    used = set()
    for f in (ROOT / "engine" / "rocketstudio").rglob("*.py"):
        used |= set(USE.findall(f.read_text(encoding="utf-8")))
    shipped = set(BUNDLED.findall(SPEC.read_text(encoding="utf-8")))
    assert used >= {"propellants", "credibility", "nozzle", "motors"}, used
    assert used <= shipped, f"read at run time but not bundled: {sorted(used - shipped)}"
    for name in used:
        assert (ROOT / "data" / name).exists(), name      # a folder, or a single file (T13: materials.json)
