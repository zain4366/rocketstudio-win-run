"""P1 coverage matrix for v0.1 (T18, Gate G2): every P1 ID of PLAN 12 that is scheduled up to T18, with the passing test or
screenshot assertion that covers it. Generated, never hand-written: the IDs come from PLAN.md section 12, the evidence from the
records the earlier tasks left on the laptop.

IDs (PLAN 12)
  KICKOFF Part C table (| IDs | Tier | Task |): an ID counts when a tier segment names P1 (also "minimal P1", "splitters P1 in
  T6") and a task paired with that segment is T0..T18. Tier and task segments are split on ";" (and " / " for tiers) and paired
  by position when the counts agree; a single P1 segment takes every task of the row; "P1 in T<n>" inside the tier names its
  task. Rows with no P-tier (RPT-02 "per format") are listed as untiered, not counted.
  UI_SPEC table (| IDs | Task |, "IDs -> Task" parts split on " · "): the UI_SPEC rows carry no tier, so every UX ID scheduled
  T0..T18 counts (v0.1 pages; the stricter reading, PLAN 11.0 rule 4).

Evidence (the laptop's records, or the same from GitHub's Windows machines)
  e2e        results/T5..T18/ui/e2e.json with source "webview2" (or GitHub's label for it, tools/measured_on.py): coverage[ID] has
             >= 1 assertion and none failed (screenshot assertions are e2e assertions with a screenshot beside them)
  verify     a check of tools/verify_T<n>.py (n <= 18) whose paragraph in the docstring names the ID, PASS in the T18 verify
             stage's log results/T18/logs/verify_T<n>.log; IDs named in a docstring's header (before the first check) count
             when the script passed, or failed only on its known failures (FR-T15-01: verify_T15 B1; FR-T17-01: verify_T17 S2) and B1 does not name them
  tests      a unit test (engine/tests/unit/test_*.py, tools/t*/test_verify_T*.py) whose module docstring, name or docstring
             names the ID, "passed" in results/T5/logs/pytest_T5.xml (verify_T5's JUnit run of the whole suite, in the T18
             verify stage) or in results/T18/logs/junit_t18.xml; a module-docstring ID needs every test of the module passed
Usage: python tools/t18/p1_matrix.py [--out results/T18/p1_matrix.json]
"""

from __future__ import annotations

import ast
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from measured_on import counts  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MAX_TASK = 18
E2E_SOURCE = "webview2"
KNOWN_FAILURES = {"verify_T15": ["B1"], "verify_T17": ["S2"]}   # FR-T15-01 (owner, 2026-11-18); FR-T17-01 (owner, 2026-11-27)

ID_TOKEN = re.compile(r"\b([A-Z]{2,5}(?:-[A-Z]{1,3})?-?\d{1,2}[a-z]?)\b")
DASHES = "–—…"                       # en dash, em dash, ellipsis


def _norm(s: str) -> str:
    s = s.replace("…", "..").replace("–", "..").replace("—", "..").replace("·", "·")
    return s


def expand_ids(cell: str) -> list[str]:
    """'PRP-01..08', 'AER-01, 02, 03', 'UX-P1..P6', 'UX-RD1..RD3, RD6..RD8', 'CFD-01, 02 (inviscid), 06' -> the IDs."""
    s = re.sub(r"\([^)]*\)", "", _norm(cell))
    out: list[str] = []
    prefix = ""
    for tok in [t.strip() for t in s.split(",") if t.strip()]:
        tok = tok.split()[0] if tok.split() else tok
        m = re.fullmatch(r"([A-Z]+(?:-[A-Z]+)*-)?([A-Z]*)(\d+)(?:\.\.(?:[A-Z]+-)?([A-Z]*)(\d+))?", tok)
        if not m:
            continue
        pre, letters, a, letters2, b = m.groups()
        if pre:
            prefix = pre
        elif not prefix:
            continue
        width = len(a)
        if b is None:
            out.append(f"{prefix}{letters}{a}")
        else:
            for k in range(int(a), int(b) + 1):
                out.append(f"{prefix}{letters}{str(k).zfill(width)}")
    return out


def tasks_in(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"\bT(\d{1,2})\b", text)]


def _rows(lines: list[str]) -> list[list[str]]:
    rows = []
    for ln in lines:
        if not ln.startswith("|") or set(ln.replace("|", "").strip()) <= set("-: "):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if cells and cells[0] in ("IDs",):
            continue
        rows.append(cells)
    return rows


def plan_tables(plan: Path) -> tuple[list[str], list[str]]:
    t = plan.read_text(encoding="utf-8").splitlines()
    i = next(k for k, ln in enumerate(t) if ln.startswith("## 12."))
    j = next(k for k, ln in enumerate(t) if k > i and ln.startswith("## 13."))
    sec = t[i:j]
    a = next(k for k, ln in enumerate(sec) if ln.startswith("### KICKOFF Part C"))
    b = next(k for k, ln in enumerate(sec) if ln.startswith("### UI_SPEC"))
    return sec[a:b], sec[b:]


def p1_ids(plan: Path = ROOT / "PLAN.md") -> dict:
    kc, ui = plan_tables(plan)
    ids: dict[str, dict] = {}
    untiered: list[str] = []
    for cells in _rows(kc):
        if len(cells) < 3:
            continue
        idc, tier, task = cells[0], cells[1], cells[2]
        row_ids = expand_ids(idc)
        tiers = [x.strip() for x in re.split(r";| / ", tier) if x.strip()]
        tsegs = [x.strip() for x in task.split(";") if x.strip()]
        if not re.search(r"\bP[123]\b", tier):
            untiered += row_ids
            continue
        chosen: list[int] = []
        for k, seg in enumerate(tiers):
            if not re.search(r"\bP1\b", seg):
                continue
            inline = re.search(r"P1 in (T\d+)", seg)
            if inline:
                chosen += tasks_in(inline.group(1))
            elif len(tiers) == 1:
                chosen += [n for s in tsegs for n in tasks_in(s)]
            elif len(tiers) == len(tsegs):
                chosen += tasks_in(tsegs[k])
            elif k == 0 and tsegs:
                chosen += tasks_in(tsegs[0])
        due = [n for n in chosen if n <= MAX_TASK]
        if due:
            for x in row_ids:
                ids[x] = {"table": "KICKOFF", "tier": tier, "tasks": sorted(set(due))}
    for cells in _rows(ui):
        whole = _norm(" | ".join(cells))
        parts = [p.strip() for p in whole.split("·")]
        for n, part in enumerate(parts):
            if "→" in part:
                left, right = part.split("→", 1)
            elif n == 0 and "|" in part:
                left, right = part.split("|", 1)
            else:
                continue
            due = [t for t in tasks_in(right) if t <= MAX_TASK]
            if not due:
                continue
            for x in expand_ids(left.strip(" |")):
                ids.setdefault(x, {"table": "UI_SPEC", "tier": "untiered (scheduled <= T18)", "tasks": sorted(set(due))})
    return {"ids": ids, "untiered": sorted(set(untiered))}


# ----------------------------------------------------------------------------- evidence

def ids_in_text(text: str) -> set[str]:
    """IDs named in free text, ranges included ('MOT-01..04', 'UX-ML1..ML3', 'DES-01..06, DES-12')."""
    out: set[str] = set()
    s = _norm(text)
    for m in re.finditer(r"\b([A-Z]+(?:-[A-Z]+)*-[A-Z]*\d+(?:\.\.(?:[A-Z]+-)?[A-Z]*\d+)?)\b", s):
        out.update(expand_ids(m.group(1)))
    return out


def verify_paragraphs(path: Path) -> tuple[set[str], dict[str, set[str]]]:
    doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
    header: list[str] = []
    paras: dict[str, list[str]] = {}
    cur = None
    for ln in doc.splitlines():
        m = re.match(r"^\s{2}([A-Z][A-Z0-9]?\d+[a-z]?)\s{1,}(\S.*)$", ln)
        if m:
            cur = m.group(1)
            paras.setdefault(cur, []).append(m.group(2))
        elif cur and ln.startswith("      "):
            paras[cur].append(ln.strip())
        elif cur is None:
            header.append(ln)
        else:
            cur = None if not ln.strip() else cur
    return ids_in_text("\n".join(header)), {k: ids_in_text(" ".join(v)) for k, v in paras.items()}


def verify_log(log: Path) -> tuple[set[str], str | None]:
    if not log.is_file():
        return set(), None
    passed, final = set(), None
    for ln in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\[PASS\]\s+(\S+)", ln)
        if m:
            passed.add(m.group(1))
        m2 = re.match(r"^(verify_T\d+): (PASS|FAIL)", ln.strip())
        if m2:
            final = m2.group(2)
    return passed, final


def failed_checks(log: Path) -> set[str]:
    if not log.is_file():
        return set()
    return {m.group(1) for ln in log.read_text(encoding="utf-8", errors="replace").splitlines()
            if (m := re.match(r"^\[FAIL\]\s+(\S+)", ln))}


def junit_cases(*xmls: Path) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    for xml in xmls:
        if not xml.is_file():
            continue
        try:
            root = ET.parse(xml).getroot()
        except ET.ParseError:
            continue
        for tc in root.iter("testcase"):
            mod = tc.get("classname", "").split(".")[-1]
            name = tc.get("name", "").split("[")[0]
            outcome = "passed"
            for child in tc:
                if child.tag in ("failure", "error"):
                    outcome = "failed"
                elif child.tag == "skipped":
                    outcome = "skipped"
            key = (mod, name)
            if out.get(key) not in ("failed", "skipped"):
                out[key] = outcome if outcome != "passed" or key not in out else out[key]
    return out


def test_ids(root: Path) -> list[tuple[str, str | None, set[str]]]:
    """(module, test name or None for the module docstring, IDs) for every test file."""
    files = sorted((root / "engine" / "tests" / "unit").glob("test_*.py")) + sorted(root.glob("tools/t*/test_verify_T*.py"))
    out = []
    for f in files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        mod = f.stem
        out.append((mod, None, ids_in_text(ast.get_docstring(tree) or "")))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                out.append((mod, node.name, ids_in_text(node.name.replace("_", "-").upper() + " " + (ast.get_docstring(node) or ""))))
    return out


def evidence(root: Path = ROOT, logs: Path | None = None) -> dict[str, list[dict]]:
    logs = logs or root / "results" / "T18" / "logs"
    ev: dict[str, list[dict]] = {}

    def add(i, rec):
        ev.setdefault(i, []).append(rec)

    for n in range(5, MAX_TASK + 1):
        f = root / "results" / f"T{n}" / "ui" / "e2e.json"
        if not f.is_file():
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8-sig"))
        except ValueError:
            continue
        if not counts(d, E2E_SOURCE):
            continue
        for i, a in (d.get("coverage") or {}).items():
            if a:
                add(i, {"kind": "e2e", "where": f"results/T{n}/ui/e2e.json", "assertions": len(a), "ok": all(x.get("ok") for x in a)})
    for n in range(0, MAX_TASK + 1):
        v = root / "tools" / f"verify_T{n}.py"
        if not v.is_file():
            continue
        head, paras = verify_paragraphs(v)
        passed, final = verify_log(logs / f"verify_T{n}.log")
        failed = failed_checks(logs / f"verify_T{n}.log")
        known = set(KNOWN_FAILURES.get(f"verify_T{n}", []))
        for code, ids in paras.items():
            for i in ids:
                add(i, {"kind": "verify", "where": f"verify_T{n} {code}", "ok": code in passed})
        script_ok = final == "PASS" or (final == "FAIL" and failed and failed <= known)
        known_ids = set().union(*[paras.get(c, set()) for c in known]) if known else set()
        for i in head:
            add(i, {"kind": "verify-header", "where": f"verify_T{n}", "ok": bool(script_ok) and i not in known_ids})
    cases = junit_cases(root / "results" / "T5" / "logs" / "pytest_T5.xml", logs / "junit_t18.xml")
    for mod, name, ids in test_ids(root):
        if not ids:
            continue
        if name is None:
            outs = [o for (m, _), o in cases.items() if m == mod]
            ok = bool(outs) and all(o == "passed" for o in outs)
            where = f"{mod} (module, {len(outs)} tests)"
        else:
            o = cases.get((mod, name))
            ok = o == "passed"
            where = f"{mod}::{name}"
        for i in ids:
            add(i, {"kind": "test", "where": where, "ok": ok})
    return ev


def matrix(root: Path = ROOT, logs: Path | None = None) -> dict:
    p = p1_ids(root / "PLAN.md")
    ev = evidence(root, logs)
    rows = []
    for i in sorted(p["ids"], key=lambda s: (re.sub(r"\d+.*$", "", s), int(re.search(r"\d+", s).group(0)), s)):
        recs = ev.get(i, [])
        good = [r for r in recs if r["ok"]]
        rows.append({"id": i, **p["ids"][i], "covered": bool(good), "evidence": good[:4], "failing_evidence": [r for r in recs if not r["ok"]][:3]})
    missing = [r["id"] for r in rows if not r["covered"]]
    return {"generated_from": ["PLAN.md section 12", "results/T5..T18/ui/e2e.json (webview2)", "verify_T0..T18 docstrings + results/T18/logs",
                               "unit tests + results/T5/logs/pytest_T5.xml, results/T18/logs/junit_t18.xml"],
            "p1_ids": len(rows), "covered": len(rows) - len(missing), "missing": missing, "untiered": p["untiered"], "rows": rows}


def main(argv: list[str]) -> int:
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else ROOT / "results" / "T18" / "p1_matrix.json"
    m = matrix()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    print(f"P1 IDs scheduled <= T{MAX_TASK}: {m['p1_ids']}; covered {m['covered']}; missing {len(m['missing'])}: {' '.join(m['missing'])}")
    return 0 if not m["missing"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
