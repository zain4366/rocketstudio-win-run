"""verify_T11: Rocket model and imports (PLAN 11.0 rule 4; T11 "Checks first"; DES-01..06, DES-12,
DES-13 (.ork import), CERT-05 (mass and CG part), CERT-06; RQ12; PLAN 8.6).

Run with the engine venv's Python (tools/verify_T11.ps1). Reads what tools/run_T11.py measured
(results/T11/engine.json, cert05.json: source "laptop"), what tools/or_reference measured with the
OpenRocket 24.12 installed on the laptop (results/T11/or_reference.json, source "laptop"), and runs
the code checks and the unit tests itself. Cloud dry runs carry other source names and never count.
Thresholds are written here before any T11 code exists and are never loosened.
Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Geometry and mass (T11 prompt "Checks first", PLAN 8.6)
  A1  analytic volumes and masses <= 0.1 %: solid cone, tangent ogive, cylinder (body tube),
      trapezoid fin (planform x thickness x density), and the shapes and hollow parts with a closed
      form (ellipsoid, Von Karman and LV-Haack, hollow cone shell, tube); CG of each <= 0.1 % of its
      length; inertia of a solid cylinder and a tube (axial and transverse) <= 0.1 %
  A2  nose and transition shapes (DES-02): conical, tangent and secant ogive, ellipsoid, power,
      parabolic, Haack LD and LV each give r(0) = fore radius and r(L) = aft radius within 1e-9 m;
      the shape parameter changes the profile; tangent ogive slope 0 at the base; wall thickness,
      filled and hollow, clipped and unclipped transitions
  A3  fins (DES-03): trapezoid, elliptical, freeform and tube fins: area and centroid vs closed form
      <= 1e-6 relative; cant, tabs and fillets each change what the formula says; cross-sections
      square, rounded and airfoil; airfoil .dat import (Selig and Lednicer) parsed, a malformed file
      refused with the importer's typed error
CERT-05 and the reference
  C1  CERT-05 mass and CG (PLAN 8.6): on every OpenRocket 24.12 example, structure and launch mass
      within 1 % and CG within 0.5 % of the rocket length of OpenRocket's own value (default
      configuration); a miss passes only with an entry in docs/cert05_explanations.json naming the
      file, the quantity and a cause (CERT-05: "explained (different method) or fixed")
  R1  reference provenance: or_reference.json from source "laptop", OpenRocket 24.12, every example
      in the installed program (>= 17), 0 load errors; each example's SHA-256 equals the file our
      importer read; the reference tool was built from the current source (dist manifest)
.ork import (DES-13)
  F1  fuzz (QA-02): >= 1,000 mutated .ork inputs (zip and XML), 0 crashes (exceptions other than the
      importer's typed error), 0 inputs over 2 s; hostile inputs refused with the typed error and
      nothing written to disk: entity expansion, external entity, DTD, zip bomb, oversize entry,
      absolute or parent paths in entry names, not a zip, no rocket.ork
  K1  coverage (RQ12): results/T11/ork_coverage.md and coverage.json list every element and attribute
      path found in the examples' <rocket> trees with a status (used, read-only, ignored with reason,
      unsupported); 0 paths missing; every unsupported path met in an import gives a warning naming
      the field and the component
  I1  what is imported, every example: geometry (components by type), materials with density and
      type, overrides (mass, CG, CD), motor configurations (mounts, designations, delays, ignition)
      and recovery (deploy event, altitude, delay) counted against the file; motors not in the local
      library warned by designation
Libraries
  D1  openrocket-database snapshot (G1, CERT-06): pinned commit recorded; Apache-2.0 licence text
      shipped beside it; every .orc byte-identical to the manifest SHA-256 or marked modified in its
      header and listed; every file parses, preset count recorded, each preset has a manufacturer,
      part number and type; docs/licences.md and NOTICE.md name the snapshot
  P1  presets (DES-06, CERT-06): search by text and filter by diameter; the user's .orc folder is
      read; for the same manufacturer and part number the newer file wins (both directions tested);
      a malformed user file is skipped with a warning, not a crash
  M1  materials (DES-04): every record bulk, surface or line with density > 0 and a source; custom
      materials kept in the project; .ork materials keep their density and type
Model
  O1  overrides (DES-05): mass, CG and CD per component and per subtree (stage), each changes the
      total as the definition says; the examples' overrides are imported and applied
  N1  inertia tensor (for RocketPy): symmetric, positive definite, principal moments satisfy the
      triangle inequality, for every example; RocketPy's I11, I22, I33 given; vs OpenRocket's
      longitudinal and rotational inertia reported (no threshold in PLAN 8.6)
  W1  geometry warnings (DES-12): >= 8 defect cases each warn and name every component involved; a
      clean design warns nothing
  J1  project: the rocket is stored in modules.design.inputs; save -> open -> save byte-identical
      with an imported example; a design change marks aero, recovery and flight stale (declared graph)
  X1  GPL separation (PLAN 3 F3, 4.1): nothing under engine/ or app/ imports or names tools/or_reference
      or OpenRocket's Java classes; or_reference sources carry their GPL-3.0-or-later header; no
      OpenRocket example .ork (by SHA-256 from the reference) is in the repository
  T2  T11 unit tests (test_design_*.py, tools/t11/test_verify_T11.py): 0 failed, 0 skipped
  H1  results current: results/T11/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T11: PASS" only if all pass.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T11"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (T11 prompt, PLAN 8.6; never loosened, PLAN 11.0 rule 4)
ANALYTIC_TOL = 0.001             # T11 prompt: analytic volumes/masses <= 0.1 %
ANALYTIC_CASES = ("cone", "ogive_tangent", "cylinder", "fin_trapezoid")       # named in the prompt
ANALYTIC_MORE = ("ellipsoid", "haack_ld", "haack_lv", "cone_shell", "tube")
INERTIA_CASES = ("solid_cylinder", "tube")
SHAPES = ("conical", "ogive_tangent", "ogive_secant", "ellipsoid", "power", "parabolic", "haack_ld", "haack_lv")
ENDS_TOL_M = 1e-9
FIN_TYPES = ("trapezoid", "elliptical", "freeform", "tube")
FIN_TOL = 1e-6
CROSS_SECTIONS = ("square", "rounded", "airfoil")
MASS_TOL = 0.01                  # PLAN 8.6 CERT-05: mass <= 1 %
CG_TOL = 0.005                   # PLAN 8.6 CERT-05: CG <= 0.5 % of length
CERT_KINDS = ("structure", "launch")
EXAMPLES_MIN = 17                # OpenRocket 24.12 ships 17 example files
OR_VERSION = "24.12"
EXPLAIN_CAUSES = ("method", "reference", "unsupported")
FUZZ_MIN = 1000                  # QA-02, as T8 and T10
FUZZ_TIME_S = 2.0
HOSTILE = ("entity_expansion", "external_entity", "dtd", "zip_bomb", "oversize_entry", "absolute_path",
           "parent_path", "not_zip", "no_rocket")
COVERAGE_STATUSES = ("used", "read-only", "ignored", "unsupported")
IMPORT_PARTS = ("geometry", "materials", "overrides", "motor_configs", "recovery")
PRESET_FIELDS = ("manufacturer", "part_no", "type")
MATERIAL_TYPES = ("bulk", "surface", "line")
WARN_CASES_MIN = 8
STALE_AFTER_DESIGN = ("aero", "recovery", "flight")
SOURCE = "laptop"
RUN_HINT = "laptop: tools\\run_T11.ps1 -Stage all"
SNAPSHOT = ROOT / "data" / "parts" / "openrocket-database"
EXPLAIN_FILE = ROOT / "docs" / "cert05_explanations.json"
ORREF = ROOT / "tools" / "or_reference"


def load(rel: str):
    p = OUT / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(d, what: str, source: str = SOURCE):
    if not d:
        return False, f"{what} not measured yet ({RUN_HINT})"
    if not counts(d, source):
        return False, f"{what} measured in {d.get('source')!r}, needs {source!r}"
    return True, ""


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


# ----------------------------------------------------------------------------- geometry and mass

def a1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    an = eng.get("analytic") or {}
    probs, worst = [], 0.0
    for name in ANALYTIC_CASES + ANALYTIC_MORE:
        c = an.get(name)
        if not c:
            probs.append(f"{name} missing")
            continue
        for k in ("volume_rel", "mass_rel", "cg_rel_length"):
            if not _le(c.get(k), ANALYTIC_TOL):
                probs.append(f"{name} {k} {c.get(k)}")
            else:
                worst = max(worst, _num(c[k]))
    for name in INERTIA_CASES:
        c = (an.get("inertia") or {}).get(name)
        if not c:
            probs.append(f"inertia {name} missing")
            continue
        for k in ("axial_rel", "transverse_rel"):
            if not _le(c.get(k), ANALYTIC_TOL):
                probs.append(f"inertia {name} {k} {c.get(k)}")
            else:
                worst = max(worst, _num(c[k]))
    if probs:
        return _fail(probs)
    return True, f"{len(ANALYTIC_CASES + ANALYTIC_MORE)} shapes and parts + {len(INERTIA_CASES)} inertia cases, worst {worst * 100:.4f} % vs 0.1 %"


def a2(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    sh = eng.get("shapes") or {}
    probs = []
    for s in SHAPES:
        c = sh.get(s)
        if not c:
            probs.append(f"{s} missing")
            continue
        if not (_le(c.get("end_error_m"), ENDS_TOL_M) and c.get("monotonic") is True):
            probs.append(f"{s} ends {c.get('end_error_m')} monotonic {c.get('monotonic')}")
        if s in ("ogive_secant", "power", "parabolic", "haack_ld") and c.get("parameter_changes_profile") is not True:
            probs.append(f"{s}: shape parameter has no effect")
    o = sh.get("ogive_tangent") or {}
    if not _le(abs(_num(o.get("base_slope"))), 1e-6):
        probs.append(f"tangent ogive base slope {o.get('base_slope')}")
    x = sh.get("extras") or {}
    for k in ("wall_thickness", "filled", "hollow", "clipped_transition", "unclipped_transition"):
        if x.get(k) is not True:
            probs.append(f"{k} not shown")
    return (True, f"{len(SHAPES)} shapes: ends within {ENDS_TOL_M} m, monotonic, parameter, base slope; thickness, filled, clipping") if not probs else _fail(probs)


def a3(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    fins = eng.get("fins") or {}
    probs = []
    for t in FIN_TYPES:
        c = fins.get(t)
        if not c:
            probs.append(f"{t} missing")
            continue
        if not (_le(c.get("area_rel"), FIN_TOL) and _le(c.get("centroid_rel"), FIN_TOL)):
            probs.append(f"{t} area {c.get('area_rel')} centroid {c.get('centroid_rel')}")
    for k in ("cant", "tabs", "fillets"):
        if (fins.get("options") or {}).get(k) is not True:
            probs.append(f"{k} not as the formula says")
    xs = fins.get("cross_sections") or {}
    for k in CROSS_SECTIONS:
        if xs.get(k) is not True:
            probs.append(f"cross-section {k}")
    af = fins.get("airfoil") or {}
    if not (af.get("selig") is True and af.get("lednicer") is True and af.get("malformed_refused") is True):
        probs.append(f"airfoil .dat import {af}")
    return (True, f"{len(FIN_TYPES)} fin types vs closed form <= {FIN_TOL}; cant, tabs, fillets; {', '.join(CROSS_SECTIONS)}; .dat Selig and Lednicer") \
        if not probs else _fail(probs)


# ----------------------------------------------------------------------------- CERT-05

def explanations(path: Path = EXPLAIN_FILE) -> dict:
    if not path.is_file():
        return {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    out = {}
    for e in d.get("entries", []):
        if isinstance(e, dict) and e.get("cause") in EXPLAIN_CAUSES and len(str(e.get("why", ""))) >= 20:
            out[(e.get("file"), e.get("quantity"))] = e
    return out


def c1(cert, ref, expl: dict | None = None):
    ok, msg = need(cert, "cert05.json")
    if not ok:
        return ok, msg
    ok, msg = need(ref, "or_reference.json")
    if not ok:
        return ok, msg
    expl = explanations() if expl is None else expl
    rows = cert.get("rows") or []
    names = {f.get("file") for f in ref.get("files", [])}
    seen = {r.get("file") for r in rows}
    probs, missed, explained = [], [], []
    if len(names) < EXAMPLES_MIN or not names <= seen:
        probs.append(f"{len(names & seen)} of {len(names)} reference examples compared (>= {EXAMPLES_MIN})")
    wm = wc = 0.0
    for r in rows:
        if r.get("error"):
            probs.append(f"{r.get('file')}: {r['error']}")
            continue
        for k in CERT_KINDS:
            q = r.get(k) or {}
            m, c = _num(q.get("mass_rel")), _num(q.get("cg_rel_length"))
            for qty, v, tol in ((f"{k}_mass", m, MASS_TOL), (f"{k}_cg", c, CG_TOL)):
                if not math.isfinite(v):
                    probs.append(f"{r.get('file')} {qty} not computed")
                elif abs(v) > tol:
                    (explained if (r.get("file"), qty) in expl else missed).append(f"{r.get('file')} {qty} {v * 100:+.3f} %")
                elif qty.endswith("mass"):
                    wm = max(wm, abs(v))
                else:
                    wc = max(wc, abs(v))
    if missed:
        probs += [f"unexplained miss: {x}" for x in missed]
    if probs:
        return _fail(probs, 5)
    tail = f"; {len(explained)} explained misses ({', '.join(explained[:3])})" if explained else "; 0 misses"
    return True, f"{len(seen)} examples, structure and launch: worst mass {wm * 100:.3f} % vs 1 %, worst CG {wc * 100:.3f} % of length vs 0.5 %{tail}"


def dist_manifest_ok(root: Path = ROOT) -> tuple[bool, str]:
    man = root / "tools" / "or_reference" / "dist" / "manifest.json"
    if not man.is_file():
        return False, "tools/or_reference/dist/manifest.json missing"
    m = json.loads(man.read_text(encoding="utf-8"))
    probs = []
    for rel, sha in (m.get("sources") or {}).items():
        p = root / rel
        if not p.is_file() or hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != sha:
            probs.append(f"{rel} changed since the build")
    srcs = sorted(p.relative_to(root).as_posix() for p in (root / "tools/or_reference/src").glob("*.java"))
    if sorted(m.get("sources") or {}) != srcs:
        probs.append("source list differs from the build")
    jar = root / m.get("jar", "tools/or_reference/dist/or_reference.jar")
    if not jar.is_file() or hashlib.sha256(jar.read_bytes()).hexdigest() != m.get("jar_sha256"):
        probs.append("built jar missing or not the one listed")
    return (not probs), ("; ".join(probs) or "built from the current source")


def r1(ref, cert, root: Path = ROOT):
    ok, msg = need(ref, "or_reference.json")
    if not ok:
        return ok, msg
    probs = []
    if ref.get("openrocket_version") != OR_VERSION:
        probs.append(f"OpenRocket {ref.get('openrocket_version')} (needs {OR_VERSION})")
    files = ref.get("files") or []
    if len(files) < EXAMPLES_MIN or len(files) < _num(ref.get("examples_in_program", 0)):
        probs.append(f"{len(files)} files (>= {EXAMPLES_MIN} and every example in the program)")
    errs = [f.get("file") for f in files if f.get("error")]
    if errs:
        probs.append(f"load errors: {errs[:3]}")
    shas = {f.get("file"): f.get("sha256") for f in files}
    for r in (cert or {}).get("rows", []):
        if shas.get(r.get("file")) != r.get("sha256"):
            probs.append(f"{r.get('file')}: imported file is not the reference file")
    okd, md = dist_manifest_ok(root)
    if not okd:
        probs.append(md)
    return (True, f"OpenRocket {ref.get('openrocket_version')}, {len(files)} examples, 0 load errors, same files imported; tool {md}") \
        if not probs else _fail(probs)


# ----------------------------------------------------------------------------- .ork import

def f1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    fz = eng.get("fuzz") or {}
    probs = []
    n = int(_num(fz.get("inputs")) if math.isfinite(_num(fz.get("inputs"))) else 0)
    if n < FUZZ_MIN:
        probs.append(f"{n} inputs (>= {FUZZ_MIN})")
    if fz.get("other_exceptions") != 0:
        probs.append(f"{fz.get('other_exceptions')} crashes, e.g. {fz.get('example')}")
    if fz.get("timeouts") != 0 or not _le(fz.get("slowest_s"), FUZZ_TIME_S):
        probs.append(f"slowest {fz.get('slowest_s')} s, {fz.get('timeouts')} over {FUZZ_TIME_S} s")
    host = fz.get("hostile") or {}
    for h in HOSTILE:
        c = host.get(h) or {}
        if not (c.get("refused") is True and c.get("wrote_files") is False):
            probs.append(f"hostile {h}: {c}")
    return (True, f"{n} mutated inputs, 0 crashes, slowest {_num(fz.get('slowest_s')):.3f} s; {len(HOSTILE)} hostile inputs refused, nothing written") \
        if not probs else _fail(probs)


def k1(eng, root: Path = ROOT):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    cov = eng.get("coverage") or {}
    probs = []
    md = root / "results" / "T11" / "ork_coverage.md"
    if not md.is_file():
        probs.append("results/T11/ork_coverage.md missing")
    paths = cov.get("paths") or {}
    seen = set(cov.get("seen_in_examples") or [])
    if not seen:
        probs.append("no paths seen in the examples")
    missing = sorted(seen - set(paths))
    if missing:
        probs.append(f"{len(missing)} paths without a status: {missing[:3]}")
    bad = [p for p, s in paths.items() if (s or {}).get("status") not in COVERAGE_STATUSES]
    if bad:
        probs.append(f"unknown status: {bad[:3]}")
    if md.is_file():
        text = md.read_text(encoding="utf-8")
        absent = [p for p in seen if f"`{p}`" not in text]
        if absent:
            probs.append(f"{len(absent)} paths not in ork_coverage.md: {absent[:3]}")
    unsup = [p for p, s in paths.items() if (s or {}).get("status") == "unsupported"]
    unwarned = cov.get("unsupported_met_without_warning")
    if unwarned != []:
        probs.append(f"unsupported fields met without a named warning: {unwarned}")
    counts = {s: sum(1 for v in paths.values() if (v or {}).get("status") == s) for s in COVERAGE_STATUSES}
    return (True, f"{len(seen)} paths seen, every one with a status ({', '.join(f'{k} {v}' for k, v in counts.items())}); "
                  f"{len(unsup)} unsupported, each warned by name") if not probs else _fail(probs)


def i1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    rows = (eng.get("imports") or {}).get("files") or []
    probs = []
    if len(rows) < EXAMPLES_MIN:
        probs.append(f"{len(rows)} example imports (>= {EXAMPLES_MIN})")
    tot = {k: 0 for k in IMPORT_PARTS}
    for r in rows:
        if r.get("error"):
            probs.append(f"{r.get('file')}: {r['error']}")
            continue
        for k in IMPORT_PARTS:
            c = r.get(k) or {}
            if c.get("in_file") != c.get("imported"):
                probs.append(f"{r.get('file')} {k}: {c.get('imported')} of {c.get('in_file')}")
            tot[k] += int(_num(c.get("imported")) or 0) if math.isfinite(_num(c.get("imported"))) else 0
        if r.get("unresolved_motors_warned") is not True:
            probs.append(f"{r.get('file')}: motors missing from the library not warned by designation")
    for k in IMPORT_PARTS:
        if tot[k] <= 0:
            probs.append(f"no {k} imported in any example")
    return (True, f"{len(rows)} examples: " + ", ".join(f"{k} {v}" for k, v in tot.items()) + "; unresolved motors warned") \
        if not probs else _fail(probs)


# ----------------------------------------------------------------------------- libraries

def d1(eng, root: Path = ROOT):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    snap = root / "data" / "parts" / "openrocket-database"
    probs = []
    man_p = snap / "manifest.json"
    if not man_p.is_file():
        return False, "data/parts/openrocket-database/manifest.json missing"
    man = json.loads(man_p.read_text(encoding="utf-8"))
    if not re.fullmatch(r"[0-9a-f]{40}", str(man.get("commit", ""))):
        probs.append(f"pinned commit {man.get('commit')!r}")
    lic = snap / "LICENSE"
    if not lic.is_file() or "Apache License" not in lic.read_text(encoding="utf-8", errors="replace") \
            or "Version 2.0" not in lic.read_text(encoding="utf-8", errors="replace"):
        probs.append("Apache-2.0 licence text missing")
    files = man.get("files") or {}
    on_disk = sorted(p.name for p in snap.iterdir() if p.suffix.lower() == ".orc")
    if sorted(files) != on_disk or not on_disk:
        probs.append(f"manifest lists {len(files)} files, folder has {len(on_disk)}")
    modified = set(man.get("modified") or [])
    for name, sha in files.items():
        p = snap / name
        if not p.is_file():
            continue
        same = hashlib.sha256(p.read_bytes()).hexdigest() == sha
        if not same and name not in modified:
            probs.append(f"{name} changed but not listed as modified")
        if name in modified and "Modified by" not in p.read_text(encoding="utf-8", errors="replace")[:4000]:
            probs.append(f"{name} listed as modified without a mark in its header")
    pr = eng.get("presets") or {}
    if pr.get("parse_errors") != [] or int(_num(pr.get("bundled_count")) or 0) < 1000:
        probs.append(f"bundled presets {pr.get('bundled_count')} (>= 1000), parse errors {pr.get('parse_errors')}")
    if pr.get("missing_fields") != 0:
        probs.append(f"{pr.get('missing_fields')} presets without {PRESET_FIELDS}")
    lic_md = (root / "docs" / "licences.md").read_text(encoding="utf-8")
    notice = (root / "NOTICE.md").read_text(encoding="utf-8")
    if "data/parts/openrocket-database" not in lic_md or "openrocket-database" not in notice:
        probs.append("docs/licences.md or NOTICE.md does not name the bundled snapshot")
    return (True, f"commit {str(man.get('commit'))[:7]}, {len(files)} .orc files ({len(modified)} modified), "
                  f"{pr.get('bundled_count')} presets, 0 parse errors; licence text and notices") if not probs else _fail(probs)


def p1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    p = (eng.get("presets") or {}).get("behaviour") or {}
    keys = ("search", "diameter_filter", "user_folder_read", "newer_user_wins", "newer_bundled_wins", "malformed_skipped_warned")
    probs = [k for k in keys if p.get(k) is not True]
    return (True, "search, diameter filter, user .orc folder, newer wins both ways, malformed file skipped with a warning") \
        if not probs else _fail([f"{k}: {p.get(k)}" for k in probs])


def m1(eng, root: Path = ROOT):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    d = json.loads((root / "data" / "materials.json").read_text(encoding="utf-8"))
    recs = d.get("records") or []
    probs = []
    if len(recs) < 30:
        probs.append(f"{len(recs)} materials (>= 30)")
    for r in recs:
        if r.get("type") not in MATERIAL_TYPES or not _num(r.get("density")) > 0 or not str(r.get("source", "")).strip():
            probs.append(f"{r.get('name')}: type {r.get('type')}, density {r.get('density')}, source {r.get('source')!r}")
    for t in MATERIAL_TYPES:
        if not any(r.get("type") == t for r in recs):
            probs.append(f"no {t} material")
    mt = eng.get("materials") or {}
    if mt.get("custom_kept_in_project") is not True or mt.get("ork_density_kept") is not True:
        probs.append(f"custom/ork materials {mt}")
    return (True, f"{len(recs)} materials, each bulk/surface/line with density and source; custom kept; .ork densities kept") \
        if not probs else _fail(probs)


# ----------------------------------------------------------------------------- model

def o1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    o = eng.get("overrides") or {}
    keys = ("mass_component", "mass_subtree", "cg_component", "cg_subtree", "cd_stored", "stage_override", "examples_applied")
    probs = [f"{k}: {o.get(k)}" for k in keys if o.get(k) is not True]
    return (True, "mass, CG and CD per component and per subtree; stage override; examples' overrides applied") if not probs else _fail(probs)


def n1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    rows = (eng.get("inertia") or {}).get("examples") or []
    probs = []
    if len(rows) < EXAMPLES_MIN:
        probs.append(f"{len(rows)} examples (>= {EXAMPLES_MIN})")
    worst_l = worst_r = 0.0
    for r in rows:
        for k in ("symmetric", "positive_definite", "triangle", "rocketpy_keys"):
            if r.get(k) is not True:
                probs.append(f"{r.get('file')}: {k}")
        worst_l = max(worst_l, abs(_num(r.get("long_rel_or"))) if math.isfinite(_num(r.get("long_rel_or"))) else 0.0)
        worst_r = max(worst_r, abs(_num(r.get("rot_rel_or"))) if math.isfinite(_num(r.get("rot_rel_or"))) else 0.0)
    return (True, f"{len(rows)} examples: symmetric, positive definite, triangle inequality, I11/I22/I33; vs OpenRocket "
                  f"(reported) longitudinal worst {worst_l * 100:.1f} %, rotational worst {worst_r * 100:.1f} %") if not probs else _fail(probs)


def w1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    w = eng.get("warnings") or {}
    cases = w.get("cases") or []
    probs = []
    if len(cases) < WARN_CASES_MIN:
        probs.append(f"{len(cases)} defect cases (>= {WARN_CASES_MIN})")
    for c in cases:
        if c.get("warned") is not True or c.get("names_all") is not True:
            probs.append(f"{c.get('case')}: warned {c.get('warned')}, names {c.get('names_all')}")
    if w.get("clean_design_warnings") != 0:
        probs.append(f"clean design gave {w.get('clean_design_warnings')} warnings")
    return (True, f"{len(cases)} defect cases warned with every component named; clean design 0 warnings") if not probs else _fail(probs)


def j1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    j = eng.get("project") or {}
    probs = []
    if j.get("stored_at") != "modules.design.inputs":
        probs.append(f"stored at {j.get('stored_at')}")
    if j.get("roundtrip_identical") is not True:
        probs.append("save -> open -> save not byte-identical")
    if sorted(j.get("stale_after_design_change") or []) != sorted(STALE_AFTER_DESIGN):
        probs.append(f"stale after a design change: {j.get('stale_after_design_change')}")
    return (True, f"modules.design.inputs; save -> open -> save byte-identical ({j.get('examples_roundtripped')} examples); "
                  f"design change -> {', '.join(STALE_AFTER_DESIGN)} stale") if not probs else _fail(probs)


JAVA_RE = re.compile(r"info\.openrocket|or_reference|ORReference")


def gpl_problems(root: Path, ref) -> list[str]:
    probs = []
    for base in ("engine", "app"):
        for p in (root / base).rglob("*"):
            if not p.is_file() or p.suffix.lower() not in (".py", ".js", ".rs", ".spec", ".json", ".toml", ".html", ".cjs"):
                continue
            if "__pycache__" in p.parts or "vendor" in p.parts or "target" in p.parts:
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if JAVA_RE.search(text):
                probs.append(f"{p.relative_to(root).as_posix()} names OpenRocket's classes or the reference tool")
    for src in (root / "tools" / "or_reference" / "src").glob("*.java"):
        if "SPDX-License-Identifier: GPL-3.0-or-later" not in src.read_text(encoding="utf-8")[:200]:
            probs.append(f"{src.name} without its GPL-3.0-or-later header")
    shas = {f.get("sha256") for f in (ref or {}).get("files", []) if f.get("sha256")}
    if shas:
        for p in root.rglob("*"):
            if p.is_file() and ".git" not in p.parts and p.suffix.lower() in (".ork", ".zip", ".xml") \
                    and hashlib.sha256(p.read_bytes()).hexdigest() in shas:
                probs.append(f"{p.relative_to(root).as_posix()} is an OpenRocket example file")
    return probs


def x1(ref, root: Path = ROOT):
    if not (ref and ref.get("files")):
        return False, f"or_reference.json needed to know the example files ({RUN_HINT})"
    probs = gpl_problems(root, ref)
    return (True, "engine and app never name OpenRocket's classes or the tool; GPL headers on the tool; no example .ork in the repo") \
        if not probs else _fail(probs)


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def t2():
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_design_*.py"))
    if len(tests) < 4:
        return False, f"only {len(tests)} T11 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t11/test_verify_T11.py")], "t11")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T11 import code_hash
    if not m:
        return False, f"results/T11/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def main() -> int:
    eng, cert, ref, m = load("engine.json"), load("cert05.json"), load("or_reference.json"), load("metrics.json")
    checks = [
        ("A1 analytic volumes, masses, CG and inertia (<= 0.1 %)", lambda: a1(eng)),
        ("A2 nose and transition shapes (DES-02)", lambda: a2(eng)),
        ("A3 fins, cross-sections, airfoil .dat (DES-03)", lambda: a3(eng)),
        ("C1 CERT-05 mass <= 1 % and CG <= 0.5 % of length, every example", lambda: c1(cert, ref)),
        ("R1 OpenRocket 24.12 reference provenance", lambda: r1(ref, cert)),
        ("F1 .ork fuzz 1,000 inputs, 0 crashes; hostile inputs refused", lambda: f1(eng)),
        ("K1 .ork coverage (RQ12), unsupported fields warned by name", lambda: k1(eng)),
        ("I1 .ork geometry, materials, overrides, motor configs, recovery", lambda: i1(eng)),
        ("D1 openrocket-database snapshot, licence, manifest", lambda: d1(eng)),
        ("P1 presets: search, diameter, user .orc folder, newer wins", lambda: p1(eng)),
        ("M1 materials database (DES-04)", lambda: m1(eng)),
        ("O1 mass, CG and CD overrides (DES-05)", lambda: o1(eng)),
        ("N1 inertia tensor for RocketPy", lambda: n1(eng)),
        ("W1 geometry warnings name the components (DES-12)", lambda: w1(eng)),
        ("J1 rocket in the project, round trip, stale", lambda: j1(eng)),
        ("X1 GPL reference tool kept apart from the app", lambda: x1(ref)),
        ("T2 T11 unit tests", t2),
        ("H1 results current", lambda: h1(m)),
    ]
    ok_all = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T11: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
