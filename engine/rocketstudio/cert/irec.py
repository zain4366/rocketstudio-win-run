"""Automatic checks against the IREC Design, Test and Evaluation Guide (CERT-09; T25, ADR-025), and the guide's static-fire file.

The limits are data (data/rules/irec_rules.json) with the edition they were read from, its date and a link; the user can change each, and the
changes are kept in the project. Every answer carries "check the current rules". Nothing is solved here: the checks read the project's 6-DOF
flight, its design and its test data.

    measures(ctx)            what the rules need to know of the project, or why it is not known
    evaluate(m, limits)      [{id, title, section, verdict, value, limits, why, page}]; verdict: pass, fail, na
    state(ctx, stored)       both, with the source
    merge_limits(stored, id, field, value)   the user's own limit, stored only where it differs from the file
    static_csv(record)       "Time (sec),Pressure (pascals),Thrust (newtons)" and every sample of a hot-fire record

Two points the guide leaves to the reader, and what is done here: the margin in percent of length is the margin in calibers times the reference
diameter over the length of what is flying (after a separation, of the stages that fly on); the smallest margin is looked for from lift-off to
the last burnout, the largest up to the first deployment.
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

from . import CertError, DATE_RE, rules_path

CSV_HEADER = "Time (sec),Pressure (pascals),Thrust (newtons)"
SOUND = 1.0


def load(path: Any = None) -> dict:
    p = path or rules_path().with_name("irec_rules.json")
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CertError("RULES_UNREADABLE", f"the competition rules file cannot be read: {exc}", fix=str(p)) from None
    src = d.get("source") or {}
    if not (DATE_RE.match(str(src.get("date"))) and str(src.get("url", "")).startswith("https://") and src.get("edition")):
        raise CertError("RULES_INCOMPLETE", "the competition rules file does not name its edition, date and link", fix=str(p))
    return d


# ================================================================================ what the project gives

def _legs(ctx: Any, result: dict, flight_values: dict) -> list[dict]:
    """[{t0, t1, length_m, name}]: what flies together, from lift-off on."""
    from ..design import scene
    rocket = (((ctx.design() or {}).get("design") or {}).get("rocket")) or {}
    legs = ((flight_values.get("staging") or {}).get("legs")) or [{"t0_s": 0.0, "t1_s": math.inf, "attached": [s.get("name") for s in rocket.get("children") or []]}]
    out = []
    for g in legs:
        names = set(g.get("attached") or [])
        part = {**rocket, "children": [s for s in rocket.get("children") or [] if s.get("name") in names]}
        n = len(part["children"])
        try:
            L = float(scene.build({"rocket": part})["length_m"])
        except Exception:  # noqa: BLE001 - a rocket the scene cannot draw has no length to divide by
            L = 0.0
        out.append({"t0": float(g["t0_s"]), "t1": float(g["t1_s"]), "length_m": L, "name": "the whole rocket" if n == len(rocket.get("children") or []) else " and ".join(sorted(names))})
    return out


def measures(ctx: Any) -> dict:
    """{"flight": {...} or None, "why_flight", "span_cal", "why_span", "own_motor", "records": [...]}."""
    from ..reports.full import values
    out: dict[str, Any] = {"flight": None, "why_flight": "fly the rocket on the Flight page first", "span_cal": None, "why_span": "the rocket has no fins with a span", "records": []}
    fs = ctx.flight() or {}
    r = fs.get("result") or {}
    fv = values(ctx, "flight")
    if r and fv:
        sm = r.get("summary") or {}
        if r.get("engine") != "6dof":
            out["why_flight"] = "these checks read the 6-DOF flight; this one was flown with the 3-DOF estimate"
        else:
            out["flight"] = _flight(ctx, r, fv, sm)
            out["stale"] = fs.get("status") == "stale"
    d = (ctx.design() or {}).get("design") or {}
    if d.get("rocket"):
        out["span_cal"] = _span(d["rocket"])
    td = ctx.inputs("test_data") or {}
    out["records"] = [{"id": x.get("id"), "name": x.get("name"), "kind": x.get("kind"), "ready": {"time", "pc", "thrust"} <= set(x.get("channels") or {})} for x in td.get("records") or []]
    cfg = next((c for c in values(ctx, "motor_library").get("configurations") or [] if c.get("id") == values(ctx, "motor_library").get("active")), {})
    mounts = [m for s in cfg.get("stages") or [] for m in s.get("mounts") or []]
    out["own_motor"] = any(str(m.get("motor") or "").startswith("project:") for m in mounts) or (not mounts and bool(values(ctx, "solid") or values(ctx, "hybrid")))
    return out


def _span(rocket: dict) -> float | None:
    from ..design import model
    from ..design.massprops import fin_planform, resolve_auto
    rk = copy.deepcopy(rocket)
    resolve_auto(rk)
    wide = max((2 * c["outer_radius_m"] for c, _ in model.walk(rk) if c["type"] == "body_tube"), default=0.0)
    spans = [float(fin_planform(c).span) for c, _ in model.walk(rk) if c["type"] in ("trapezoid_fins", "elliptical_fins", "freeform_fins")]
    spans += [2 * c["outer_radius_m"] for c, _ in model.walk(rk) if c["type"] == "tube_fins"]
    return min(spans) / wide if spans and wide > 0 else None


def _flight(ctx: Any, r: dict, fv: dict, sm: dict) -> dict:
    ser = ctx.get("irec:series", lambda: ctx.sc.session.peek("flight", lambda v, *_: {"t": list(v["series"]["t"]), "margin": list(v["series"]["vars"].get("stability_margin") or [])})) or {}
    D = 2.0 * math.sqrt(float((fv.get("adapter") or {}).get("ref_area_m2") or 0.0) / math.pi)
    legs = _legs(ctx, r, fv)
    burns = (fv.get("staging") or {}).get("burns") or []
    t_bo = max([b["t_burnout_s"] for b in burns if b.get("t_burnout_s") is not None] or [sm.get("burnout_t_s") or 0.0])
    deps = [d for d in r.get("deployments") or [] if d.get("trigger_t_s") is not None]
    t_dep = min((d["trigger_t_s"] for d in deps), default=sm.get("apogee_t_s") or math.inf)

    def pct(cal: float, t: float) -> tuple[float, str] | None:
        g = next((g for g in legs if g["t0"] <= t < g["t1"]), legs[-1])
        return (100.0 * cal * D / g["length_m"], g["name"]) if g["length_m"] > 0 else None
    pts = [(t, *p) for t, y in zip(ser.get("t") or [], ser.get("margin") or []) if y is not None and math.isfinite(y) and t <= max(t_bo, t_dep) for p in [pct(y, t)] if p]
    low = min((p for p in pts if p[0] <= t_bo), key=lambda p: p[1], default=None)
    high = max((p for p in pts if p[0] <= t_dep), key=lambda p: p[1], default=None)
    t0 = fv.get("adapter", {}).get("static_margin_t0_cal")
    at0 = pct(float(t0), 0.0) if isinstance(t0, (int, float)) else None
    mains = [d for d in deps if d.get("role") == "main"]
    main = max(mains, key=lambda d: d["trigger_t_s"], default=None)
    moments = sorted({round(d["trigger_t_s"], 1) for d in deps})
    return {"supersonic": (sm.get("max_mach") or 0.0) >= SOUND, "max_mach": sm.get("max_mach"), "margin_low": low, "margin_high": high, "margin_launch": at0,
            "rail_exit_m_s": sm.get("rail_exit_speed_m_s"), "apogee_m": sm.get("apogee_agl_m"), "events": len(moments),
            "main_altitude_m": (main or {}).get("trigger_altitude_agl_m") if len(moments) > 1 else None, "main_speed_m_s": sm.get("main_deploy_speed_m_s") if len(moments) > 1 else None,
            "landing_m_s": sm.get("impact_vertical_m_s") if sm.get("impact_vertical_m_s") is not None else sm.get("main_descent_m_s"),
            "to_apogee": sm.get("apogee_t_s") is not None and len(ser.get("t") or []) > 2}


# ================================================================================ the rules

def limits_of(rules: dict, stored: dict | None) -> dict[str, dict[str, float]]:
    own = (stored or {}).get("limits") or {}
    return {r["id"]: {x["field"]: float((own.get(r["id"]) or {}).get(x["field"], x["value"])) for x in r["limits"]} for r in rules["rules"]}


def evaluate(m: dict, limits: dict[str, dict[str, float]], rules: dict | None = None) -> list[dict]:
    """One row per rule. A value exactly at a limit is inside it, but for the landing speed, which the guide wants below its limit."""
    rules = rules or load()
    f = m.get("flight")
    out = []

    def judge(rid: str) -> tuple[str, Any, str]:
        lim = limits[rid]
        if rid == "fin_span":
            v = m.get("span_cal")
            return ("na", None, m.get("why_span") or "") if v is None else ("pass" if v >= lim["min_cal"] else "fail", v, "")
        if rid == "static_fire_csv":
            ready = [x for x in m.get("records") or [] if x["ready"] and x["kind"] == "hot_fire"]
            if ready:
                return "pass", len(ready), ""
            if not m.get("own_motor"):
                return "na", None, "the project flies a motor that is on sale, which needs no static fire of yours"
            return "fail", 0, "import the static fire with its pressure and its thrust on the Test Data page"
        if f is None:
            return "na" if rid != "ascent_graph" else "fail", None, m.get("why_flight") or ""
        if rid == "ascent_graph":
            return ("pass", None, "") if f["to_apogee"] else ("fail", None, "the flight does not reach its apogee")
        if rid in ("stability_min_subsonic", "stability_min_supersonic"):
            if f["supersonic"] != rid.endswith("supersonic"):
                return "na", None, "the flight stays below Mach 1" if rid.endswith("supersonic") else "the flight passes Mach 1"
            x = f["margin_low"]
            return ("na", None, "the flight has no stability margin") if x is None else ("pass" if x[1] >= lim["min_pct"] else "fail", x[1], f"{x[2]}, {x[0]:.1f} s after lift-off")
        if rid == "stability_max_launch":
            x = f["margin_launch"]
            return ("na", None, "the flight has no stability margin") if x is None else ("pass" if x[0] <= lim["max_pct"] else "fail", x[0], "")
        if rid == "stability_max_flight":
            x = f["margin_high"]
            return ("na", None, "the flight has no stability margin") if x is None else ("pass" if x[1] <= lim["max_pct"] else "fail", x[1], f"{x[2]}, {x[0]:.1f} s after lift-off")
        if rid == "rail_departure":
            v = f["rail_exit_m_s"]
            return ("na", None, "the flight has no rail exit") if v is None else ("pass" if v >= lim["min_m_s"] else "fail", v, "")
        if rid == "landing_descent":
            v = f["landing_m_s"]
            return ("fail", None, "nothing opens before it lands") if not f["events"] else ("na", None, "the flight does not reach the ground") if v is None else ("pass" if v < lim["max_m_s"] else "fail", v, "")
        if rid == "dual_deployment":
            if f["apogee_m"] is None or f["apogee_m"] <= lim["above_m"]:
                return "na", f["events"], "the apogee is below the limit"
            return "pass" if f["events"] >= 2 else "fail", f["events"], "" if f["events"] >= 2 else "one event only"
        one = "one deployment only"
        if rid == "drogue_descent":
            v = f["main_speed_m_s"]
            return ("na", None, one) if v is None else ("pass" if lim["min_m_s"] <= v <= lim["max_m_s"] else "fail", v, "")
        if rid == "main_altitude":
            v = f["main_altitude_m"]
            return ("na", None, one) if v is None else ("pass" if v <= lim["max_m"] else "fail", v, "")
        raise CertError("UNKNOWN_RULE", f"no way to check the rule {rid!r}", rid)

    for r in rules["rules"]:
        verdict, value, why = judge(r["id"])
        out.append({**{k: r[k] for k in ("id", "title", "section", "what", "page", "how")}, "verdict": verdict, "value": value, "why": why,
                    "limits": [{**x, "value": limits[r["id"]][x["field"]], "file_value": x["value"], "edited": limits[r["id"]][x["field"]] != x["value"]} for x in r["limits"]]})
    return out


def state(ctx: Any, stored: dict | None = None) -> dict:
    rules = load()
    m = measures(ctx)
    rows = evaluate(m, limits_of(rules, stored), rules)
    return {"source": rules["source"], "read": rules["read"], "guidance": rules["guidance"], "note": rules["note"], "rows": rows, "stale": bool(m.get("stale")),
            "records": m["records"], "count": {v: sum(r["verdict"] == v for r in rows) for v in ("pass", "fail", "na")}}


def merge_limits(stored: dict | None, rule: str, field: str, value: Any) -> dict | None:
    """The stored part ({"limits": {rule: {field: value}}}) after one change; None as the value gives the file's limit back."""
    r = next((x for x in load()["rules"] if x["id"] == rule), None)
    lim = next((x for x in (r or {}).get("limits") or [] if x["field"] == field), None)
    if lim is None:
        raise CertError("UNKNOWN_LIMIT", f"no limit {field!r} in the rule {rule!r}", "field")
    new = copy.deepcopy(stored or {})
    own = new.setdefault("limits", {}).setdefault(rule, {})
    if value is None or value == lim["value"]:
        own.pop(field, None)
    else:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1e5:
            raise CertError("BAD_LIMIT", "a limit is a number from 0 to 100 000", field)
        own[field] = float(value)
    new["limits"] = {k: v for k, v in new["limits"].items() if v}
    return {k: v for k, v in new.items() if v} or None


# ================================================================================ printed, and the CSV

def _show(fmt: Any, v: Any, kind: str, key: str) -> list:
    if v is None:
        return ["—"]
    if kind == "percent":
        return [fmt.n(v, key, 3), " % of the length"]
    if kind == "diameters":
        return [fmt.n(v, key, 3), " diameters"]
    return [fmt.q(v, kind, key)]


VALUE_KIND = {"dual_deployment": "count", "static_fire_csv": "count"}


def section(ctx: Any, doc: Any, stored: dict | None = None) -> dict:
    from ..reports.kinds import T, count
    fmt, s = doc.fmt, state(ctx, stored)
    sec = doc.section("irec", "Checks against the competition's guide")
    src = s["source"]
    sec.callout("info", T(fmt, s["guidance"], "irec.guidance"), " ", T(fmt, s["note"], "irec.note"))
    sec.kv([("Guide", T(fmt, src["title"], "irec.title")), ("Edition", T(fmt, src["edition"], "irec.edition")), ("In force since", T(fmt, src["date"], "irec.date")),
            ("Published by", T(fmt, src["publisher"], "irec.publisher"))], cols=2)
    rows = []
    for r in s["rows"]:
        k = f"irec.{r['id']}"
        kind = VALUE_KIND.get(r["id"]) or (r["limits"][0]["kind"] if r["limits"] else "text")
        val = [count(fmt, r["value"], f"{k}.v"), " events" if r["id"] == "dual_deployment" else " records"] if kind == "count" and r["value"] is not None else ["—"] if kind in ("text", "count") else _show(fmt, r["value"], kind, f"{k}.v")
        lim: list = []
        for x in r["limits"]:
            lim += [*([", "] if lim else []), x["label"], " ", *_show(fmt, x["value"], x["kind"], f"{k}.{x['field']}"), *([" (changed by you)"] if x["edited"] else [])]
        rows.append([[T(fmt, r["title"], f"{k}.t"), " (", T(fmt, r["section"], f"{k}.s"), ")"], val, lim or ["in the pack"],
                     [{"pass": "Pass", "fail": "Fail", "na": "Not checked"}[r["verdict"]], *([": ", T(fmt, r["why"], f"{k}.why")] if r["why"] else [])]])
    sec.table(["Point of the guide", "This rocket", "Limit", "Verdict"], rows, [0.36, 0.18, 0.22, 0.24])
    return s


def static_csv(record: dict) -> str:
    """The guide's static-fire file: seconds, pascals, newtons, every sample as it was imported (shortest text that reads back the same)."""
    ch = (record or {}).get("channels") or {}
    if not {"time", "pc", "thrust"} <= set(ch):
        gone = [w for k, w in (("time", "a time"), ("pc", "a chamber pressure"), ("thrust", "a thrust")) if k not in ch]
        raise CertError("NOT_ENOUGH_CHANNELS", f"the record has no {' and no '.join(w.split(' ', 1)[1] for w in gone)}", "record_id", "import the static fire again and choose a column for each")
    rows = [f"{float(t)!r},{float(p)!r},{float(f)!r}" for t, p, f in zip(ch["time"], ch["pc"], ch["thrust"])]
    return "\r\n".join([CSV_HEADER, *rows, ""])
