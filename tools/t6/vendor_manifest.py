"""Write app/ui/shell/vendor/manifest.json: the pin of every vendored UI file (verify_T6 V1).

Each package: name and version as in docs/licences.md, the upstream tag and commit the files were
taken from (anonymous git read of the public repository at that tag), its licence file, and the
SHA-256 of every file. Usage: python tools/t6/vendor_manifest.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "app" / "ui" / "shell"
PACKAGES = [
    {"name": "uPlot", "version": "1.6.32", "repo": "github.com/leeoniya/uPlot", "tag": "1.6.32",
     "commit": "e995b061e9fc5476a6d862cd2fb2ebc7452ca012", "licence": "MIT", "dir": "vendor/uplot",
     "licence_file": "vendor/uplot/LICENSE", "use": "UX-C10 line/time/scatter plots (ADR-008); shipped",
     "files": ["uPlot.iife.min.js", "uPlot.min.css"]},
    {"name": "Plotly.js", "version": "4.2.0", "repo": "github.com/plotly/plotly.js", "tag": "v4.2.0",
     "commit": "ce073960f61a84eef3eafcef9f07c5ad0065acd9", "licence": "MIT", "dir": "vendor/plotly",
     "licence_file": "vendor/plotly/LICENSE", "use": "field plots: Isp(O/F, Pc) heat map on the Propellants page (ADR-008, T7); shipped",
     "files": ["plotly-cartesian.min.js"]},
    {"name": "Apache ECharts", "version": "6.1.0", "repo": "github.com/apache/echarts", "tag": "6.1.0",
     "commit": "c5a48f5f97d23e5379720870b8444cd05b50ffb4", "licence": "Apache-2.0", "dir": "vendor/echarts",
     "licence_file": "vendor/echarts/LICENSE", "use": "benchmark candidate (A8); not in the installer",
     "files": ["echarts.min.js", "NOTICE"]},
    {"name": "Inter", "version": "v4.1", "repo": "github.com/rsms/inter", "tag": "v4.1",
     "commit": "e3a3d4c57d5ecc01453a575621882a384c1995a3", "licence": "OFL-1.1", "dir": "vendor/inter",
     "licence_file": "vendor/inter/OFL.txt", "use": "UI text font (UX-T6, UI-03); shipped",
     "files": ["Inter-Regular.woff2", "Inter-Medium.woff2", "Inter-SemiBold.woff2"]},
    {"name": "JetBrains Mono", "version": "v2.304", "repo": "github.com/JetBrains/JetBrainsMono", "tag": "v2.304",
     "commit": "cd5227bd1f61dff3bbd6c814ceaf7ffd95e947d9", "licence": "OFL-1.1", "dir": "vendor/jetbrains-mono",
     "licence_file": "vendor/jetbrains-mono/OFL.txt", "use": "numbers, units, IDs (UX-T6, UI-03); shipped",
     "files": ["JetBrainsMono-Regular.woff2", "JetBrainsMono-Medium.woff2", "JetBrainsMono-SemiBold.woff2"]},
    {"name": "Lucide icons", "version": "1.69.0", "repo": "github.com/lucide-icons/lucide", "tag": "1.69.0",
     "commit": "91a1359b5ea235f620ba3a9682015ab8d6ada3af", "licence": "ISC (+ MIT for Feather-derived icons)",
     "dir": "vendor/lucide", "licence_file": "vendor/lucide/LICENSE",
     "use": "icons (UI_SPEC 2.3, A9); icons.js generated from 92 SVGs by tools/t6/make_icons.py; shipped",
     "files": ["icons.js"]},
    # T17 (HLP-01, UX-HE1): equations in Help and Show calculation, rendered offline. Files from the v0.19.1 release asset
    # katex.tar.gz (github.com/KaTeX/KaTeX/releases/download/v0.19.1/katex.tar.gz, SHA-256 751e29ff...7bf7affe... see
    # vendor/katex/SOURCE.md); the LICENSE from the tag's tree (commit 8000fbd). Only the woff2 fonts ship: the CSS lists woff2
    # first and WebView2 never asks for the woff/ttf fallbacks.
    {"name": "KaTeX", "version": "0.19.1", "repo": "github.com/KaTeX/KaTeX", "tag": "v0.19.1",
     "commit": "8000fbd4e29cca2c0cb1e88b745af3ed2f436b66", "licence": "MIT", "dir": "vendor/katex",
     "licence_file": "vendor/katex/LICENSE", "use": "equations in Help and Show calculation (HLP-01, HLP-02, UX-HE1; T17); shipped",
     "files": ["katex.min.js", "katex.min.css"] + [f"fonts/{n}-{s}.woff2" for n, ss in (
         ("KaTeX_AMS", ("Regular",)), ("KaTeX_Caligraphic", ("Bold", "Regular")), ("KaTeX_Fraktur", ("Bold", "Regular")),
         ("KaTeX_Main", ("Bold", "BoldItalic", "Italic", "Regular")), ("KaTeX_Math", ("BoldItalic", "Italic")),
         ("KaTeX_SansSerif", ("Bold", "Italic", "Regular")), ("KaTeX_Script", ("Regular",)), ("KaTeX_Size1", ("Regular",)),
         ("KaTeX_Size2", ("Regular",)), ("KaTeX_Size3", ("Regular",)), ("KaTeX_Size4", ("Regular",)),
         ("KaTeX_Typewriter", ("Regular",))) for s in ss]},
    # T31 (RPT-03, UX-F5, UX-CF5): writes the frames that WebCodecs encodes into .mp4 and .webm files, in the app window, without ffmpeg. The file is the npm package's own dist/bundles/mediabunny.min.mjs,
    # unchanged; its registry record names the commit of tag v1.66.8 (git ls-remote gives the same one). MPL-2.0: the source is the tag's tree; the notice is in docs/licences.md and NOTICE.md.
    {"name": "mediabunny", "version": "1.66.8", "repo": "github.com/Vanilagy/mediabunny", "tag": "v1.66.8",
     "commit": "4a470008c6ec73c0ae614d7446e84374f78770ac", "licence": "MPL-2.0", "dir": "vendor/mediabunny",
     "licence_file": "vendor/mediabunny/LICENSE", "use": "MP4 and WebM files of the video export (RPT-03; T31); loaded when a video is made; shipped",
     "files": ["mediabunny.min.mjs"]},
]


def main() -> int:
    out = {"description": "Pins of the vendored UI files (verify_T6 V1). Generated by tools/t6/vendor_manifest.py.",
           "packages": []}
    for p in PACKAGES:
        files = []
        for f in p["files"]:
            path = UI / p["dir"] / f
            files.append({"path": f"{p['dir']}/{f}", "bytes": path.stat().st_size,
                          "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        d = {k: v for k, v in p.items() if k not in ("files", "dir")}
        d["files"] = files
        d["bundle_bytes"] = sum(f["bytes"] for f in files if f["path"].endswith((".js", ".css")))
        out["packages"].append(d)
    (UI / "vendor" / "manifest.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(out['packages'])} packages, {sum(len(p['files']) for p in out['packages'])} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
