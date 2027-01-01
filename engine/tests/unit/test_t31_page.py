"""T31: what the page is made of, without a browser: the engine's and the page's copy of the same formula agree, every module parses, and the video writer is the one whose licence is in the package."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess

import numpy as np
import pytest

from rocketstudio.flight import replay as R
from t31_helpers import ROOT

JS = ROOT / "app/ui/shell/js"
NODE = shutil.which("node")
NEW = ["pages/explorer_runs.js", "pages/explorer_matrix.js", "pages/flight_replay.js", "pages/flowfield_start.js", "replay/state.js", "replay/camera.js", "replay/draw.js", "replay/player.js", "video/record.js", "video/dialog.js", "cfd/frames.js"]
needs_node = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


def node(code: str):
    out = subprocess.run([NODE, "--input-type=module", "-e", code + " process.exit(0);"], capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=ROOT)
    assert out.returncode == 0, out.stderr[-800:]
    return json.loads(out.stdout)


@needs_node
@pytest.mark.parametrize("name", NEW)
def test_the_new_modules_parse(name):
    out = subprocess.run([NODE, "--input-type=module", "--check"], input=(JS / name).read_text(encoding="utf-8"), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr[-800:]


@needs_node
def test_the_page_draws_the_same_tube_as_the_engine():
    g = R._tube(0.3, 0.054, 0.5)
    parts = [1.0, 0.83, 0.5, 0.21, 0.02, 0.0]
    got = node(f"import {{ tubeAt }} from './app/ui/shell/js/replay/state.js'; const g = {json.dumps(g)}; console.log(JSON.stringify({parts}.map((p) => tubeAt(g, p))));")
    for p, a in zip(parts, got):
        b = R.tube_at(g, p)
        assert a["port"] == pytest.approx(b["port_m"], rel=1e-12, abs=1e-15) and a["volume"] == pytest.approx(b["volume_m3"], rel=1e-12, abs=1e-15)


@needs_node
def test_a_recorder_takes_the_first_state_behind_every_wanted_time():
    """The graphics card's part of keeping a start: the solver's clock is looked at only when a wanted time is near, one picture is on its way at a time, and a refusal ends the pictures, not the run."""
    got = node("""
import { Recorder } from './app/ui/shell/js/cfd/frames.js';
const run = async (fail) => {
  const times = Array.from({ length: 20 }, (_, k) => 0.5 * (k + 1)), sent = [];
  const solver = { iterations: 0, t: 0, clocks: 0, async clock() { this.clocks++; return [this.t, 0.01 + 0.02 * Math.min(1, this.t)]; }, async state() { return new Float32Array([this.t]); } };
  const r = new Recorder(times, async (U, t, it) => { if (fail && sent.length === 3) throw Object.assign(new Error('no room'), { info: { message: 'no room' } }); sent.push([U[0], t, it]); });
  while (solver.iterations < 5000 && solver.t < 11) { const n = Math.min(37, r.due); for (let k = 0; k < n; k++) { solver.t += 0.01 + 0.02 * Math.min(1, solver.t); solver.iterations++; } await r.after(solver, n); }
  await r.end();
  return { sent, clocks: solver.clocks, its: solver.iterations, count: r.count, failed: r.failed };
};
console.log(JSON.stringify([await run(false), await run(true)]));""")
    a, b = got
    want = 0.5 * np.arange(1, 21)
    t = np.array([x[1] for x in a["sent"]])
    assert a["count"] == 20 and (t >= want).all() and (t - want).max() <= 0.06 and a["clocks"] < a["its"] / 5 and all(np.float32(x[0]) == np.float32(x[1]) for x in a["sent"])
    assert b["count"] == 3 and b["failed"] == "no room"


def test_the_video_writer_is_the_file_that_the_licences_name():
    import hashlib
    man = json.loads((ROOT / "app/ui/shell/vendor/manifest.json").read_text(encoding="utf-8")) if (ROOT / "app/ui/shell/vendor/manifest.json").is_file() else None
    files = [p for p in (ROOT / "app/ui/shell/vendor").rglob("*") if p.is_file() and "mediabunny" in p.name.lower()]
    assert files, "the muxer is in the package"
    text = " ".join(p.read_text(encoding="utf-8", errors="ignore") for p in (ROOT / "docs/licences.md", ROOT / "NOTICE.md"))
    assert "Mediabunny" in text and "MPL-2.0" in text
    if man is not None:
        s = json.dumps(man)
        assert any(hashlib.sha256(p.read_bytes()).hexdigest() in s for p in files)


def test_the_new_pages_ask_nobody_outside():
    for name in NEW:
        text = (JS / name).read_text(encoding="utf-8")
        assert not re.search(r"https?://", text), name


@needs_node
def test_between_two_samples_the_rocket_flies_with_the_flights_velocity():
    """Eight seconds under a parachute in a wind that grows with the height, stored at both ends only: a straight line is metres off, the curve is not, and a flight without sideways velocities keeps the line."""
    t = np.linspace(0, 40, 6)
    x, vx, z, vz = 2.0 * t + 0.02 * t ** 2, 2.0 + 0.04 * t, 400.0 - 9.0 * t, np.full(6, -9.0)
    doc = {"t": t.tolist(), "end_s": 40.0, "vars": {"x_east": x.tolist(), "vx": vx.tolist(), "y_north": x.tolist(), "altitude": z.tolist(), "vz": vz.tolist(), "speed": [9.0] * 6, "range": np.hypot(x, x).tolist()}, "rocket": {"length_m": 1.5, "radius_m": 0.03}, "rail": {"inclination_deg": 90, "heading_deg": 0, "length_m": 1},
           "deployments": [], "legs": [{"t0_s": 0, "t1_s": 40.0, "gone": []}], "parts": [], "motors": [], "grains": []}
    times = [0.0, 8.0, 20.0, 35.9, 40.0]
    got = node(f"import {{ prepare, stateAt }} from './app/ui/shell/js/replay/state.js'; const R = prepare({json.dumps(doc)}); console.log(JSON.stringify({{ s: {times}.map((q) => {{ const S = stateAt(R, q); return [S.at, S.values.x_east, S.values.range]; }}), path: R.path }}));")
    line = np.interp(times, t, x)
    for q, (at, east, rng), straight in zip(times, got["s"], line):
        assert at[0] == east == pytest.approx(2.0 * q + 0.02 * q * q, abs=1e-9) and at[2] == pytest.approx(400.0 - 9.0 * q, abs=1e-9) and at[1] == pytest.approx(straight, abs=1e-9) and rng == pytest.approx(np.hypot(at[0], at[1]))
    assert np.max(np.abs(line - [2.0 * q + 0.02 * q * q for q in times])) > 0.3
    assert set(t) <= set(got["path"]["t"]) and len(got["path"]["t"]) > 12 and got["path"]["t"] == sorted(got["path"]["t"])


def test_a_style_of_the_new_pages_belongs_to_them_alone():
    """The replay's wrapper once had the name of a report's paragraph, and the table of changes that of a badge on the start page: both pages then looked broken."""
    css = (ROOT / "app/ui/shell/css/components.css").read_text(encoding="utf-8")
    ours = {c for c in re.findall(r"\.((?:rpl|cg|vid|pl|ex)(?:-[a-z0-9-]+)?)(?![a-z0-9-])", css)}
    assert {"rpl-body", "ex-changes", "cg-canvas", "pl-bar"} <= ours
    mine = {JS / n for n in NEW}
    for f in JS.rglob("*.js"):
        if f in mine:
            continue
        used = {c for sel in re.findall(r"""h\(\s*["'`]([a-z0-9]*[.#][^"'`$]*)""", f.read_text(encoding="utf-8")) for c in re.findall(r"\.([a-z][a-z0-9-]*)", sel)}
        assert not used & ours, (f.name, used & ours)


def test_every_vendored_file_is_the_one_that_is_written_down():
    """An icon was added after the list of vendored files had been written: only the page run of T6 would have said so."""
    shell = ROOT / "app/ui/shell"
    for p in json.loads((shell / "vendor/manifest.json").read_text(encoding="utf-8"))["packages"]:
        for f in p["files"]:
            assert hashlib.sha256((shell / f["path"]).read_bytes()).hexdigest() == f["sha256"], f["path"]
