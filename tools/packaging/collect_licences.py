"""Collect the licence files of everything the app ships (T2; T18 HLP-04; NOTICE.md).

Python: a distribution counts as bundled when one of its top-level modules was imported by the engines (tools/packaging/
probe_imports.py output). Its LICENSE/COPYING/NOTICE/AUTHORS files are copied from the installed dist-info to <out>/python/<dist>/.
T18 adds, into the same folder the installer ships as licenses/ (tauri.conf.json):
  ui/<package>/        the licence file of every vendored UI package that ships (app/ui/shell/vendor/manifest.json)
  fonts/<font>/        the OFL texts of Inter and JetBrains Mono (UI and report fonts)
  data/openrocket-database/   its Apache-2.0 LICENSE with its README and SNAPSHOT notes (the .orc file headers stay in the files)
  standard/            the full texts other licences refer to (GPL-3.0 for the LGPL-3.0, Apache-2.0, MPL-2.0, CC0-1.0; data/licences)
  python/simplekml/source/    the simplekml source the bundle runs (LGPL-3.0 section 4: the source accompanies the library)
  rust/                written by tools/packaging/collect_crate_licences.py (Tauri and the other crates linked into the shell)
and <out>/licences_index.json: every entry (name, version, kind, declared licence, family, files, notices, source offer), which
the sidecar's About reads (rocketstudio.help.licences). Our own LICENSE and NOTICE.md go to <out>/; <out>/INDEX.md is the
human-readable list.
Usage: python tools/packaging/collect_licences.py <probe_modules.json> <out_dir> <summary.json>
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LICENCE_FILE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", re.I)
UI = ROOT / "app" / "ui" / "shell"
# docs/licences.md rows that cover a transitive distribution as a family (name -> the row's component)
FAMILY = {"annotated-types": "pydantic", "typing-inspection": "pydantic", "pydantic_core": "pydantic", "typing_extensions": "pydantic",
          "cycler": "matplotlib", "fonttools": "matplotlib", "kiwisolver": "matplotlib", "pyparsing": "matplotlib",
          "python-dateutil": "matplotlib", "contourpy": "matplotlib", "packaging": "matplotlib", "setuptools": "PyInstaller",
          "urllib3": "requests", "idna": "requests", "charset-normalizer": "requests", "certifi": "requests"}
SIMPLEKML_OFFER = ("simplekml {version} is licensed under the GNU Lesser General Public License version 3 or later (LGPL-3.0-or-later). "
                   "The app does not modify it. Its complete source, the same files the app runs, is in this app's folder under "
                   "licenses\\python\\simplekml\\source, and the app loads it from the separately replaceable files in "
                   "sidecar\\_internal\\simplekml, so you may replace them with a modified version. The source is also published on "
                   "PyPI (pypi.org/project/simplekml, version {version}). For three years from this release we will also send the same "
                   "source on request to anyone who asks through the project's issue tracker. The LGPL-3.0 text and the GPL-3.0 text "
                   "it refers to are shown here and shipped in licenses\\python\\simplekml and licenses\\standard.")


def python_rows(mods: set[str], out: Path) -> tuple[list[dict], list[str]]:
    tops = {m.split(".")[0] for m in mods}
    by_dist: dict[str, set[str]] = {}
    for top, dists in metadata.packages_distributions().items():
        if top in tops:
            for d in dists:
                by_dist.setdefault(d, set()).add(top)
    rows, missing = [], []
    for name in sorted(by_dist, key=str.lower):
        dist = metadata.distribution(name)
        meta = dist.metadata
        lic = meta.get("License-Expression") or meta.get("License") or ""
        if not lic or len(lic) > 80:
            cls = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
            lic = "; ".join(cls) or (lic[:80] + "..." if lic else "not declared")
        copied = []
        for f in dist.files or []:
            fn = Path(str(f)).name
            if (LICENCE_FILE.search(fn) or "/licenses/" in str(f).replace("\\", "/")) and not fn.endswith((".py", ".pyc")):
                src = Path(dist.locate_file(f))
                if src.is_file():
                    dst = out / "python" / name / fn
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    copied.append(f"python/{name}/{fn}")
        if not copied:
            missing.append(name)
        row = {"name": name, "version": dist.version, "kind": "python", "licence": lic, "files": sorted(set(copied)),
               "modules": sorted(by_dist[name]), "family": FAMILY.get(name, "")}
        if name.lower() == "simplekml":
            src_dir = out / "python" / name / "source"
            for f in dist.files or []:
                if str(f).endswith(".py") and str(f).replace("\\", "/").startswith("simplekml/"):
                    dst = src_dir / Path(str(f))
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(Path(dist.locate_file(f)), dst)
            row["source_offer"] = SIMPLEKML_OFFER.format(version=dist.version)
            row["extra_files"] = ["standard/LGPL-3.0.txt", "standard/GPL-3.0.txt"]
            row["source_dir"] = f"python/{name}/source"
        if name.lower() == "coolprop":
            # T19 (ADR-019 decision 1): the libraries compiled into CoolProp's binary ship their texts beside CoolProp's own
            # (data/licences/coolprop, copied from CoolProp v8.0.0), and its LICENSE at the tag when the wheel carries none
            extra = []
            for f in sorted((ROOT / "data" / "licences" / "coolprop").glob("*.txt")):
                dst = out / "python" / name / f.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                extra.append(f"python/{name}/{f.name}")
            # header-only-NOTICES.txt names Eigen (MPL-2.0) and where its source is; the licence text ships under standard/
            row["extra_files"] = extra + ["standard/MPL-2.0.txt"]
            if not copied:
                row["files"] = [e for e in extra if "CoolProp" in e]
                if row["files"] and name in missing:
                    missing.remove(name)
            row["use"] = "N2O properties for the hybrid motor (Lemmon and Span 2006); compiled with miniz 3.1.1 (MIT), incbin (Unlicense) and the header-only libraries in header-only-NOTICES.txt"
        if name.lower() == "pyserial" and not copied:
            # T30a (ADR-035 decision 6): the wheel carries no licence file; the text is LICENSE.txt of the 3.5 sdist (data/licences/pyserial)
            for f in sorted((ROOT / "data" / "licences" / "pyserial").glob("*.txt")):
                dst = out / "python" / name / f.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                row["files"].append(f"python/{name}/{f.name}")
            if row["files"]:
                missing.remove(name)
            row["use"] = "opens the serial port of a flight computer on the bench (its handlers for network addresses are not shipped)"
        rows.append(row)
    return rows, missing


def ui_rows(out: Path) -> list[dict]:
    man = json.loads((UI / "vendor" / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for p in man.get("packages") or []:
        use = str(p.get("use", ""))
        if "not in the installer" in use or "benchmark" in use:
            continue
        files = []
        lf = UI / str(p.get("licence_file") or "")
        if lf.is_file():
            dst = out / "ui" / p["name"] / lf.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(lf, dst)
            files.append(f"ui/{p['name']}/{lf.name}")
        for extra in ("NOTICE", "SOURCE.md"):
            ef = lf.parent / extra
            if ef.is_file():
                shutil.copy2(ef, out / "ui" / p["name"] / extra)
                files.append(f"ui/{p['name']}/{extra}")
        kind = "font" if p["name"] in ("Inter", "JetBrains Mono") else "ui"
        rows.append({"name": p["name"], "version": str(p.get("version")), "kind": kind, "licence": p.get("licence"), "files": files,
                     "use": use, "family": ""})
    # the report fonts (TTF subsets embedded in every PDF) carry the same OFL texts
    fonts = ROOT / "engine" / "rocketstudio" / "reports" / "fonts"
    for name, f in (("Inter", "OFL-Inter.txt"), ("JetBrains Mono", "OFL-JetBrainsMono.txt")):
        r = next((x for x in rows if x["name"] == name), None)
        if r is not None and (fonts / f).is_file():
            dst = out / "fonts" / name / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fonts / f, dst)
            r["files"].append(f"fonts/{name}/{f}")
            r["use"] = (r.get("use") or "") + "; report fonts (TTF subsets embedded in the PDFs)"
    return rows


def data_rows(out: Path, tc_bundle: Path | None = None) -> list[dict]:
    db = ROOT / "data" / "parts" / "openrocket-database"
    files, notices = [], []
    for f in ("LICENSE", "README.md", "SNAPSHOT.md"):
        if (db / f).is_file():
            dst = out / "data" / "openrocket-database" / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(db / f, dst)
            (files if f == "LICENSE" else notices).append(f"data/openrocket-database/{f}")
    snap = (db / "SNAPSHOT.md").read_text(encoding="utf-8") if (db / "SNAPSHOT.md").is_file() else ""
    m = re.search(r"\b([0-9a-f]{7,40})\b", snap)
    rows = [{"name": "openrocket-database", "version": f"commit {m.group(1)[:7]}" if m else "snapshot", "kind": "data", "licence": "Apache-2.0",
             "files": files, "notices": notices, "use": "parts presets and materials (unmodified .orc files; their headers kept)", "family": ""}]
    # T18 (MOT-07, ADR-010 amendment 2): the ThrustCurve.org snapshot, when this build ships one (build/thrustcurve_bundle)
    tcb = tc_bundle or ROOT / "build" / "thrustcurve_bundle"
    if (tcb / "BUNDLE.json").is_file() and (tcb / "PERMISSION.txt").is_file():
        import json as _json
        info = _json.loads((tcb / "BUNDLE.json").read_text(encoding="utf-8"))
        lc = info.get("licence_counts") or {}
        text = ("ThrustCurve.org motor database: thrust curves and motor data from ThrustCurve.org (" + str(info.get("site", "")) + "),\n"
                "shipped with this app with ThrustCurve.org's written permission (" + str((info.get("permission") or {}).get("decision", "")) + ").\n"
                f"Snapshot {info.get('snapshot_utc')}: {info.get('files')} files, {info.get('records')} motors.\n\n"
                "Each file keeps the licence class its contributor chose on ThrustCurve.org, shown with the motor in the Motor Library: "
                + ", ".join(f"{k} {v}" for k, v in sorted(lc.items())) + ".\n"
                "Files marked Other or Unknown are for your own use; do not redistribute them.\n\n"
                "ThrustCurve.org's permission, as recorded:\n\n" + (tcb / "PERMISSION.txt").read_text(encoding="utf-8").strip() + "\n")
        dst = out / "data" / "thrustcurve" / "LICENSE.txt"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8")
        rows.append({"name": "ThrustCurve.org motor database", "version": f"snapshot {str(info.get('snapshot_utc'))[:10]}", "kind": "data",
                     "licence": "Bundled with ThrustCurve.org's written permission; per-file licence classes kept",
                     "files": ["data/thrustcurve/LICENSE.txt"], "notices": [],
                     "use": "the commercial motors in the Motor Library without a download (MOT-07)", "family": ""})
    return rows


def standard_texts(out: Path) -> list[str]:
    got = []
    for f in sorted((ROOT / "data" / "licences").glob("*.txt")):
        dst = out / "standard" / f.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dst)
        got.append(f"standard/{f.name}")
    return got


def main(probe_path: Path, out: Path, summary_path: Path) -> int:
    mods = set(json.loads(probe_path.read_text(encoding="utf-8"))["modules"])
    rust = out / "rust"
    keep_rust = None
    if rust.is_dir():                                      # collect_crate_licences.py may have run first: keep its output
        keep_rust = out.parent / (out.name + "_rust_keep")
        if keep_rust.exists():
            shutil.rmtree(keep_rust)
        shutil.move(str(rust), keep_rust)
    old_index = {}
    if (out / "licences_index.json").is_file():
        old_index = json.loads((out / "licences_index.json").read_text(encoding="utf-8"))
    if out.exists():
        shutil.rmtree(out)
    (out / "python").mkdir(parents=True)
    if keep_rust is not None:
        shutil.move(str(keep_rust), rust)
    shutil.copy2(ROOT / "LICENSE", out / "LICENSE")
    shutil.copy2(ROOT / "NOTICE.md", out / "NOTICE.md")
    rows, missing = python_rows(mods, out)
    std = standard_texts(out)
    other = ui_rows(out) + data_rows(out)
    rust_rows = [r for r in old_index.get("entries") or [] if r.get("kind") == "rust"] if keep_rust is not None else []
    lines = ["# Third-party licences", "", "Generated by tools/packaging/collect_licences.py from the build venv. See NOTICE.md.", "",
             "| Name | Kind | Version | Declared licence | Files |", "|---|---|---|---|---|"]
    lines += [f"| {r['name']} | {r['kind']} | {r['version']} | {r['licence']} | {', '.join(r['files']) or 'NONE FOUND'} |"
              for r in rows + other + rust_rows]
    (out / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    index = {"generated_by": "tools/packaging/collect_licences.py", "standard": std, "entries": rows + other + rust_rows}
    (out / "licences_index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    summary = {"distributions": len(rows), "without_licence_file": missing, "rows": rows,
               "ui_fonts_data": [{k: r[k] for k in ("name", "version", "kind", "licence", "files")} for r in other], "standard": std}
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print(f"{len(rows)} bundled distributions; licence files missing for: {missing or 'none'}; "
          f"{len(other)} UI packages, fonts and data sets; {len(std)} standard texts; {len(rust_rows)} crates kept")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])))
