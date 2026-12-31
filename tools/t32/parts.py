"""What tools/run_T32.py stage "engine" measures for verify_T32, in shares that run side by side. Each function returns a part of results/T32/engine.json.

typed            C3  values typed with units, against the definitions of the units worked out here with whole fractions
coverage         C4  tools/t32/coverage.py: a proof for every built feature of PLAN 12
promised         G3  the numbers that "Evaluate in 15 minutes" promises, got the way its steps say it
search           D5  the guide of every page found by its title, and the words a user might type
examples         E1, V1  all ten examples solved, against their stored results and the numbers in their tutorials
validation_page  V2  every reference case on the page, with source, value and error
api              A1  the routes of T32 and what they refuse
unchanged        Z1  tools/t32/before_t32.py

The routes are asked the way the page asks them: over HTTP, in a sidecar of its own with a new data folder (tools/t30/routes.App)."""

from __future__ import annotations

import json
import sys
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t32"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import verify_T32 as V  # noqa: E402
from t30.routes import App  # noqa: E402

# the definitions: the inch, the pound and the standard gravity are exact by agreement (NIST SP 811, appendix B.8)
IN, LB, G0 = F(254, 10000), F(45359237, 100000000), F(980665, 100000)
FT, LBF = 12 * IN, LB * G0
PSI = LBF / IN**2
PI = F(3.141592653589793)          # the number the computer holds
TYPED = (
    ("2 in", "length", 2 * IN), ("14 mm", "length", F(14, 1000)), ("2 in + 5 mm", "length", 2 * IN + F(5, 1000)), ("6 ft", "length", 6 * FT), ("6 ft + 2 in", "length", 74 * IN), ("1/4 in", "length", IN / 4), ("1e-3 m", "length", F(1, 1000)), ("2.54 cm", "length", IN),
    ("-3 mm", "length", F(-3, 1000)), ("3000 ft", "altitude", 3000 * FT), ("1 mi", "altitude", 5280 * FT), ("2 km", "altitude", F(2000)), ("300 psi", "pressure", 300 * PSI), ("2 MPa", "pressure", F(2000000)), ("20 bar", "pressure", F(2000000)), ("1 atm", "pressure", F(101325)),
    ("250 g", "mass", F(1, 4)), ("3 lb", "mass", 3 * LB), ("8 oz", "mass", LB / 2), ("1.5 kg", "mass", F(3, 2)), ("100 lbf", "force", 100 * LBF), ("1.2 kN", "thrust", F(1200)), ("10 kgf", "force", 10 * G0), ("50 lbf*s", "impulse", 50 * LBF), ("20 degC", "temperature", F(29315, 100)), ("32 degF", "temperature", F(27315, 100)),
    ("70 degF", "temperature", (F(70) + F(45967, 100)) * F(5, 9)), ("36 km/h", "speed", F(10)), ("20 mph", "speed", 20 * 5280 * FT / 3600), ("100 ft/s", "speed", 100 * FT), ("1.75 g/cm3", "density", F(1750)), ("90 deg", "angle", PI / 2), ("1500 ms", "time", F(3, 2)), ("5 L", "volume", F(5, 1000)), ("2 in2", "area", 2 * IN**2), ("9 %", "ratio", F(9, 100)))
REFUSED = (("5 kg", "length"), ("3", "pressure"), ("1,000 mm", "length"), ("20 degC + 5 degC", "temperature"), ("abc", "mass"), ("", "length"), ("2 in +", "length"), ("6 ft 2 in", "length"))          # another quantity, no unit, a comma, a sum of temperatures, no number, nothing, half a sum, a sum without its plus
SEARCHED = {"wind": None, "ejection charge": None, "delay": None, "drag": None, "sweep": None, "units": None, "theme": None, "high contrast": None, "tour": "action", "evaluate": "action", "tutorial": None, "nozzle": None, "stability margin": None, "parachute": None, "landing": None, "monte carlo": None, "replay": None,
            "video": None, "optimise": None, "optimize": None, "flight card": None, "validation": None, "glossary": None, "hybrid": None, "nitrous": None, "shortcuts": None, "MOT-05": "feature"}


class session:
    def __init__(self, name: str):
        self.name = name

    def __enter__(self) -> App:
        self.app = App(self.name)
        return self.app

    def __exit__(self, *_):
        self.app.close()


def typed() -> dict:
    wrong, refused = [], 0
    with session("typed") as a:
        for text, quantity, want in TYPED:
            s, r = a.ask("POST", "/v1/units/parse", {"text": text, "quantity": quantity})
            if s != 200 or r["value_si"] != float(want):
                wrong.append(f"{text!r} as {quantity}: {r.get('value_si', r)}, should be {float(want)!r}")
        for text, quantity in REFUSED:
            s, r = a.ask("POST", "/v1/units/parse", {"text": text, "quantity": quantity})
            said = str((r.get("error") or r).get("message") or "")
            if s != 422 or len(said) < 8:
                wrong.append(f"{text!r} as {quantity} answered {s} {r}")
            else:
                refused += 1
    return {"cases": len(TYPED) + len(REFUSED), "wrong": wrong, "refused": refused}


def coverage() -> dict:
    import coverage as C
    c = C.coverage()
    return {k: c[k] for k in ("ids", "missing", "backlog", "by")}


def says(n: dict, value) -> dict:
    """A number of a text against the app's, at the digits the text gives it with."""
    v = value * n.get("scale", 1) if isinstance(value, (int, float)) else None
    return {"path": n["path"], "says": n["says"], "gives": v, "ok": v is not None and round(v, n["digits"]) == round(n["says"], n["digits"])}


def promised() -> dict:
    d, rows = V.data("evaluate.json"), []
    steps = {s["id"]: s for s in d["evaluate"]}
    with session("promised") as a:
        def done(path: str, body=None) -> dict:
            j = a.wait(a.post(path, body)["job_id"])
            assert j["state"] == "done", j
            return j

        def values() -> dict:
            return a.get("/v1/examples/values")["values"]

        def check(step: str, got: dict, before: bool = False):
            rows.extend({"step": step, **says(n, got.get(n["path"]))} for n in steps[step].get("numbers") or [] if bool(n.get("before")) == before)
        from goldens import engines_ready
        engines_ready(a)
        a.post("/v1/examples/open", {"id": d["example"]})
        done("/v1/flight/solve")
        first = values()
        check("fly", first)
        check("change", first, before=True)
        a.post("/v1/design/edit", {"command": {"op": "set", "ids": [a.get("/v1/help/evaluate")["fins"]["id"]], "path": "span_m", "value": 0.075}})
        done("/v1/flight/solve")
        second = values()
        check("change", second)
        check("again", second)
        m = a.post("/v1/motors/record", {"key": a.get("/v1/help/evaluate")["motor"]["key"]})
        check("motor", {"motor.total_impulse_Ns": (m.get("stats") or m["record"]["stats"])["total_impulse_Ns"]})
        done("/v1/mc/run")
        ap = a.get("/v1/mc/state")["result"]["stats"]["apogee_agl_m"]
        check("spread", {"mc.apogee.mean": ap["mean"], "mc.apogee.sd": ap["sd"]})
    return {"rows": rows}


def search() -> dict:
    with session("search") as a:
        from urllib.parse import quote

        def found(q: str) -> list[dict]:
            return a.get(f"/v1/search?limit=12&q={quote(q)}")["found"]
        titles = {p["id"]: p["title"] for p in V.data("search.json")["pages"]}
        guides = {p: any(e["kind"] == "guide" and e["go"] == {"guide": p} for e in found(f"guide {titles[p]}")) for p in V.nav_tabs()}
        words = {q: bool(hits := found(q)) and (kind is None or hits[0]["kind"] == kind) for q, kind in SEARCHED.items()}
    return {"guides": guides, "words": words}


def examples() -> dict:
    """Two parts at once: the ten examples are solved only here."""
    import goldens as G
    solved = G.all_solved()
    rows = [G.row(eid, r) for eid, r in solved.items()]
    tut = [{"tutorial": t["id"], **says(n, solved[t["example"]]["values"].get(n["path"]))} for t in V.data("tutorials.json")["tutorials"] for n in t["numbers"]]
    return {"goldens": {"rows": rows, "seconds": {e: r["seconds"] for e, r in solved.items()}}, "tutorial_numbers": {"rows": tut}}


def validation_page() -> dict:
    with session("validation") as a:
        p = a.get("/v1/help/validation")
    rs = p["rows"]
    where = lambda f: [r["key"] for r in rs if f(r)]          # noqa: E731
    return {"cases": sorted({r["case"] for r in rs} & set(p["cases"])), "rows": len(rs), "known_failures": p["known_failures"],
            "placeholders": where(lambda r: "?" in str(r["quantity"]) or str(r["reference"]).strip() in ("", "—", "?") or str(r["ours"]).strip() in ("", "—", "?")),
            "without_source": where(lambda r: len(str(r.get("source") or "")) < 12), "without_error": where(lambda r: r["error_text"] in ("", "—", None)),
            "failed": where(lambda r: r["status"] == "fail"), "not_measured": where(lambda r: r["status"] == "not measured")}


def api() -> dict:
    ok, wrong = {}, {}

    def feature(name: str, cond, seen=None):
        ok[name] = bool(cond)
        if not cond:
            wrong[name] = str(seen)[:200]
    nav = V.nav_tabs()
    with session("api") as a:
        idx = a.get("/v1/help/guide")["pages"]
        feature("guide_index", {p["page"]: p["tabs"] for p in idx} == {p: t for p, t in nav.items()}, [p["page"] for p in idx])
        g = a.get("/v1/help/guide?page=hybrid")
        feature("guide_page", g["what"] and g["steps"] and set(g["tabs"]) == set(nav["hybrid"]) and all(m["title"] for m in g["methods"]) and g["tutorials"], g)
        s, r = a.ask("GET", "/v1/help/guide?page=nothing")
        s2, _ = a.ask("POST", "/v1/help/guide", {})
        feature("unknown_guide_refused", s == 404 and (r.get("error") or r).get("code") == "NO_GUIDE" and s2 == 405, (s, r, s2))
        f = a.get("/v1/help/fields")["fields"]
        feature("fields", len(f) > 250 and all(len(x["text"]) >= V.FIELD_TEXT for x in f), len(f))
        pages = [a.ask("GET", f"/v1/help/page?id=methods/{m}") for m in ("hybrid", "test-data")]
        feature("methods_new_pages", all(s == 200 and "equation" in json.dumps(r) for s, r in pages), pages)
        hits = a.get("/v1/search?q=guide&limit=40")["found"]
        feature("search_finds_guides", sum(e["kind"] == "guide" for e in hits) >= 20, [e["title"] for e in hits][:8])
        tut = a.get("/v1/help/tutorials")["tutorials"]
        feature("tutorials_ten", {t["example"] for t in tut} == set(V.EXAMPLES) and len(tut) == 10, [t["id"] for t in tut])
        ev = a.get("/v1/help/evaluate")
        feature("evaluate_steps", len(ev["evaluate"]) >= V.EVALUATE_MIN_STEPS and ev["fins"]["id"] and ev["motor"]["key"] and not any("numbers" in x for x in ev["evaluate"]), ev)
        kept = {"answer": "no", "done": ["open", "fly"], "open": False}
        a.ask("PUT", "/v1/prefs", {"tour": kept})
        feature("tour_seen_kept", a.get("/v1/prefs")["tour"] == kept, a.get("/v1/prefs").get("tour"))
        answers = [a.ask("PUT", "/v1/prefs", {"tour": x})[0] for x in ({"answer": "perhaps"}, {"done": ["fly", "fly"]}, {"open": "yes"}, {"other": 1}, "no")]
        feature("tour_setting_bad_refused", all(400 <= s < 500 for s in answers) and a.get("/v1/prefs")["tour"] == kept, answers)
        v = a.get("/v1/help/validation")
        feature("validation_page", len(v["cases"]) >= 70 and v["counts"].get("fail", 0) == 0 and v["known_failures"], v["counts"])
        ex = a.get("/v1/examples")["examples"]
        feature("examples_ten", [e["id"] for e in ex if not e.get("tutorial")] == [] and {e["id"] for e in ex} == set(V.EXAMPLES), [e["id"] for e in ex])
    return {"features": ok, "wrong": wrong}


def unchanged() -> dict:
    import before_t32
    return before_t32.unchanged()


PARTS = {f.__name__: f for f in (typed, coverage, promised, search, examples, validation_page, api, unchanged)}

if __name__ == "__main__":
    for name in sys.argv[1:] or list(PARTS):
        print(name, json.dumps(PARTS[name](), indent=1, default=str))
