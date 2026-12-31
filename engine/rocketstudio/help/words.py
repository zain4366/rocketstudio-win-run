"""The engine's own notes as a user reads them (T32; ADR-036 decision 18). Results, methods and case files name features, tasks and decisions of the plan ("(PLAN 8.7)", "(STR-12)"), and stored results of
older versions keep them. They stay where they are; a page, a report and the help show the sentence without them. The page has the same rules in js/dom.js (plainWords); test_t32_words holds both to one list."""

from __future__ import annotations

import re
from typing import Any

FEATURE = r"(?:SH|UI|PRP|LIQ|SOL|HYB|NOZ|TST|MOT|DES|AER|STR|FLT|MC|OPT|CFD|RPT|EXP|API|HLP|CERT|QA|SET|HOME)-\d{2}"
NUMBER = rf"(?:UX-[A-Z]{{1,2}}\d{{1,2}}|{FEATURE}|ADR-\d{{3}}|PLAN v?\d+(?:\.\d+)*|verify_T\d+a?|T\d{{1,2}}a?)(?: (?:item|check|decision|amendment) [A-Z]?\d+| [A-Z]\d{{1,2}})?"
STALE = (("Monte Carlo ellipses arrive in T16 (MC-03)", "the Monte Carlo page has the ellipses"),
         ("(nominal apogee now; Monte Carlo 3-sigma from T16)", "(this is the nominal apogee; Monte Carlo shows the spread)"),
         (" Decision deferred to T7 (propellant library) with a primary source.", ""))
RULES = tuple((re.compile(a), b) for a, b in (
    (rf"\s*\((?:see )?{NUMBER}(?:(?:, |; | and |/){NUMBER})*\)", ""),                 # (PLAN 8.7), (STR-05, STR-09)
    (rf"\({NUMBER}[:;,] ", "("),                                                      # (AER-09: on the High angle tab only)
    (rf"[,;] {NUMBER}(?=[);,])", ""),                                                 # (pinned 1.13.0, ADR-006)
    (rf" (?:in|from|by|with) {NUMBER}(?=[\s.,;)])", ""),                              # confirmed in T1; checked by verify_T7 D1
    (rf"^{NUMBER}[:,] ", ""),
    (r"\bT\d{1,2} (?=(?:sample|nodes|validation) )", ""),
    (r"\bT\d{1,2}'s (?=[A-Z])", "the "),
    (r" computed by tools/\S+\.py(?: --\w+)?", ""),
    (r"\(T\d{1,2} prompt: ", "("),
    (r", output results/T\d+/[\w./]+?\.json", "")))


def plain(text: Any) -> str:
    s = str(text)
    for a, b in STALE:
        s = s.replace(a, b)
    for rx, b in RULES:
        s = rx.sub(b, s)
    return s


def plain_values(v: Any) -> Any:
    """Every string of a nested value through plain(); keys stay."""
    if isinstance(v, str):
        return plain(v)
    if isinstance(v, dict):
        return {k: plain_values(x) for k, x in v.items()}
    return [plain_values(x) for x in v] if isinstance(v, (list, tuple)) else v
