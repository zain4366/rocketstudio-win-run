"""contrast_check.py - WCAG 2.x contrast over every theme token pair (UI_SPEC 11 check 1, UX-A1, UI-07).

Reads the one token file, app/ui/shell/css/tokens.css, which defines four themes
(`:root[data-theme="dark|light|hc-dark|hc-light"]`) and per-theme accent overrides
(`:root[data-theme="..."][data-accent="blue|teal|violet|orange|green"]`, UX-T2). Every theme is
checked with every accent. Standard library only (runs in the cloud and on the laptop).

Pairs and thresholds (UX-A1: text >= 4.5:1, UI borders and plot lines >= 3:1):
  text  (>= 4.5)  text, text-muted, accent-text, success, warning, danger, info
                  on bg, surface-1, surface-2, surface-3
                  on-accent on accent and on accent-hover (primary button label)
  lines (>= 3.0)  border-strong (input, button and table outlines), accent (focus ring, active
                  markers), baseline, plot-1..plot-7 (UX-T4 palette), success/warning/danger/info
                  (state dots and badge icons) on bg, surface-1, surface-2
Reported without a threshold, with the reason (WCAG 2.2 exemptions, not a loosening of UX-A1):
  text-disabled on every background   SC 1.4.3 exempts text of inactive (disabled) controls
  border on every background          decorative separator between areas that already differ in
                                      fill; every interactive boundary uses border-strong (1.4.11)

Usage: python tools/contrast_check.py [--json out.json] [--css path]
Exit 0 and "contrast_check: PASS" only if every gated pair meets its threshold in every theme and
accent; the lowest text pair and the lowest line pair are printed either way.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = ROOT / "app" / "ui" / "shell" / "css" / "tokens.css"

THEMES = ("dark", "light", "hc-dark", "hc-light")
ACCENTS = ("blue", "teal", "violet", "orange", "green")
TEXT_MIN = 4.5
LINE_MIN = 3.0
BACKGROUNDS_TEXT = ("bg", "surface-1", "surface-2", "surface-3")
BACKGROUNDS_LINE = ("bg", "surface-1", "surface-2")
TEXT_TOKENS = ("text", "text-muted", "accent-text", "success", "warning", "danger", "info")
LINE_TOKENS = ("border-strong", "accent", "baseline", *(f"plot-{i}" for i in range(1, 8)),
               "success", "warning", "danger", "info")
REPORTED = {"text-disabled": BACKGROUNDS_TEXT, "border": BACKGROUNDS_LINE}

BLOCK = re.compile(r"(:root[^{]*)\{([^}]*)\}", re.S)
SEL = re.compile(r'\[data-(theme|accent)="([a-z-]+)"\]')
DECL = re.compile(r"--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;")


def parse_tokens(text: str) -> dict:
    """{(theme, accent|None): {token: '#rrggbb'}} for the colour declarations of each block."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    out: dict = {}
    for sel, body in BLOCK.findall(text):
        attrs = dict(SEL.findall(sel))
        theme, accent = attrs.get("theme"), attrs.get("accent")
        if theme is None:
            continue
        decl = {k: v.upper() for k, v in DECL.findall(body)}
        out.setdefault((theme, accent), {}).update(decl)
    return out


def _lin(c: float) -> float:
    c /= 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hexcol: str) -> float:
    h = hexcol.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def ratio(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def resolved(tokens: dict, theme: str, accent: str) -> dict:
    base = dict(tokens.get((theme, None), {}))
    base.update(tokens.get((theme, accent), {}))
    return base


def check(tokens: dict) -> dict:
    rows, missing = [], []
    for theme in THEMES:
        if (theme, None) not in tokens:
            missing.append(f"theme {theme}")
            continue
        for accent in ACCENTS:
            t = resolved(tokens, theme, accent)
            if accent != "blue" and (theme, accent) not in tokens:
                missing.append(f"accent {accent} in {theme}")

            def add(fg, bg, kind, minimum):
                if fg not in t or bg not in t:
                    missing.append(f"{theme}/{accent}: --{fg if fg not in t else bg}")
                    return
                r = ratio(t[fg], t[bg])
                rows.append({"theme": theme, "accent": accent, "fg": fg, "bg": bg, "fg_hex": t[fg],
                             "bg_hex": t[bg], "ratio": round(r, 3), "kind": kind, "min": minimum,
                             "pass": None if minimum is None else r >= minimum})

            for fg in TEXT_TOKENS:
                for bg in BACKGROUNDS_TEXT:
                    add(fg, bg, "text", TEXT_MIN)
            for bg in ("accent", "accent-hover"):
                add("on-accent", bg, "text", TEXT_MIN)
            for fg in LINE_TOKENS:
                for bg in BACKGROUNDS_LINE:
                    add(fg, bg, "line", LINE_MIN)
            for fg, bgs in REPORTED.items():
                for bg in bgs:
                    add(fg, bg, "reported", None)
    missing = sorted(set(missing))
    gated = [r for r in rows if r["min"] is not None]
    fails = [r for r in gated if not r["pass"]]

    def lowest(kind):
        sel = [r for r in gated if r["kind"] == kind]
        return min(sel, key=lambda r: r["ratio"]) if sel else None

    return {"themes": list(THEMES), "accents": list(ACCENTS), "pairs_gated": len(gated),
            "pairs_reported": len(rows) - len(gated), "fails": fails, "missing": missing,
            "lowest_text": lowest("text"), "lowest_line": lowest("line"),
            "reported_lowest": {k: min((r for r in rows if r["fg"] == k), key=lambda r: r["ratio"], default=None)
                                for k in REPORTED},
            "pass": bool(gated) and not fails and not missing, "rows": rows}


def describe(r: dict | None) -> str:
    if not r:
        return "none"
    return f"{r['ratio']:.2f}:1 ({r['fg']} {r['fg_hex']} on {r['bg']} {r['bg_hex']}, {r['theme']}/{r['accent']})"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="write the full result here")
    ap.add_argument("--css", default=str(CSS))
    a = ap.parse_args(argv)
    p = Path(a.css)
    if not p.is_file():
        print(f"contrast_check: FAIL ({p} missing)")
        return 1
    res = check(parse_tokens(p.read_text(encoding="utf-8")))
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(f"pairs gated: {res['pairs_gated']} (4 themes x 5 accents); reported only: {res['pairs_reported']}")
    print(f"lowest text pair: {describe(res['lowest_text'])} vs {TEXT_MIN}")
    print(f"lowest line pair: {describe(res['lowest_line'])} vs {LINE_MIN}")
    for k, r in res["reported_lowest"].items():
        print(f"reported (exempt) lowest {k}: {describe(r)}")
    for m in res["missing"]:
        print(f"MISSING {m}")
    for r in res["fails"][:40]:
        print(f"FAIL {describe(r)} < {r['min']}")
    print(f"contrast_check: {'PASS' if res['pass'] else 'FAIL'}")
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
