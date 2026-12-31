"""Failure modes and effects table (CERT-10; T25, ADR-025): a template to work on, not a safety analysis.

The table has two kinds of row. The common failures of rockets like the project's (data/rules/fmea.json) are there from the start, those of parts
the rocket does not have left out. Every failing check and every warning of the project adds a row of its own, or is named on the common row it
belongs to, so nothing the app found is missing from the table. The user changes any cell, hides rows and adds rows; only those changes are kept
in the project (fly-day settings, part "fmea"): {"rows": {id: {field: value}}, "hidden": [id], "own": [{id, ...}]}.

    findings(ctx)              every failing check and warning: {id, module, where, verdict, text, check}
    table(ctx, stored)         the rows, the scales and the note; "priority" is severity x occurrence x detection
    edited(stored, patch)      the stored part after an edit, checked
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from . import CertError, rules_path

TEXT = ("item", "mode", "effect", "cause", "control", "action")
SCORES = ("s", "o", "d")
MAX_TEXT, MAX_OWN = 400, 100


def data() -> dict:
    p = rules_path().with_name("fmea.json")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CertError("RULES_UNREADABLE", f"the failure table's template cannot be read: {exc}", fix=str(p)) from None


# ================================================================================ what the app itself found

def _key(text: str) -> str:
    """A warning keeps its id when only its numbers change (12.3 m/s today, 12.4 m/s tomorrow)."""
    return hashlib.sha1(re.sub(r"[-+]?\d[\d.,]*(?:e[-+]?\d+)?", "#", text).encode()).hexdigest()[:10]


def _text(w: Any) -> str:
    return str((w.get("message") or w.get("text") or w.get("title") or "") if isinstance(w, dict) else w or "").strip()


def findings(ctx: Any) -> list[dict]:
    """Every failing check and every warning of the project, once each: the safety checks, the flight's and the design's live warnings, every
    module's own, the hybrid's hazard flags and the parts that fail under load."""
    from ..help.words import plain
    from ..reports.full import title_of, values
    out: dict[str, dict] = {}

    def add(fid: str, module: str, where: str, verdict: str, text: str, check: str = "") -> None:
        text = plain(text) if text else text
        if text and fid not in out:
            out[fid] = {"id": fid, "module": module, "where": where, "verdict": verdict, "text": text, "check": check}

    fs = ctx.flight() or {}
    cards = fs.get("cards") if fs.get("result") else (ctx.recovery() or {}).get("checks")
    for c in cards or []:
        if c.get("enabled", True) and c.get("verdict") in ("warn", "fail"):
            add(f"check:{c['id']}", "flight", "Safety checks", c["verdict"], f"{c.get('title') or c['id']}: {c.get('why') or 'outside its limit'}", c["id"])
    for w in fs.get("warnings") or []:
        add(f"warn:flight:{w.get('kind') or _key(_text(w))}", "flight", title_of(ctx, "flight"), "warn", _text(w), w.get("kind") or "")
    for w in (ctx.live() or {}).get("warnings") or []:
        add(f"warn:design:{_key(_text(w))}", "design", title_of(ctx, "design"), "warn", _text(w))
    for m in ((ctx.status() or {}).get("modules") or {}):
        v = values(ctx, m)
        if not v:
            continue
        stored = ctx.get("warn:" + m, lambda m=m: (ctx.sc.session.module(m).get("result") or {}).get("warnings")) or []
        for w in [*(v.get("warnings") or []), *stored]:
            add(f"warn:{m}:{_key(_text(w))}", m, title_of(ctx, m), "warn", _text(w))
    for f in (values(ctx, "hybrid").get("hazards") or {}).get("flags") or []:
        if f.get("raised"):
            add(f"check:{f.get('id')}", "hybrid", title_of(ctx, "hybrid"), "fail", f"{f.get('condition')}{': ' + str(f['detail']) if f.get('detail') else ''}")
    st = values(ctx, "structures")
    for what, rows in (("Tube", st.get("parts")), ("Fin root", st.get("fins")), ("Joint", st.get("joints")), ("Fin flutter", (st.get("flutter") or {}).get("fins"))):
        for x in rows or []:
            if x.get("verdict") in ("warn", "fail"):
                add(f"check:{what.lower().replace(' ', '_')}:{x.get('id') or _key(str(x.get('name')))}", "structures", title_of(ctx, "structures"), x["verdict"],
                    f"{what} {x.get('name')}: margin below what is asked for", "flutter" if what == "Fin flutter" else "loads")
    return list(out.values())


def _has(ctx: Any) -> set[str]:
    """What the rocket has, as the template's `needs` name it."""
    from ..reports.full import values
    out: set[str] = set()
    L = ctx.live() or {}
    linked = (L.get("motor") or {}).get("linked") or []
    if values(ctx, "hybrid"):
        out |= {"hybrid", "own_motor"}
    if values(ctx, "solid"):
        out.add("own_motor")
    if len({x.get("stage") for x in linked}) > 1 or len(((ctx.design() or {}).get("design") or {}).get("rocket", {}).get("children") or []) > 1:
        out.add("staging")
    devs = (((ctx.recovery() or {}).get("result") or {}).get("devices")) or []
    ev = {d.get("event") for d in devs}
    if ev & {"apogee", "altitude", "accelerometer", "launch"}:
        out.add("electronic_deploy")
    if len(devs) > 1:
        out.add("dual_deploy")
    if (ctx.inputs("flight") or {}).get("air_brakes"):
        out.add("airbrakes")
    return out


# ================================================================================ the table

def table(ctx: Any, stored: dict | None = None) -> dict:
    d, st = data(), stored or {}
    have, found = _has(ctx), findings(ctx)
    rows: list[dict] = []
    for m in d["modes"]:
        if set(m["needs"]) <= have:
            rows.append({**{k: m[k] for k in ("id", "subsystem", "item", "mode", "effect", "cause", "control", "s", "o", "d")}, "action": "", "seeds": [], "from": "template", "_checks": m["checks"]})
    for f in found:
        home = next((r for r in rows if f["check"] and f["check"] in r["_checks"]), None)
        seed = {"id": f["id"], "where": f["where"], "verdict": f["verdict"], "text": f["text"]}
        if home is not None:                                             # the common row it belongs to: found by the app, so easy to detect, and no longer rare
            home["seeds"].append(seed)
            home["o"] = max(home["o"], d["seed_defaults"][f["verdict"]]["o"])
            continue
        sub = d["check_subsystem"].get(f["check"]) or d["module_subsystem"].get(f["module"]) or "model"
        rows.append({"id": f"found:{f['id']}", "subsystem": sub, "item": f["where"], "mode": f["text"], "effect": "", "cause": "", "control": "", "action": "",
                     **d["seed_defaults"][f["verdict"]], "seeds": [seed], "from": "check" if f["id"].startswith("check:") else "warning", "_checks": []})
    rows += [{"effect": "", "cause": "", "control": "", "action": "", **copy.deepcopy(r), "seeds": [], "from": "user", "_checks": []} for r in st.get("own") or []]
    order = {s: i for i, (s, _) in enumerate(d["subsystems"])}
    hidden = set(st.get("hidden") or [])
    for r in rows:
        r.pop("_checks")
        mine = (st.get("rows") or {}).get(r["id"]) or {}
        r.update(mine)
        r["edited"], r["hidden"] = sorted(mine), r["id"] in hidden
        r["priority"] = int(r["s"]) * int(r["o"]) * int(r["d"])
    rows.sort(key=lambda r: order.get(r["subsystem"], 99))                # stable: the template's order inside a subsystem
    return {"rows": rows, "note": d["note"], "note_long": d["note_long"], "scales": d["scales"], "subsystems": [{"id": a, "title": b} for a, b in d["subsystems"]],
            "findings": found, "hidden": sum(r["hidden"] for r in rows)}


def _score(v: Any, k: str) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v) or not 1 <= v <= 10:
        raise CertError("BAD_SCORE", f"{data()['scales'][k]['title']} is a whole number from 1 to 10", k)
    return int(v)


def _cells(row: Any) -> dict:
    if not isinstance(row, dict):
        raise CertError("BAD_ROW", "a row is an object", "rows")
    out: dict[str, Any] = {}
    for k, v in row.items():
        if k in SCORES:
            out[k] = _score(v, k)
        elif k in TEXT:
            if not isinstance(v, str) or len(v) > MAX_TEXT:
                raise CertError("BAD_TEXT", f"{k} is a text of at most {MAX_TEXT} characters", k)
            out[k] = v.strip()
        elif k == "subsystem":
            if v not in {a for a, _ in data()["subsystems"]}:
                raise CertError("BAD_SUBSYSTEM", f"no subsystem {v!r}", k)
            out[k] = v
        else:
            raise CertError("BAD_FIELD", f"a row has no field {k!r}", str(k))
    return out


def edited(stored: dict | None, patch: dict) -> dict | None:
    """patch: {"rows": {id: {field: value} or null for the row as it came}}, {"hide": id}, {"show": id}, {"add": row}, {"remove": id}, {"reset": true}."""
    if not isinstance(patch, dict) or not patch:
        raise CertError("BAD_PATCH", "say what to change", "rows")
    new = {} if patch.get("reset") else copy.deepcopy(stored or {})
    own = {r["id"]: r for r in new.get("own") or []}
    for rid, cells in (patch.get("rows") or {}).items():
        rows = new.setdefault("rows", {})
        if rid in own:
            own[rid].update(_cells(cells))
        elif cells is None:
            rows.pop(rid, None)
        else:
            rows[str(rid)[:120]] = {**rows.get(rid, {}), **_cells(cells)}
    hidden = set(new.get("hidden") or [])
    if patch.get("hide"):
        hidden.add(str(patch["hide"])[:120])
    hidden.discard(patch.get("show"))
    if patch.get("add") is not None:
        r = {"subsystem": "operations", "item": "", "mode": "", "s": 5, "o": 3, "d": 5, **_cells(patch["add"])}
        if not r["mode"]:
            raise CertError("EMPTY_ROW", "say what can fail", "mode")
        if len(own) >= MAX_OWN:
            raise CertError("TOO_MANY_ROWS", f"at most {MAX_OWN} rows of your own", "add")
        n = max([int(i.split(":")[1]) for i in own if i.split(":")[1].isdigit()], default=0) + 1
        own[f"own:{n}"] = {"id": f"own:{n}", **r}
    own.pop(patch.get("remove"), None)
    new["own"], new["hidden"] = list(own.values()), sorted(hidden)
    return {k: v for k, v in new.items() if v} or None


def section(ctx: Any, doc: Any, stored: dict | None = None) -> dict:
    """The printed table, one group per subsystem, its note first."""
    from ..reports.kinds import T, count
    fmt, t = doc.fmt, table(ctx, stored)
    sec = doc.section("fmea", "Failure modes and effects")
    sec.callout("warning", T(fmt, t["note_long"], "fmea.note"))
    sec.kv([(t["scales"][k]["title"], [count(fmt, 1, f"fmea.{k}.lo"), f" {t['scales'][k]['low']}, ", count(fmt, 10, f"fmea.{k}.hi"), f" {t['scales'][k]['high']}"]) for k in SCORES]
           + [("Priority", "severity times occurrence times detection: the higher, the sooner to work on")])
    for s in t["subsystems"]:
        rows = [r for r in t["rows"] if r["subsystem"] == s["id"] and not r["hidden"]]
        if not rows:
            continue
        sec.para(s["title"], style="group")
        out = []
        for r in rows:
            k = f"fmea.{r['id']}"
            mode = [T(fmt, r["mode"], f"{k}.mode")]
            for i, x in enumerate(r["seeds"]):
                if x["text"] != r["mode"]:
                    mode += [" Found by the app: ", T(fmt, x["text"], f"{k}.seed{i}"), "."]
            out.append([T(fmt, r["item"] or "—", f"{k}.item"), mode, T(fmt, r["effect"] or "To fill in", f"{k}.effect"), T(fmt, r["cause"] or "To fill in", f"{k}.cause"),
                        [T(fmt, r["control"] or "To fill in", f"{k}.control"), *([" Action: ", T(fmt, r["action"], f"{k}.action")] if r["action"] else [])],
                        *(count(fmt, r[q], f"{k}.{q}") for q in SCORES), count(fmt, r["priority"], f"{k}.rpn")])
        sec.table(["Item", "Failure mode", "Effect", "Cause", "Control", "S", "O", "D", "S×O×D"], out, [0.11, 0.22, 0.15, 0.15, 0.17, 0.04, 0.04, 0.04, 0.08])
    return t
