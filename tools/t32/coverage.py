"""Every feature of the plan that is built has a test (UI_SPEC 11, check 4; verify_T32 C4). Generated, never written by hand.

The features: every ID of PLAN 12, both tables, but for those whose whole task cell says backlog or out of scope. The proof of one, any of:
  page    an assertion for the ID in a page run in the app (results/T<n>/ui.json or ui/e2e.json) that passed, none for the same ID in that run failed
  verify  a check of a verify script that names the ID in its docstring or label and passed (results/T<n>/summary.md; T0 to T18: results/T18/logs/verify_T<n>.log)
  test    a unit test, or a whole file of unit tests, that names the ID and passed in the last run of the whole suite (results/T32/unit.json, `python tools/t32/coverage.py unit <junit.xml>...`)
Only runs that count for their own task are read (tools/measured_on.py); T32's own page run may come from a browser in the cloud, as the check scripts allow.

`python tools/t32/coverage.py` prints the features without a proof."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [p for p in (str(ROOT / "tools"), str(ROOT / "tools" / "t18")) if p not in sys.path]
import p1_matrix as P  # noqa: E402
from measured_on import counts  # noqa: E402

TASK = re.compile(r"\bT(\d{1,2}[a-z]?)\b")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")


def number(task: str) -> int:
    return int(re.match(r"\d+", task).group(0))


def features(plan: Path = ROOT / "PLAN.md", last: int = 32) -> tuple[dict[str, list[str]], list[str]]:
    """({ID: its tasks}, the IDs in the backlog). A cell such as "T27 (UX-N4 T27)" gives the row its tasks; "UX-SM5 -> T29" within a row is a row of its own."""
    kc, ui = P.plan_tables(plan)
    built, backlog = {}, []

    def add(ids: list[str], tasks: str):
        due = [t for t in TASK.findall(tasks) if number(t) <= last]
        for i in ids:
            if due:
                built.setdefault(i, []).extend(t for t in due if t not in built.get(i, []))
            elif i not in built:
                backlog.append(i)
    for cells in P._rows(kc):
        if len(cells) >= 3:
            add(P.expand_ids(cells[0]), "" if re.match(r"\**Backlog", cells[2]) else cells[2])
    for cells in P._rows(ui):
        for n, part in enumerate(P._norm(" | ".join(cells)).split("·")):
            left, arrow, right = part.partition("→")
            if not arrow and n == 0:
                left, arrow, right = part.partition("|")
            if arrow:
                add(P.expand_ids(left.strip(" |")), right)
                for i, t in re.findall(r"\((UX-[A-Z]+\d+) (T\d+[a-z]?)\)", right):
                    add([i], t)
    return built, sorted(set(backlog) - set(built))


def _json(f: Path):
    try:
        return json.loads(f.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def pages(root: Path = ROOT) -> dict[str, list[str]]:
    """{ID: the page runs that prove it}"""
    out: dict[str, list[str]] = {}
    for f in [*root.glob("results/T*/ui.json"), *root.glob("results/T*/ui/e2e.json")]:
        d = _json(f)
        own = f.parent.name == "T32"
        if not d or not (counts(d, "webview2") or (own and d.get("source") in UI_SOURCES)):
            continue
        for i, a in ((d.get("ids") if f.name == "ui.json" else d.get("coverage")) or {}).items():
            if a and all(x.get("ok") is True for x in a):
                out.setdefault(i, []).append(f"{f.relative_to(root).as_posix()}: {len(a)} assertions")
    return out


def verified(root: Path = ROOT) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for f in sorted((root / "tools").glob("verify_T*.py")):
        t = f.stem[len("verify_T"):]
        head, paras = P.verify_paragraphs(f)
        rows = re.findall(r"^\| (([A-Z][A-Z0-9]?\d+[a-z]?) [^|]*)\| (PASS|FAIL)", s.read_text(encoding="utf-8"), re.M) if (s := root / "results" / f"T{t}" / "summary.md").is_file() else []
        if not rows:
            log = root / "results" / "T18" / "logs" / f"verify_T{t}.log"
            rows = [(m[1] + m[2], m[1], m[0]) for m in re.findall(r"^\[(PASS|FAIL)\]\s+([A-Z][A-Z0-9]?\d+[a-z]?)([^:]*)", log.read_text(encoding="utf-8", errors="replace"), re.M)] if log.is_file() else []
        for label, code, state in rows:
            if state == "PASS":
                for i in paras.get(code, set()) | P.ids_in_text(label):
                    out.setdefault(i, []).append(f"verify_T{t} {code}")
        if rows and all(r[2] == "PASS" for r in rows):          # what the script says about itself as a whole
            for i in head:
                out.setdefault(i, []).append(f"verify_T{t}, all {len(rows)} checks")
    return out


def tested(root: Path = ROOT) -> dict[str, list[str]]:
    d, out = _json(root / "results" / "T32" / "unit.json") or {}, {}
    ran = d.get("modules") or {}
    for mod, name, ids in P.test_ids(root):
        r = ran.get(mod)
        if ids and r and r["passed"] and not r["not_passed"] if name is None else ids and r and name in r["passed"] and name not in r["not_passed"]:
            for i in ids:
                out.setdefault(i, []).append(f"{mod}{'::' + name if name else ' (all its tests)'}")
    return out


def coverage(root: Path = ROOT) -> dict:
    built, backlog = features(root / "PLAN.md")
    proof = [("page", pages(root)), ("verify", verified(root)), ("test", tested(root))]
    rows = {i: {"tasks": t, **{k: p[i][:3] for k, p in proof if i in p}} for i, t in built.items()}
    return {"ids": len(rows), "missing": [i for i, r in rows.items() if len(r) == 1], "backlog": backlog, "by": {k: sum(k in r for r in rows.values()) for k, _ in proof}, "rows": rows}


def unit(xmls: list[str]) -> dict:
    """What the last run of the whole suite passed, from pytest's own JUnit files: {module: {passed, not_passed}}."""
    mods: dict[str, dict] = {}
    for (mod, name), state in P.junit_cases(*map(Path, xmls)).items():
        r = mods.setdefault(mod, {"passed": [], "not_passed": []})
        r["passed" if state == "passed" else "not_passed"].append(name)
    return {"modules": {m: {k: sorted(v) for k, v in r.items()} for m, r in sorted(mods.items())}, "files": len(mods), "tests": sum(len(r["passed"]) + len(r["not_passed"]) for r in mods.values())}


if __name__ == "__main__":
    if sys.argv[1:2] == ["unit"]:
        f = ROOT / "results" / "T32" / "unit.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(unit(sys.argv[2:]), indent=1) + "\n", encoding="utf-8")
    c = coverage()
    print(f"{c['ids']} features, proof by {c['by']}, {len(c['missing'])} without: {' '.join(c['missing'])}\nbacklog: {' '.join(c['backlog'])}")
