"""run_T11: Rocket model and imports measurements (T11). Called by tools/run_T11.ps1, one stage at a time.

Stages
  env        versions of the engine venv                                                 -> results/T11/env.json
  reference  dev-only: tools/or_reference drives the OpenRocket 24.12 installed on this computer (Java, never
             shipped) over every example file inside it                                  -> results/T11/or_reference.json
  engine     every engine measurement verify_T11 reads: analytic cases, shapes, fins, airfoils, .ork fuzz and
             hostile files, coverage (and ork_coverage.md), imports, presets, materials, overrides, inertia,
             geometry warnings, project round trip and stale graph                       -> results/T11/engine.json
  compare    CERT-05: our mass and CG vs OpenRocket's on every example (structure and launch, default
             configuration, OpenRocket's motor masses as data)                           -> results/T11/cert05.json
  report     metrics (code hash) and a summary                                           -> results/T11/metrics.json, summary.md

The OpenRocket example files are read from OpenRocket's own jar on this computer (ROCKET_OR_JAR, else the
usual install folders); they are never copied into the repository (GPL data; verify_T11 X1). Every result
file says where it was measured: "laptop" only when ROCKET_T11_SOURCE says so (run_T11.ps1 sets it); any
other source is a dry run and never counts in verify_T11.

Usage:  python tools/run_T11.py <stage>
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import platform
import random
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T11"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ENGINE / "tests" / "unit"))

SOURCE = os.environ.get("ROCKET_T11_SOURCE", "cloud-dry-run")
OR_EXAMPLES = "datafiles/examples/"
DENSITY = 1000.0


def code_hash() -> str:
    """Hash of everything T11's measured numbers depend on (verify_T11 H1). POSIX path order, LF."""
    pats = ["engine/rocketstudio/design/*.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/io/project_file.py",
            "data/materials.json", "data/parts/openrocket-database/*", "engine/tests/unit/t11_*.py",
            "engine/tests/unit/test_design_*.py", "tools/run_T11.py", "tools/or_reference/src/*.java",
            "tools/or_reference/dist/manifest.json"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def redact(obj, name: str | None = None):
    """Product name -> <APP_NAME>, home folder -> ~ in result files (verify_T0 C4)."""
    name = name or _app_name()
    home = str(Path.home())
    if isinstance(obj, str):
        s = obj.replace(name, "<APP_NAME>")
        if len(home) > 3:   # only a home path followed by a separator ("/root" must not eat "rootchord")
            for h in {home, home.replace("\\", "/")}:
                s = s.replace(h + "\\", "~\\").replace(h + "/", "~/")
        return s
    if isinstance(obj, dict):
        return {k: redact(v, name) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v, name) for v in obj]
    return obj


def _clean(obj):
    import numpy as np
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.floating):
        obj = float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def jload(p: Path):
    """A result file, or None if missing or not valid JSON (round 5: one broken file stopped every later stage)."""
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        print(f"{p.name}: not valid JSON ({e}); treated as missing")
        return None


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(redact(_clean(obj)), indent=1, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- OpenRocket on this computer

OR_CLASS = "info/openrocket/core/startup/OpenRocketCore.class"


def _is_or_jar(j: Path) -> bool:
    try:
        with zipfile.ZipFile(j) as z:
            return OR_CLASS in z.namelist()
    except (zipfile.BadZipFile, OSError):
        return False


def _registry_dirs() -> list[Path]:
    """Install folders of OpenRocket from Windows' list of installed programs (the installer records it)."""
    out: list[Path] = []
    try:
        import winreg
    except ImportError:
        return out
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, path in keys:
        try:
            k = winreg.OpenKey(hive, path)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(k)[0]):
            try:
                sub = winreg.OpenKey(k, winreg.EnumKey(k, i))
                name = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                if "openrocket" not in name.lower():
                    continue
                for v in ("InstallLocation", "DisplayIcon", "UninstallString"):
                    try:
                        raw = str(winreg.QueryValueEx(sub, v)[0]).strip('"').split('",')[0].split('" ')[0]
                    except OSError:
                        continue
                    p = Path(raw)
                    out.append(p if p.is_dir() else p.parent)
            except OSError:
                continue
    return out


def or_search_places() -> list[Path]:
    places = _registry_dirs()
    for v in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(v)
        if base:
            places += sorted(Path(base).glob("OpenRocket*")) + sorted((Path(base) / "Programs").glob("OpenRocket*"))
    home = Path.home()
    places += [home / d for d in ("Downloads", "Desktop", "Documents", "OpenRocket")]
    places += [Path("D:/"), Path("D:/rocket"), Path("/opt/OpenRocket")]
    seen, out = set(), []
    for p in places:
        k = str(p).lower()
        if k not in seen and p.is_dir():
            seen.add(k)
            out.append(p)
    return out


def find_or_jar() -> Path | None:
    """The OpenRocket 24.12 jar on this computer (dev-only reference, PLAN 3 F3): ROCKET_OR_JAR, else the
    install folder Windows records, else the usual folders and any OpenRocket*.jar in Downloads, Desktop,
    Documents, D:\\ and D:\\rocket."""
    env = os.environ.get("ROCKET_OR_JAR")
    if env and Path(env).is_file():
        return Path(env)
    reg = {str(p).lower() for p in _registry_dirs()}
    for r in or_search_places():
        installed = "openrocket" in r.name.lower() or str(r).lower() in reg
        cands = sorted(r.rglob("*.jar")) if installed else sorted(r.glob("OpenRocket*.jar")) + sorted(r.glob("*/OpenRocket*.jar"))
        hits = [j for j in cands if _is_or_jar(j)]
        if hits:
            v = [j for j in hits if or_version(j) == "24.12"]
            return (v or hits)[0]
    return None


def java_major(java: str) -> int:
    try:
        p = subprocess.run([java, "-version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return 0
    import re
    m = re.search(r'version "(\d+)(?:\.(\d+))?', p.stderr + p.stdout)
    if not m:
        return 0
    major = int(m.group(1))
    return int(m.group(2) or 0) if major == 1 else major


def find_java(jar: Path | None) -> str | None:
    """Java >= 17 for OpenRocket 24.12: ROCKET_OR_JAVA, the runtime OpenRocket's installer ships beside
    its jar, then java on the PATH (only if >= 17; the laptop's PATH java was 8 in round 1)."""
    cands = []
    env = os.environ.get("ROCKET_OR_JAVA")
    if env:
        cands.append(env)
    if jar is not None:
        for base in (jar.parent, jar.parent.parent, jar.parent.parent.parent):
            for exe in ("jre/bin/java.exe", "jre/bin/java", "runtime/bin/java.exe", "bin/java.exe"):
                if (base / exe).is_file():
                    cands.append(str(base / exe))
    from shutil import which
    if which("java"):
        cands.append(which("java"))
    jh = os.environ.get("JAVA_HOME")
    if jh:
        cands.append(str(Path(jh) / "bin" / ("java.exe" if os.name == "nt" else "java")))
    for c in cands:
        if Path(c).is_file() and java_major(c) >= 17:
            return c
    return None


def or_version(jar: Path) -> str:
    with zipfile.ZipFile(jar) as z:
        for line in z.read("build.properties").decode("utf-8", "replace").splitlines():
            if line.startswith("build.version="):
                return line.split("=", 1)[1].strip()
    return "?"


def examples(jar: Path | None = None) -> list[tuple[str, bytes]]:
    """Every example .ork inside OpenRocket's jar, in memory (never written to the repository)."""
    jar = jar or find_or_jar()
    if jar is None:
        alt = os.environ.get("ROCKET_OR_EXAMPLES")
        if alt and Path(alt).is_dir():
            return [(p.name, p.read_bytes()) for p in sorted(Path(alt).glob("*.ork"))]
        raise SystemExit("OpenRocket 24.12 not found in: " + "; ".join(str(p) for p in or_search_places()) +
                         ". Install it (openrocket.info, Windows installer) or set ROCKET_OR_JAR to its jar")
    with zipfile.ZipFile(jar) as z:
        names = sorted(n for n in z.namelist() if n.startswith(OR_EXAMPLES) and n.endswith(".ork"))
        return [(n[len(OR_EXAMPLES):], z.read(n)) for n in names]


def stage_env() -> int:
    from importlib.metadata import version
    vs = {}
    for d in ("numpy", "scipy", "pydantic", "pytest"):
        try:
            vs[d] = version(d)
        except Exception:  # noqa: BLE001
            vs[d] = None
    jar = find_or_jar()
    java = find_java(jar)
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(), "versions": vs,
           "openrocket_jar": str(jar) if jar else None, "openrocket_version": or_version(jar) if jar else None,
           "java": java, "java_major": java_major(java) if java else None,
           "searched": [str(p) for p in or_search_places()], "registry_dirs": [str(p) for p in _registry_dirs()]}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


def stage_reference() -> int:
    """Run tools/or_reference (OpenRocket 24.12, dev-only) over every example inside the jar."""
    import tempfile
    jar = find_or_jar()
    java = find_java(jar)
    if jar is None or java is None:
        print(f"reference: OpenRocket jar {jar or 'NOT FOUND'}; Java >= 17 {java or 'NOT FOUND'}. Searched: "
              + "; ".join(str(p) for p in or_search_places()) + ". Set ROCKET_OR_JAR (and ROCKET_OR_JAVA) or pass -OpenRocketJar")
        return 1
    if or_version(jar) != "24.12":
        print(f"reference: {jar} is OpenRocket {or_version(jar)}, not 24.12 (the reference must be 24.12; PLAN 8.6)")
        return 1
    man = json.loads((ROOT / "tools/or_reference/dist/manifest.json").read_text(encoding="utf-8"))
    tool = ROOT / man["jar"]
    ex = examples(jar)
    with tempfile.TemporaryDirectory(prefix="t11_examples_") as td:
        paths = []
        for name, data in ex:
            p = Path(td) / name
            p.write_bytes(data)
            paths.append(str(p))
        out = OUT / "or_reference.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        cp = os.pathsep.join([str(jar), str(tool)])
        LOGS.mkdir(parents=True, exist_ok=True)
        t = time.perf_counter()
        p = subprocess.run([java, "-Djava.awt.headless=true", "-cp", cp, "ORReference", str(out), SOURCE, *paths],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
        (LOGS / "or_reference.log").write_text(p.stdout + "\n" + p.stderr, encoding="utf-8")
        print(p.stdout[-2000:], p.stderr[-2000:])
        if p.returncode != 0 or not out.is_file():
            print(f"reference: tool exited {p.returncode}")
            return 1
    d = jload(out)
    if d is None:
        bad = out.with_name("or_reference.invalid.json")
        out.replace(bad)
        print(f"reference: the tool wrote invalid JSON; kept as {bad.name}")
        return 1
    d["examples_in_program"] = len(ex)
    d["openrocket_jar_sha256"] = hashlib.sha256(jar.read_bytes()).hexdigest()
    d["date"] = __import__("datetime").datetime.now().isoformat(timespec="seconds")
    d["wall_s"] = round(time.perf_counter() - t, 1)
    jdump(d, out)
    errs = [f["file"] for f in d["files"] if f.get("error")]
    print(f"reference: {len(d['files'])} files, OpenRocket {d['openrocket_version']}, errors {errs}")
    return 0 if not errs else 1


# ----------------------------------------------------------------------------- engine measurements

def _part(name: str, fn, out: dict, errors: dict) -> None:
    import traceback
    t = time.perf_counter()
    print(f"-- {name}", flush=True)
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        errors[name] = f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:300]
        LOGS.mkdir(parents=True, exist_ok=True)
        (LOGS / f"error_{name}.txt").write_text(traceback.format_exc(), encoding="utf-8")
        print(f"   FAILED: {errors[name]}", flush=True)
    print(f"   {time.perf_counter() - t:.1f} s", flush=True)


def mat(d: float = DENSITY, typ: str = "bulk") -> dict:
    return {"name": "test", "type": typ, "density": d, "source": "test"}


def rocket_with(*body, extra_children=None) -> dict:
    from rocketstudio.design import model
    st = {"type": "stage", "name": "Stage", "children": list(body)}
    return model.normalize_design({"rocket": {"type": "rocket", "name": "Test", "children": [st]}})


def _rel(a, b):
    return abs(a - b) / abs(b) if b else abs(a)


def m_analytic() -> dict:
    from scipy.integrate import quad
    from rocketstudio.design import massprops, shapes
    L, R, t = 0.3, 0.05, 0.002
    out = {}

    def nose(shape, k, filled=True, thick=0.0):
        d = rocket_with({"type": "nose_cone", "name": "N", "length_m": L, "shape": shape, "shape_param": k, "aft_radius_m": R,
                         "thickness_m": thick, "filled": filled, "material": mat()})
        return massprops.compute(d)["structure"]

    def quad_case(shape, k, vol_exact=None):
        f = lambda x: math.pi * float(shapes.nose_radius(shape, x, L, R, k)) ** 2
        v = quad(f, 0, L, limit=400, epsabs=0, epsrel=1e-12)[0]
        mx = quad(lambda x: x * f(x), 0, L, limit=400, epsabs=0, epsrel=1e-12)[0]
        return (vol_exact if vol_exact is not None else v), mx / v

    def rec(name, s, v_exact, cg_exact, how):
        out[name] = {"volume_rel": _rel(s["mass_kg"] / DENSITY, v_exact), "mass_rel": _rel(s["mass_kg"], DENSITY * v_exact),
                     "cg_rel_length": abs(s["cg_m"][0] - cg_exact) / L, "reference": how}

    rec("cone", nose("conical", 0.0), math.pi * R * R * L / 3, 0.75 * L, "V = pi R^2 L / 3, CG 3L/4 from the tip")
    rho = (R * R + L * L) / (2 * R)
    a = rho - R
    v_og = math.pi * ((rho ** 2 + a ** 2) * L - L ** 3 / 3 - a * (L * a + rho ** 2 * math.asin(L / rho)))
    rec("ogive_tangent", nose("ogive", 1.0), v_og, quad_case("ogive", 1.0, v_og)[1],
        "closed-form tangent ogive volume; CG by adaptive quadrature of the exact profile")
    rec("ellipsoid", nose("ellipsoid", 0.0), 2 / 3 * math.pi * R * R * L, 5 * L / 8, "half ellipsoid: V = 2/3 pi R^2 L, CG 5L/8")
    for nm, C in (("haack_ld", 0.0), ("haack_lv", 1 / 3)):
        v = R * R * L / 2 * (math.pi + 3 * math.pi * C / 8)
        rec(nm, nose("haack", C), v, quad_case("haack", C, v)[1], "V = R^2 L/2 (pi + 3 pi C/8); CG by quadrature")
    s = math.sqrt(1 + (R / L) ** 2)
    x0 = t * s * L / R
    ri = R - t * s
    v_shell = math.pi * R * R * L / 3 - math.pi * ri * ri * (L - x0) / 3
    m_in = math.pi * ri * ri * (L - x0) / 3
    cg_in = x0 + 0.75 * (L - x0)
    cg_shell = (math.pi * R * R * L / 3 * 0.75 * L - m_in * cg_in) / v_shell
    rec("cone_shell", nose("conical", 0.0, filled=False, thick=t), v_shell, cg_shell,
        "outer cone minus the inner cone offset t perpendicular to the wall")
    # tubes through the whole pipeline (rocket -> stage -> body tube)
    for nm, filled in (("cylinder", True), ("tube", False)):
        Lt, Rt, tt = 0.4, 0.03, 0.0015
        d = rocket_with({"type": "body_tube", "name": "BT", "length_m": Lt, "outer_radius_m": Rt, "thickness_m": tt,
                         "filled": filled, "material": mat()})
        st = massprops.compute(d)["structure"]
        ri2 = 0.0 if filled else (Rt - tt) ** 2
        v = math.pi * (Rt * Rt - ri2) * Lt
        out[nm] = {"volume_rel": _rel(st["mass_kg"] / DENSITY, v), "mass_rel": _rel(st["mass_kg"], DENSITY * v),
                   "cg_rel_length": abs(st["cg_m"][0] - Lt / 2) / Lt, "reference": "pi (R^2 - r^2) L, CG L/2"}
        m = DENSITY * v
        ax = m * (Rt * Rt + ri2) / 2
        tr = m * (3 * (Rt * Rt + ri2) + Lt * Lt) / 12
        out.setdefault("inertia", {})["solid_cylinder" if filled else "tube"] = {
            "axial_rel": _rel(st["ixx_roll"], ax), "transverse_rel": _rel(st["iyy"], tr),
            "reference": "m (R^2 + r^2)/2 and m (3 (R^2 + r^2) + L^2)/12"}
    # trapezoid fins on a body tube: fin mass = rho t A n, CG at the area centroid
    from rocketstudio.design import fins
    cr, ct, sw, sp, th, n = 0.08, 0.04, 0.03, 0.06, 0.003, 4
    d = rocket_with({"type": "body_tube", "name": "BT", "length_m": 0.3, "outer_radius_m": 0.03, "thickness_m": 0.001,
                     "material": mat(0.0), "children": [
                         {"type": "trapezoid_fins", "name": "F", "fin_count": n, "root_chord_m": cr, "tip_chord_m": ct, "sweep_m": sw,
                          "span_m": sp, "thickness_m": th, "material": mat(), "position": {"method": "bottom", "offset": 0.0}}]})
    r = massprops.compute(d)
    row = next(x for x in r["components"] if x["type"] == "trapezoid_fins")
    A, cx, _ = fins.trapezoid_closed_form(cr, ct, sw, sp)
    v = A * th * n
    x_front = 0.3 - cr
    out["fin_trapezoid"] = {"volume_rel": _rel(row["own_mass_kg"] / DENSITY, v), "mass_rel": _rel(row["own_mass_kg"], DENSITY * v),
                            "cg_rel_length": abs(row["own_cg_x_m"] - (x_front + cx)) / cr,
                            "reference": "A = (cr + ct) s / 2; centroid (cr^2 + cr ct + ct^2 + sweep (cr + 2 ct)) / (3 (cr + ct))"}
    return out


def m_shapes() -> dict:
    import numpy as np
    from rocketstudio.design import massprops, shapes
    L, R = 0.25, 0.04
    cases = {"conical": ("conical", 0.0, None), "ogive_tangent": ("ogive", 1.0, None), "ogive_secant": ("ogive", 0.6, 0.85),
             "ellipsoid": ("ellipsoid", 0.0, None), "power": ("power", 0.5, 0.75), "parabolic": ("parabolic", 0.5, 1.0),
             "haack_ld": ("haack", 0.0, 1 / 3), "haack_lv": ("haack", 1 / 3, 0.0)}
    out = {}
    x = np.linspace(0, L, 4001)
    for name, (sh, k, k2) in cases.items():
        p = shapes.Profile(sh, L, 0.0, R, k)
        r = p.radius(x)
        c = {"end_error_m": max(abs(float(r[0])), abs(float(r[-1]) - R)), "monotonic": bool(np.all(np.diff(r) >= -1e-12)), "k": k}
        if k2 is not None:
            c["parameter_changes_profile"] = bool(np.max(np.abs(shapes.Profile(sh, L, 0.0, R, k2).radius(x) - r)) > 1e-4)
        if name == "ogive_tangent":
            h = 1e-7
            c["base_slope"] = float((p.radius(L) - p.radius(L - h)) / h)
        out[name] = c
    ex = {}
    full = shapes.revolve(shapes.Profile("ogive", L, 0, R, 1.0).radius, L, 0.002, True)
    hol = shapes.revolve(shapes.Profile("ogive", L, 0, R, 1.0).radius, L, 0.002, False)
    thick = shapes.revolve(shapes.Profile("ogive", L, 0, R, 1.0).radius, L, 1.0, False)
    ex["wall_thickness"] = hol.volume < full.volume
    ex["filled"] = abs(thick.volume - full.volume) / full.volume < 1e-12
    ex["hollow"] = 0 < hol.volume < 0.5 * full.volume
    cl = shapes.Profile("power", 0.1, 0.02, 0.04, 0.5, clipped=True)
    un = shapes.Profile("power", 0.1, 0.02, 0.04, 0.5, clipped=False)
    xs = np.linspace(0, 0.1, 101)
    ends = lambda p: abs(float(p.radius(0.0)) - 0.02) < 1e-9 and abs(float(p.radius(0.1)) - 0.04) < 1e-9
    ex["clipped_transition"] = ends(cl) and float(np.max(np.abs(cl.radius(xs) - un.radius(xs)))) > 1e-4
    ex["unclipped_transition"] = ends(un) and bool(np.all(np.diff(un.radius(xs)) >= -1e-12))
    out["extras"] = ex
    return out


def _naca_dat(fmt: str) -> str:
    import numpy as np
    x = (1 - np.cos(np.linspace(0, np.pi, 81))) / 2
    yt = 0.12 * 5 * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)
    if fmt == "selig":
        pts = [(a, b) for a, b in zip(x[::-1], yt[::-1])] + [(a, -b) for a, b in zip(x[1:], yt[1:])]
        return "NACA 0012 test\n" + "\n".join(f"{a:.6f} {b:.6f}" for a, b in pts) + "\n"
    up = "\n".join(f"{a:.6f} {b:.6f}" for a, b in zip(x, yt))
    lo = "\n".join(f"{a:.6f} {-b:.6f}" for a, b in zip(x, yt))
    return f"NACA 0012 test\n{len(x)}. {len(x)}.\n\n{up}\n\n{lo}\n"


def m_fins() -> dict:
    import numpy as np
    from rocketstudio.design import airfoil, fins, massprops
    out = {}
    cr, ct, sw, sp = 0.08, 0.04, 0.03, 0.06
    a, cx, cy = fins.trapezoid_closed_form(cr, ct, sw, sp)
    pf = fins.trapezoid(cr, ct, sw, sp)
    out["trapezoid"] = {"area_rel": _rel(pf.area, a), "centroid_rel": max(abs(pf.cx - cx), abs(pf.cy - cy)) / cr}
    el = fins.elliptical(cr, sp)
    th = np.linspace(0, np.pi, 200001)
    poly = fins.polygon(np.column_stack([cr / 2 - cr / 2 * np.cos(th), sp * np.sin(th)]))
    out["elliptical"] = {"area_rel": _rel(el.area, math.pi * cr * sp / 4),
                         "centroid_rel": max(abs(el.cx - cr / 2), abs(el.cy - 4 * sp / (3 * math.pi))) / cr,
                         "dense_polygon_area_rel": _rel(poly.area, el.area)}
    ff = fins.polygon([[0, 0], [sw, sp], [sw + ct, sp], [cr, 0]])
    out["freeform"] = {"area_rel": _rel(ff.area, a), "centroid_rel": max(abs(ff.cx - cx), abs(ff.cy - cy)) / cr,
                       "reference": "the trapezoid as a freeform outline vs the trapezoid closed form"}
    Lt, ro, tt, n = 0.06, 0.01, 0.0005, 6
    d = rocket_with({"type": "body_tube", "name": "BT", "length_m": 0.3, "outer_radius_m": 0.02, "thickness_m": 0.001, "material": mat(0.0),
                     "children": [{"type": "tube_fins", "name": "TF", "fin_count": n, "length_m": Lt, "outer_radius_m": ro,
                                   "thickness_m": tt, "material": mat()}]})
    row = next(x for x in massprops.compute(d)["components"] if x["type"] == "tube_fins")
    v = n * math.pi * (ro * ro - (ro - tt) ** 2) * Lt
    out["tube"] = {"area_rel": _rel(row["own_mass_kg"] / DENSITY, v), "centroid_rel": abs(row["own_cg_x_m"] - (0.3 - Lt + Lt / 2)) / Lt,
                   "reference": "n pi (R^2 - r^2) L, CG at L/2 (area = cross-section here)"}

    def fin_mass(**kw):
        base = {"type": "trapezoid_fins", "name": "F", "fin_count": 3, "root_chord_m": cr, "tip_chord_m": ct, "sweep_m": sw,
                "span_m": sp, "thickness_m": 0.003, "material": mat(), "position": {"method": "bottom", "offset": 0.0}}
        base.update(kw)
        d = rocket_with({"type": "body_tube", "name": "BT", "length_m": 0.3, "outer_radius_m": 0.03, "thickness_m": 0.001,
                         "material": mat(0.0), "children": [base]})
        return next(x for x in massprops.compute(d)["components"] if x["type"] == "trapezoid_fins")["own_mass_kg"]

    m0 = fin_mass()
    t = 0.003
    out["options"] = {
        "cant": abs(fin_mass(cant_rad=math.radians(2)) - m0) < 1e-12,
        "tabs": abs(fin_mass(tab={"height": 0.01, "length": 0.05, "position": {"method": "middle", "offset": 0.0}}) - m0
                    - 3 * DENSITY * t * 0.01 * 0.05) < 1e-9,
        "fillets": abs(fin_mass(fillet_radius_m=0.005, fillet_material=mat(500.0)) - m0
                       - 3 * 500.0 * 2 * 0.005 ** 2 * (1 - math.pi / 4) * cr) < 1e-9}
    out["cross_sections"] = {
        "square": abs(m0 - 3 * DENSITY * t * a) < 1e-9,
        "rounded": abs(fin_mass(cross_section="rounded") - 3 * DENSITY * (t * a - t * t * (1 - math.pi / 4) * sp)) < 1e-9,
        "airfoil": abs(fin_mass(cross_section="airfoil") - 3 * DENSITY * fins.NACA_KAPPA * t * a) < 1e-9
                   and 0.684 < fins.NACA_KAPPA < 0.686}
    s = airfoil.parse_dat(_naca_dat("selig"))
    le = airfoil.parse_dat(_naca_dat("lednicer"))
    bad = 0
    for junk in ("only a name\n", "x\n0 0\n1 1\n", "NACA\n1 2 3\n4 5 6\n7 8 9\n", "N\n3. 9.\n\n0 0\n1 0\n0.5 0.1\n", b"\x00" * 2_000_000):
        try:
            airfoil.parse_dat(junk)
        except airfoil.AirfoilError:
            bad += 1
    out["airfoil"] = {"selig": s["format"] == "selig" and abs(s["thickness_ratio"] - 0.12) < 2e-3 and abs(s["kappa"] - fins.NACA_KAPPA) < 5e-3,
                      "lednicer": le["format"] == "lednicer" and abs(le["kappa"] - s["kappa"]) < 1e-3,
                      "malformed_refused": bad == 5, "kappa_selig": s["kappa"], "kappa_naca": fins.NACA_KAPPA}
    return out


def _examples_cached():
    global _EX
    try:
        return _EX
    except NameError:
        _EX = examples()
        return _EX


def m_fuzz() -> dict:
    import tempfile
    import t11_fuzz_ork as fz
    from rocketstudio.design import checks, massprops, ork
    rng = random.Random(11)
    seeds = [(n, d, ork.read_xml_bytes(d)) for n, d in _examples_cached()]
    res = {"inputs": 0, "accepted": 0, "typed_errors": 0, "other_exceptions": 0, "timeouts": 0, "slowest_s": 0.0, "example": ""}
    while res["inputs"] < 1200:
        name, data, xml = seeds[res["inputs"] % len(seeds)]
        inp = fz.mutate(data, xml, rng)
        t = time.perf_counter()
        try:
            d = ork.import_ork(inp, name)
            r = massprops.compute(d)
            checks.check(d)
            if not all(math.isfinite(v) for v in [r["structure"]["mass_kg"], *r["structure"]["cg_m"]]):
                raise RuntimeError("non-finite mass properties")
            res["accepted"] += 1
        except ork.OrkError:
            res["typed_errors"] += 1
        except Exception as e:  # noqa: BLE001 - a crash is what fuzzing looks for
            res["other_exceptions"] += 1
            if not res["example"]:
                res["example"] = f"{name}: {type(e).__name__}: {str(e)[:120]}"
                (LOGS / "fuzz_crash.ork").parent.mkdir(parents=True, exist_ok=True)
                (LOGS / "fuzz_crash.bin").write_bytes(inp[:5_000_000])
        dt = time.perf_counter() - t
        res["slowest_s"] = max(res["slowest_s"], dt)
        res["timeouts"] += dt > 2.0
        res["inputs"] += 1
    host = {}
    tmp = Path(tempfile.gettempdir())
    for k, data in fz.hostile().items():
        before = {p.name for p in tmp.iterdir()} | {p.name for p in Path.cwd().iterdir()}
        try:
            ork.import_ork(data, k)
            refused, code = False, None
        except ork.OrkError as e:
            refused, code = True, e.code
        except Exception as e:  # noqa: BLE001
            refused, code = False, f"crash {type(e).__name__}"
        after = {p.name for p in tmp.iterdir()} | {p.name for p in Path.cwd().iterdir()}
        host[k] = {"refused": refused, "code": code, "wrote_files": bool(after - before)}
    res["hostile"] = host
    return res


def m_coverage() -> dict:
    import xml.etree.ElementTree as ET
    from rocketstudio.design import ork
    table = ork.coverage_table()
    seen: dict[str, int] = {}
    unwarned = []
    for name, data in _examples_cached():
        root = ET.fromstring(ork.read_xml_bytes(data))
        d = ork.import_ork(data, name)
        for tag, path, comp in ork.iter_paths(root.find("rocket")):
            key = f"{tag}/{path}"
            seen[key] = seen.get(key, 0) + 1
            st = ork.status(tag, path)[0]
            if st == "unsupported" and not any(path in w and comp in w for w in d["warnings"]):
                unwarned.append(f"{name}: {key}")
    paths = {}
    for key in sorted(set(seen) | set(table)):
        tag, path = key.split("/", 1)
        s, why = ork.status(tag, path)
        paths[key] = {"status": s, "why": why, "count_in_examples": seen.get(key, 0)}
    write_coverage_md(paths, seen)
    return {"paths": paths, "seen_in_examples": sorted(seen), "unsupported_met_without_warning": unwarned,
            "known_paths": len(table)}


def write_coverage_md(paths: dict, seen: dict) -> None:
    lines = ["# .ork coverage (RQ12, T11)", "",
             "Every element and attribute path of the `<rocket>` tree in the 17 OpenRocket 24.12 example files, and every",
             "other path the importer knows, with what the importer does with it. Status: **used** (in T11's model and numbers),",
             "**read-only** (kept in the design for a later module), **ignored** (not imported, reason given), **unsupported**",
             "(the import warns, naming the field and the component). A path not in this table is treated as unsupported.",
             "Generated by `tools/run_T11.py engine` from `rocketstudio.design.ork.COVERAGE`.", "",
             f"Paths seen in the examples: {len(seen)}; known to the importer: {len(paths)}.", "",
             "Not imported at all: the `<simulations>` block (launch conditions, stored flight data) and `<photostudio>`;",
             "T15 reads launch conditions from our own flight module.", "",
             "| Path | Status | In examples | Note |", "|---|---|---:|---|"]
    for k, v in paths.items():
        lines.append(f"| `{k}` | {v['status']} | {v['count_in_examples']} | {v['why']} |")
    unsup = [k for k, v in paths.items() if v["status"] == "unsupported"]
    lines += ["", f"Unsupported paths: {len(unsup)}" + (": " + ", ".join(f"`{u}`" for u in unsup) if unsup else ""), ""]
    (OUT / "ork_coverage.md").write_text("\n".join(lines), encoding="utf-8")


def _xml_counts(rk) -> dict:
    from rocketstudio.design import ork
    geo = mats = ovs = mot = rec = 0
    for el in rk.iter():
        if el.tag in ork.ORK_TYPES:
            t = ork.ORK_TYPES[el.tag]
            if t not in ("stage", "booster", "pod_set"):
                geo += 1
            if el.find("material") is not None:
                mats += 1
            if any((el.findtext(x) or "").strip() not in ("",) for x in ("overridemass", "overridecg", "overridecd")):
                ovs += 1
            if t in ("parachute", "streamer"):
                rec += 1
        if el.tag == "motormount":
            mot += len([m for m in el.findall("motor") if m.get("configid")])
    return {"geometry": geo, "materials": mats, "overrides": ovs, "motor_configs": mot, "recovery": rec}


def m_imports() -> dict:
    import xml.etree.ElementTree as ET
    from rocketstudio.design import ork
    rows = []
    for name, data in _examples_cached():
        try:
            d = ork.import_ork(data, name)
            rk = ET.fromstring(ork.read_xml_bytes(data)).find("rocket")
            xc = _xml_counts(rk)
            row = {"file": name, **{k: {"in_file": xc[k], "imported": d["counts"][k]} for k in xc}}
            un = d["unresolved_motors"]
            row["unresolved_motors"] = un
            row["unresolved_motors_warned"] = all(any(u in w for w in d["warnings"]) for u in un)
            row["warnings"] = len(d["warnings"])
            row["configurations"] = len(d["configurations"])
        except Exception as e:  # noqa: BLE001
            row = {"file": name, "error": f"{type(e).__name__}: {e}"[:200]}
        rows.append(row)
    return {"files": rows, "motor_lookup": "none (motors kept by name and warned; the laptop's library is not consulted)"}


def m_presets() -> dict:
    import tempfile
    from rocketstudio.design import presets
    P = presets.Presets()
    missing = sum(1 for r in P.records if not all(r.get(k) for k in ("manufacturer", "part_no", "type")))
    beh = {}
    hits = P.search("blue tube", "body_tube")
    beh["search"] = bool(hits) and all(all(w in f"{h['manufacturer']} {h['part_no']} {h['description']}".lower() for w in ("blue", "tube"))
                                       for h in hits) and not P.search("zzzz-no-such-part")
    dia = 0.0254 * 1.274
    dh = P.search(type_="body_tube", diameter_m=dia, tol_m=0.0003)
    beh["diameter_filter"] = bool(dh) and all(abs(h["outer_diameter_m"] - dia) <= 0.0003 for h in dh)
    target = hits[0]
    orc = ("<?xml version='1.0' encoding='UTF-8'?>\n<!-- user test file -->\n<OpenRocketComponent><Version>0.1</Version><Materials>"
           "<Material UnitsOfMeasure='kg/m3'><Name>Test fibre</Name><Density>1111.0</Density><Type>BULK</Type></Material></Materials>"
           f"<Components><BodyTube><Manufacturer>{target['manufacturer']}</Manufacturer><PartNumber>{target['part_no']}</PartNumber>"
           "<Description>USER COPY</Description><Material Type='BULK'>Test fibre</Material><InsideDiameter Unit='mm'>29.21</InsideDiameter>"
           "<OutsideDiameter Unit='mm'>32.36</OutsideDiameter><Length Unit='in'>12</Length></BodyTube></Components></OpenRocketComponent>\n")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "mine.orc"
        p.write_text(orc, encoding="utf-8")
        new = time.time()
        os.utime(p, (new, new))
        P2 = presets.Presets(user_dirs=[td])
        r2 = next(r for r in P2.records if r["part_no"] == target["part_no"] and r["type"] == "body_tube")
        beh["user_folder_read"] = P2.counts["user_files"] == 1 and P2.counts["user"] == 1
        beh["newer_user_wins"] = r2["description"] == "USER COPY" and r2["material"]["density"] == 1111.0
        old = time.mktime((2001, 1, 1, 0, 0, 0, 0, 0, -1))
        os.utime(p, (old, old))
        P3 = presets.Presets(user_dirs=[td])
        r3 = next(r for r in P3.records if r["part_no"] == target["part_no"] and r["type"] == "body_tube")
        beh["newer_bundled_wins"] = r3["description"] == target["description"]
        (Path(td) / "broken.orc").write_text("<OpenRocketComponent><Components><BodyTube>", encoding="utf-8")
        P4 = presets.Presets(user_dirs=[td])
        beh["malformed_skipped_warned"] = any("broken.orc" in w for w in P4.warnings) and P4.counts["user_files"] == 1
    return {"bundled_count": P.counts["bundled"], "unique": len(P.records), "parse_errors": P.parse_errors, "missing_fields": missing,
            "by_type": {t: sum(1 for r in P.records if r["type"] == t) for t in sorted({r["type"] for r in P.records})},
            "behaviour": beh}


def _project_roundtrip(design: dict) -> bool:
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.io import project_file
    p = new_project("t11", created_utc="2026-11-15T00:00:00Z")
    p.modules["design"] = ModuleData(inputs=design)
    a = project_file.dumps(p)
    b = project_file.dumps(project_file.loads(a))
    return a == b


def m_materials() -> dict:
    import xml.etree.ElementTree as ET
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.design import model, ork
    from rocketstudio.io import project_file
    custom = {"name": "My carbon layup", "type": "bulk", "density": 1543.21, "source": "weighed by me"}
    d = rocket_with({"type": "body_tube", "name": "BT", "length_m": 0.3, "outer_radius_m": 0.03, "thickness_m": 0.001, "material": custom})
    p = new_project("t11")
    p.modules["design"] = ModuleData(inputs=d)
    q = project_file.loads(project_file.dumps(p))
    kept = q.modules["design"].inputs["rocket"]["children"][0]["children"][0]["material"] == custom
    ok, n = True, 0
    for name, data in _examples_cached():
        dd = ork.import_ork(data, name)
        rk = ET.fromstring(ork.read_xml_bytes(data)).find("rocket")
        by_id = {c["id"]: c for c, _ in model.walk(dd["rocket"])}
        for el in rk.iter():
            m = el.find("material")
            cid = el.findtext("id")
            if m is None or cid is None or el.tag not in ork.ORK_TYPES:
                continue
            c = by_id.get(cid.strip())
            n += 1
            if c is None or abs(c["material"]["density"] - float(m.get("density"))) > 0 or c["material"]["type"] != m.get("type"):
                ok = False
    return {"custom_kept_in_project": kept, "ork_density_kept": ok and n > 0, "ork_materials_checked": n}


def m_overrides() -> dict:
    from rocketstudio.design import massprops, ork
    base = lambda **ov: rocket_with(
        {"type": "nose_cone", "name": "N", "length_m": 0.1, "aft_radius_m": 0.02, "thickness_m": 0.002, "material": mat()},
        {"type": "body_tube", "name": "BT", "length_m": 0.4, "outer_radius_m": 0.02, "thickness_m": 0.001, "material": mat(),
         "children": [{"type": "mass_component", "name": "Avionics", "mass_kg": 0.05, "packed_length_m": 0.04, "packed_radius_m": 0.015,
                       "position": {"method": "top", "offset": 0.1}, "overrides": ov.get("child", {})}],
         "overrides": ov.get("tube", {})})
    s0 = massprops.compute(base())["structure"]
    rows0 = {r["name"]: r for r in massprops.compute(base())["components"]}
    tube_own = rows0["BT"]["own_mass_kg"]
    out = {}
    s = massprops.compute(base(tube={"mass_kg": 0.2}))["structure"]
    out["mass_component"] = abs(s["mass_kg"] - (s0["mass_kg"] - tube_own + 0.2)) < 1e-12
    s = massprops.compute(base(tube={"mass_kg": 0.3, "mass_subtree": True}))["structure"]
    nose = rows0["N"]["own_mass_kg"]
    out["mass_subtree"] = abs(s["mass_kg"] - (nose + 0.3)) < 1e-12
    s = massprops.compute(base(child={"cg_m": 0.0}))["structure"]
    m_av = 0.05
    out["cg_component"] = abs(s["cg_m"][0] * s["mass_kg"] - (s0["cg_m"][0] * s0["mass_kg"] - m_av * (0.1 + 0.1 + 0.02) + m_av * (0.1 + 0.1))) < 1e-9
    s = massprops.compute(base(tube={"cg_m": 0.25, "cg_subtree": True}))["structure"]
    sub = s0["mass_kg"] - nose
    out["cg_subtree"] = abs(s["cg_m"][0] * s["mass_kg"] - (rows0["N"]["own_cg_x_m"] * nose + sub * (0.1 + 0.25))) < 1e-9
    d = base(tube={"cd": 0.55, "cd_subtree": True})
    out["cd_stored"] = d["rocket"]["children"][0]["children"][1]["overrides"]["cd"] == 0.55
    st = base()
    st["rocket"]["children"][0]["overrides"] = {**st["rocket"]["children"][0]["overrides"], "mass_kg": 1.0, "mass_subtree": True}
    s = massprops.compute(st)["structure"]
    out["stage_override"] = abs(s["mass_kg"] - 1.0) < 1e-12 and abs(s["cg_m"][0] - s0["cg_m"][0]) < 1e-12
    applied = True
    n = 0
    for name, data in _examples_cached():
        dd = ork.import_ork(data, name)
        rows = massprops.compute(dd)["components"]
        want = sum(1 for c in _walk(dd["rocket"]) if c["overrides"]["mass_kg"] is not None or c["overrides"]["cg_m"] is not None)
        got = sum(1 for r in rows if r["override"])
        n += want
        applied &= want == got
    out["examples_applied"] = applied and n > 0
    out["example_overrides"] = n
    return out


def _walk(c):
    yield c
    for k in c["children"]:
        yield from _walk(k)


def _ref_files() -> dict:
    ref = jload(OUT / "or_reference.json") or {}
    return {f["file"]: f for f in ref.get("files", [])}


def m_inertia() -> dict:
    import numpy as np
    from rocketstudio.design import ork
    refs = _ref_files()
    rows = []
    for name, data in _examples_cached():
        d = ork.import_ork(data, name)
        mot = _ref_motors(d, refs.get(name))
        from rocketstudio.design import massprops
        r = massprops.compute(d, mot or None)
        t = r.get("launch") or r["structure"]
        I = np.array(t["inertia_kgm2"])
        ev = np.linalg.eigvalsh(I)
        tri = all(ev[i] <= ev[(i + 1) % 3] + ev[(i + 2) % 3] + 1e-12 for i in range(3))
        row = {"file": name, "symmetric": bool(np.allclose(I, I.T, atol=1e-15, rtol=1e-12)), "positive_definite": bool(ev.min() > 0),
               "triangle": bool(tri), "rocketpy_keys": all(k in t["rocketpy_inertia"] for k in ("I11", "I22", "I33", "I12", "I13", "I23")),
               "ixx_roll": t["ixx_roll"], "iyy": t["iyy"], "with_motors": bool(mot)}
        cfg = _ref_default(refs.get(name))
        if cfg and mot:
            row["long_rel_or"] = (t["iyy"] - cfg["launch"]["iyy"]) / cfg["launch"]["iyy"]
            row["rot_rel_or"] = (t["ixx_roll"] - cfg["launch"]["ixx"]) / cfg["launch"]["ixx"]
        rows.append(row)
    return {"examples": rows, "note": "launch tensor with OpenRocket's motor data when the reference exists; vs OpenRocket reported only"}


def _ref_default(ref: dict | None) -> dict | None:
    """OpenRocket's selected configuration (round 3: it may be the motorless default, absent from getIds())."""
    if not ref:
        return None
    cs = ref.get("configs", [])
    return (next((c for c in cs if c.get("default")), None) or next((c for c in cs if c.get("id") == ref.get("default_config")), None)
            or (cs[0] if cs else None))


def _ref_motors(d: dict, ref: dict | None) -> dict:
    cfg = _ref_default(ref)
    if not cfg:
        return {}
    out = {}
    for m in cfg.get("motors", []):
        out[m["mount_id"]] = {"launch_mass_kg": m["launch_mass_kg"], "burnout_mass_kg": m["burnout_mass_kg"], "length_m": m["length_m"],
                              "launch_cg_m": m["launch_cg_from_front_m"], "burnout_cg_m": m["burnout_cg_from_front_m"],
                              "designation": m["designation"], "count": m["count"]}
    return out


def m_warnings() -> dict:
    from rocketstudio.design import checks, model

    def clean():
        return rocket_with(
            {"type": "nose_cone", "name": "Nose", "length_m": 0.12, "aft_radius_m": 0.02, "thickness_m": 0.002, "material": mat(),
             "aft_shoulder": {"radius": 0.0189, "length": 0.03, "thickness": 0.002, "capped": True}},
            {"type": "body_tube", "name": "Airframe", "length_m": 0.5, "outer_radius_m": 0.02, "thickness_m": 0.001, "material": mat(),
             "children": [
                 {"type": "inner_tube", "name": "Mount", "length_m": 0.1, "outer_radius_m": 0.01, "thickness_m": 0.0005, "material": mat(),
                  "position": {"method": "bottom", "offset": 0.0}, "motor_mount": {"overhang_m": 0.005}},
                 {"type": "centering_ring", "name": "Ring", "length_m": 0.003, "material": mat(), "position": {"method": "bottom", "offset": -0.01}},
                 {"type": "trapezoid_fins", "name": "Fins", "fin_count": 3, "root_chord_m": 0.06, "tip_chord_m": 0.03, "sweep_m": 0.02,
                  "span_m": 0.04, "thickness_m": 0.002, "material": mat(), "position": {"method": "bottom", "offset": 0.0}},
                 {"type": "parachute", "name": "Chute", "diameter_m": 0.4, "packed_length_m": 0.05, "packed_radius_m": 0.015,
                  "material": mat(0.05, "surface"), "line_material": mat(0.001, "line"), "position": {"method": "top", "offset": 0.05}}]})

    def bt(d):
        return d["rocket"]["children"][0]["children"][1]

    def kid(d, name):
        return next(c for c in bt(d)["children"] if c["name"] == name)

    cases = []

    def case(label, code, mutate, names):
        d = clean()
        mutate(d)
        w = [x for x in checks.check(d) if x["code"] == code]
        cases.append({"case": label, "code": code, "warned": bool(w),
                      "names_all": bool(w) and all(all(n in x["message"] and n in x["names"] for n in names) for x in w[:1]),
                      "message": w[0]["message"] if w else None})

    case("radius step", "RADIUS_STEP", lambda d: bt(d).update(outer_radius_m=0.025), ["Nose", "Airframe"])
    case("shoulder too wide", "SHOULDER_FIT", lambda d: d["rocket"]["children"][0]["children"][0]["aft_shoulder"].update(radius=0.0195),
         ["Nose", "Airframe"])
    case("inner tube too wide", "INNER_TOO_WIDE", lambda d: kid(d, "Mount").update(outer_radius_m=0.025), ["Mount", "Airframe"])
    case("ring outside the tube", "OUTSIDE_PARENT", lambda d: kid(d, "Ring")["position"].update(offset=0.02), ["Ring", "Airframe"])
    case("fins past the end", "FINS_PAST_END", lambda d: kid(d, "Fins")["position"].update(offset=0.03), ["Fins", "Airframe"])
    case("wall as thick as radius", "WALL_THICKNESS", lambda d: kid(d, "Mount").update(thickness_m=0.01), ["Mount"])
    case("ring of no width", "RING_NO_WIDTH", lambda d: kid(d, "Ring").update(inner_radius_auto=False, inner_radius_m=0.03),
         ["Ring", "Airframe"])
    case("no material", "NO_MATERIAL", lambda d: kid(d, "Fins").update(material={"name": "", "type": "bulk", "density": 0.0, "source": ""}),
         ["Fins"])
    case("zero-length tube", "ZERO_SIZE", lambda d: bt(d).update(length_m=0.0), ["Airframe"])
    case("freeform outline crosses itself", "FIN_SELF_CROSS",
         lambda d: bt(d)["children"].append(model.normalize({"type": "freeform_fins", "name": "Bowtie", "fin_count": 3, "thickness_m": 0.002,
                                                             "material": mat(), "points": [[0, 0], [0.04, 0.03], [0.04, 0.0], [0.0, 0.03]],
                                                             "position": {"method": "bottom", "offset": -0.1}}, "body_tube")),
         ["Bowtie"])
    case("motor wider than its mount", "MOTOR_TOO_WIDE",
         lambda d: d["configurations"].append({"id": "c1", "name": "A", "mounts": {kid(d, "Mount")["id"]: {"designation": "X99", "diameter_m": 0.024, "length_m": 0.07}}}),
         ["Mount"])
    c0 = checks.check(clean())
    return {"cases": cases, "clean_design_warnings": len(c0), "clean_design_messages": [w["message"] for w in c0]}


def m_project() -> dict:
    import importlib
    from rocketstudio.core import pipeline, state
    from rocketstudio.core.modules import PROVIDERS, Registry, SolverOutput
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.design import module as dmod, ork
    n_ok = 0
    for name, data in _examples_cached():
        d = ork.import_ork(data, name)
        stored = {k: d[k] for k in ("schema", "rocket", "configurations", "source")}
        n_ok += _project_roundtrip(stored)
    reg = Registry()
    for mod in PROVIDERS:
        importlib.import_module(mod).register(reg)
    dmod.register(reg)
    for mid in ("aero", "recovery", "flight"):     # stand-ins for T12, T14, T15; the stale graph is the real one
        reg.register_solver(mid, lambda i, up, s, c: SolverOutput(values={"upstream": sorted(up)}), None, None)
    name, data = _examples_cached()[1]
    d = ork.import_ork(data, name)
    p = new_project("t11s")
    p.modules["design"] = ModuleData(inputs={k: d[k] for k in ("schema", "rocket", "configurations", "source")})
    for mid in ("aero", "recovery", "flight"):
        p.modules[mid] = ModuleData(inputs={})
    pipeline.solve(p, "flight", registry=reg)
    before = {m: state.status(p, m, reg) for m in ("design", "aero", "recovery", "flight")}
    inp = copy.deepcopy(p.modules["design"].inputs)
    tube = next(c for c in _walk(inp["rocket"]) if c["type"] == "body_tube")
    tube["length_m"] *= 1.1
    p.modules["design"] = ModuleData(inputs=inp)
    after = {m: state.status(p, m, reg) for m in ("design", "aero", "recovery", "flight")}
    return {"stored_at": "modules.design.inputs", "roundtrip_identical": n_ok == len(_examples_cached()),
            "examples_roundtripped": n_ok, "statuses_before": before, "statuses_after": after,
            "stale_after_design_change": sorted(m for m in ("aero", "recovery", "flight") if before[m] == "solved" and after[m] == "stale"),
            "solvers": "design: rocketstudio.design.module (registered here; T13 adds it to PROVIDERS); aero, recovery, flight stand-ins"}


def stage_engine() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    out: dict = {"source": SOURCE, "date": __import__("datetime").datetime.now().isoformat(timespec="seconds"), "code_hash": code_hash()}
    errors: dict = {}
    for name, fn in (("analytic", m_analytic), ("shapes", m_shapes), ("fins", m_fins), ("fuzz", m_fuzz), ("coverage", m_coverage),
                     ("imports", m_imports), ("presets", m_presets), ("materials", m_materials), ("overrides", m_overrides),
                     ("inertia", m_inertia), ("warnings", m_warnings), ("project", m_project)):
        _part(name, fn, out, errors)
    out["errors"] = errors
    out["examples"] = [n for n, _ in _examples_cached()]
    jdump(out, OUT / "engine.json")
    print(f"engine: {len(errors)} errors {list(errors)}")
    return 0 if not errors else 1


# ----------------------------------------------------------------------------- CERT-05

def stage_compare() -> int:
    from rocketstudio.design import massprops, ork
    refs = _ref_files()
    if not refs:
        print("compare: results/T11/or_reference.json missing (reference stage)")
        return 1
    rows, details = [], {}
    for name, data in _examples_cached():
        ref = refs.get(name)
        row = {"file": name, "sha256": hashlib.sha256(data).hexdigest()}
        try:
            if ref is None:
                raise ValueError("not in the reference")
            cfg = _ref_default(ref)
            d = ork.import_ork(data, name)
            mot = _ref_motors(d, ref)
            ours_cfg = next((c for c in d["configurations"] if c["id"] == cfg["id"]), None)
            r = massprops.compute(d, mot or None, ours_cfg["stages_active"] if ours_cfg else None)
            L = cfg["length_m"]
            for kind in ("structure", "launch"):
                ours = r.get(kind) or r["structure"]
                theirs = cfg[kind]
                row[kind] = {"ours_mass_kg": ours["mass_kg"], "or_mass_kg": theirs["mass_kg"],
                             "mass_rel": (ours["mass_kg"] - theirs["mass_kg"]) / theirs["mass_kg"],
                             "ours_cg_m": ours["cg_m"][0], "or_cg_m": theirs["cg_m"][0],
                             "cg_rel_length": (ours["cg_m"][0] - theirs["cg_m"][0]) / L}
            row["length_m"] = {"ours": r["length_m"], "or": L}
            row["motors"] = len(mot)
            # per component: ours (own, all instances) vs OpenRocket's component mass x instances
            byid = {c["id"]: c for c in ref.get("components", [])}
            comp = []
            for c in r["components"]:
                o = byid.get(c["id"])
                if o is None:
                    continue
                om = (o.get("component_mass_kg") or 0.0) * max(len(o.get("instances") or []), 1)
                comp.append({"name": c["name"], "type": c["type"], "ours_kg": c["own_mass_kg"], "or_kg": om,
                             "ours_cg": c["own_cg_x_m"], "or_instances": len(o.get("instances") or []), "ours_instances": c["instances"]})
            details[name] = comp
        except Exception as e:  # noqa: BLE001
            row["error"] = f"{type(e).__name__}: {e}"[:200]
        rows.append(row)
    jdump({"source": SOURCE, "date": __import__("datetime").datetime.now().isoformat(timespec="seconds"), "code_hash": code_hash(),
           "rows": rows, "configuration": "OpenRocket's default configuration; OpenRocket's motor masses, lengths and CGs as data"},
          OUT / "cert05.json")
    jdump(details, LOGS / "cert05_components.json")
    for r in rows:
        if "error" in r:
            print(f"{r['file']}: ERROR {r['error']}")
        else:
            print(f"{r['file'][:36]:36s} struct m {r['structure']['mass_rel'] * 100:+.3f} % cg {r['structure']['cg_rel_length'] * 100:+.3f} %L | "
                  f"launch m {r['launch']['mass_rel'] * 100:+.3f} % cg {r['launch']['cg_rel_length'] * 100:+.3f} %L")
    return 0


# ----------------------------------------------------------------------------- report

def stage_report() -> int:
    h = code_hash()
    m = {"task": "T11", "source": SOURCE, "code_hash": h, "date": __import__("datetime").datetime.now().isoformat(timespec="seconds")}
    for name in ("engine.json", "cert05.json", "or_reference.json"):
        d = jload(OUT / name) or {}
        m[name] = {"source": d.get("source"), "date": d.get("date"), "code_hash": d.get("code_hash")}
    jdump(m, OUT / "metrics.json")
    py = os.environ.get("ROCKET_PYTHON") or sys.executable
    p = subprocess.run([py, "-I", str(ROOT / "tools" / "verify_T11.py")], capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [f"# T11 results ({SOURCE}, {m['date']})", "", f"code hash {h[:12]}", "", "| Check | Result |", "|---|---|"]
    for ln in p.stdout.splitlines():
        if ln.startswith("[PASS]") or ln.startswith("[FAIL]"):
            res, rest = ln[1:5], ln[7:]
            lines.append(f"| {rest.replace('|', '/')} | {res} |")
    lines += ["", (p.stdout.strip().splitlines() or ["verify_T11: not run"])[-1]]
    (OUT / "summary.md").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
    print("\n".join(lines))
    return 0


STAGES = {"env": stage_env, "reference": stage_reference, "engine": stage_engine, "compare": stage_compare, "report": stage_report}


def main(argv: list[str]) -> int:
    # a Windows console in cp1252 cannot print every character OpenRocket's log holds (T17 laptop run 2: U+FFFD crashed the
    # reference stage after the tool had finished); the logs on disk stay UTF-8
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    if len(argv) != 2 or argv[1] not in STAGES:
        print(f"usage: run_T11.py {{{'|'.join(STAGES)}}}")
        return 2
    return STAGES[argv[1]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
