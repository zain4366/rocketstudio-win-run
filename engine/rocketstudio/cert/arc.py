"""American Rocketry Challenge mode (CERT-08; T24a, ADR-028): the season's rules, a check of the design, the score and its spread.

The limits are data (data/rules/arc_rules.json) with the rules' year, edition, date and a link; the user can change each, and the year, and the
changes are kept in the project (fly-day settings, part "arc"). Every answer carries "check the current rules". Nothing is solved here: the
checks read the design, the score reads the project's flight and Monte Carlo. No result becomes stale through this part.

    score(reading_ft, times_s, goal_ft, limits)        the points of one flight, as the rules count them
    reading_ft(env, apogee)                            what a barometric altimeter shows for a simulated height, in whole feet
    distribution(rows, goal_ft, limits)                the points of every Monte Carlo run, their statistics, the expected best two of three
    evaluate(m, limits, rules)                         one row per rule: pass, fail, na, or hand (the points only a person can check)
    egg_commands(design, place, mass, rules)           the edits that put the eggs in (one undo step)
    state(ctx, stored) · merge(stored, patch) · section(ctx, doc, stored)

The score is counted in feet and seconds because the rules count them; every other number is SI.
"""

from __future__ import annotations

import copy
import json
import math
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

from . import CertError, DATE_RE, rules_path

FT = 0.3048
EPS = 1e-9
EVENTS = ("qualification", "finals")
KINDS = ("practice", "qualification", "finals")
FLIGHTS_MAX = 40
POINTS_SHOWN = 1500
BOUNDS = {"count": (0, 100), "feet": (0.0, 100_000.0), "seconds": (0.0, 3600.0), "points": (0.0, 1000.0), "mass": (0.0, 1000.0), "length": (0.0, 100.0), "impulse": (0.0, 1e6)}
PAIRS = {"eggs": ("min_kg", "max_kg"), "finals_goal": ("min_ft", "max_ft"), "duration": ("min_s", "max_s"), "flights": ("counted", "flown")}          # the first at most the second


def load(path: Any = None) -> dict:
    p = path or rules_path().with_name("arc_rules.json")
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CertError("RULES_UNREADABLE", f"the Rocketry Challenge rules file cannot be read: {exc}", fix=str(p)) from None
    src = d.get("source") or {}
    if not (DATE_RE.match(str(src.get("date"))) and DATE_RE.match(str(d.get("read"))) and str(src.get("url", "")).startswith("https://") and src.get("edition") and isinstance(src.get("year"), int)):
        raise CertError("RULES_INCOMPLETE", "the Rocketry Challenge rules file does not name its year, edition, date and link", fix=str(p))
    return d


def limits_of(rules: dict, stored: dict | None = None) -> dict[str, dict[str, float]]:
    own = (stored or {}).get("limits") or {}
    return {r["id"]: {x["field"]: (own.get(r["id"]) or {}).get(x["field"], x["value"]) for x in r["limits"]} for r in rules["rules"]}


# ================================================================================ the score

def _dec(x: Any) -> Decimal:
    return Decimal(repr(float(x)))


def _number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def score(reading_ft: Any, times_s: list, goal_ft: float, limits: dict, eggs_ok: bool = True) -> dict:
    """Points of one flight (fewer is better): a point per foot off the goal, four per second outside the time window. The time is the mean of the
    stopwatches that worked, to a hundredth of a second, half a hundredth up. Points are None, with the reason, for a flight that does not count."""
    out: dict[str, Any] = {"points": None, "altitude_points": None, "time_points": None, "time_s": None, "why": ""}
    times = [_dec(t) for t in times_s or [] if _number(t)]
    if times:
        t = (sum(times) / len(times)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        lo, hi, per_s = (_dec(limits[r][f]) for r, f in (("duration", "min_s"), ("duration", "max_s"), ("points", "per_s")))
        out.update(time_s=float(t), time_points=float(max(lo - t, t - hi, Decimal(0)) * per_s))
    if _number(reading_ft):
        out["altitude_points"] = float(abs(_dec(reading_ft) - _dec(goal_ft)) * _dec(limits["points"]["per_ft"]))
    if not eggs_ok:
        out["why"] = "an egg came back broken: the flight does not count"
    elif out["altitude_points"] is None:
        out["why"] = "no altimeter reading"
    elif out["time_points"] is None:
        out["why"] = "no time from a stopwatch"
    else:
        out["points"] = float(_dec(out["altitude_points"]) + _dec(out["time_points"]))
    return out


def best(points: list, counted: int) -> float | None:
    """The sum of the best `counted` flights; None as long as there are fewer."""
    ok = sorted(p for p in points if p is not None)
    return float(sum((_dec(p) for p in ok[:counted]), Decimal(0))) if len(ok) >= counted > 0 else None


def expected_best(points: list[float], flown: int, counted: int) -> float | None:
    """The mean of the sum of the best `counted` of `flown` flights, each drawn from these runs with equal chance: the exact mean of the order
    statistics of the runs, not another simulation."""
    s, n = sorted(points), len(points)
    if not n or not 1 <= counted <= flown:
        return None

    def below(u: float, j: int) -> float:                                # the chance that the j-th best of `flown` draws lies in the lower share u
        return math.fsum(math.comb(flown, r) * u ** r * (1.0 - u) ** (flown - r) for r in range(j, flown + 1))
    return math.fsum(x * (below((i + 1) / n, j) - below(i / n, j)) for j in range(1, counted + 1) for i, x in enumerate(s))


# ================================================================================ the altimeter

def pressure_height_m(p_Pa: float) -> float:
    """The height a barometric altimeter reads for a pressure: the US Standard Atmosphere 1976, first layer (below 11 km)."""
    from ..flight import atmosphere as atm
    h0, t0, lapse = atm._LAYERS[0]
    return h0 + t0 / lapse * ((p_Pa / atm._P_BASE[0]) ** (-lapse / atm.GMR) - 1.0)


def reader(env_values: dict | None) -> Callable[[float], float]:
    """height above the pad (m) -> what the altimeter shows, in whole feet: on a warm day less than the true height, on a cold day more."""
    from ..flight import environment
    prof = environment.profile_of(env_values)
    z0 = prof.elevation_m
    ground = pressure_height_m(prof.at(z0)[1])
    return lambda agl: float(math.floor((pressure_height_m(prof.at(z0 + agl)[1]) - ground) / FT + 0.5))


def reading_ft(env_values: dict | None, apogee_agl_m: float) -> float:
    return reader(env_values)(apogee_agl_m)


# ================================================================================ the spread

def distribution(rows: list[tuple[float, float]], goal_ft: float, limits: dict) -> dict:
    """rows: (altimeter reading in feet, seconds) of every run that landed."""
    from ..mc import stats
    s = [score(r, [t], goal_ft, limits) for r, t in rows]
    pts = [x["points"] for x in s]
    ok = [(r, x) for (r, _), x in zip(rows, s) if x["points"] is not None]
    n = len(ok)
    fl = limits["flights"]
    flown, counted = int(fl["flown"]), int(fl["counted"])
    step = max(1, math.ceil(n / POINTS_SHOWN))
    return {"n": n, "points": stats.table(pts), "histogram": stats.histogram(pts), "reading": stats.table([r for r, _ in ok]), "time": stats.table([x["time_s"] for _, x in ok]),
            "altitude_points": stats.table([x["altitude_points"] for _, x in ok]), "time_points": stats.table([x["time_points"] for _, x in ok]),
            "in_time": sum(x["time_points"] == 0.0 for _, x in ok) / n if n else None, "too_short": sum(x["time_s"] < limits["duration"]["min_s"] for _, x in ok) / n if n else None,
            "too_long": sum(x["time_s"] > limits["duration"]["max_s"] for _, x in ok) / n if n else None, "too_low": sum(r < goal_ft for r, _ in ok) / n if n else None,
            "best": {"flown": flown, "counted": counted, "expected": expected_best([x["points"] for _, x in ok], flown, counted)},
            "runs": [[r, x["time_s"], x["points"]] for r, x in ok[::step]]}


# ================================================================================ what the project gives

def measures(ctx: Any) -> dict:
    """What the rules need to know of the design; None where it is not known."""
    m: dict[str, Any] = {"design": False}
    d = (ctx.design() or {}).get("design") or {}
    if not d.get("rocket"):
        return m
    from ..api import t13
    from ..design import model, scene
    from ..design.massprops import resolve_auto
    from ..flight import environment
    m.update(design=True, quick=d.get("quick") is not None)
    rk = copy.deepcopy(d["rocket"])
    resolve_auto(rk)
    parts = [c for c, _ in model.walk(rk)]
    m["tubes"] = [(2.0 * float(c["outer_radius_m"]), float(c["length_m"])) for c in parts if c["type"] == "body_tube"]
    m["stages"] = sum(c["type"] in ("stage", "booster") for c in parts)
    m["parachutes"] = sum(c["type"] == "parachute" and (c.get("deploy") or {}).get("event") != "never" for c in parts)
    m["payload_kg"] = [_mass_of(c) for c in parts if c["type"] == "mass_component" and c.get("kind") == "payload"]
    try:
        side = [x for x in scene.build({"rocket": rk})["side"] if x["x1"] > x["x0"]]
        m["length_m"] = max(x["x1"] for x in side) - min(x["x0"] for x in side) if side else None
    except Exception:  # noqa: BLE001 - a rocket the scene cannot draw has no length to judge
        m["length_m"] = None
    live = ctx.live() or {}
    m["mass_kg"] = (live.get("mass") or {}).get("launch_kg")
    ml = ctx.get("arc:motors", lambda: t13._ml_values(ctx.sc)) or {}
    conf = next((c for c in ml.get("configurations") or [] if c.get("id") == ml.get("active")), {})
    mounts = [x for s in conf.get("stages") or [] for x in s.get("mounts") or [] if x.get("motor")]
    linked = bool((live.get("motor") or {}).get("designations"))
    m["motors_Ns"] = [float(x["motor_total_impulse_Ns"]) for x in mounts if x.get("motor_total_impulse_Ns")] if linked else []
    m["impulse_Ns"] = float(conf["total_impulse_Ns"]) if linked and conf.get("total_impulse_Ns") else None
    try:
        m["guidance_m"] = float(environment.resolve(ctx.inputs("environment") or {})["rail"]["length_m"])
    except ValueError:
        m["guidance_m"] = None
    return m


def _mass_of(c: dict) -> float:
    own = (c.get("overrides") or {}).get("mass_kg")
    return float(own if own is not None else c.get("mass_kg") or 0.0)


# ================================================================================ the rules

def evaluate(m: dict, limits: dict, rules: dict | None = None) -> list[dict]:
    """One row per rule of the design. A value exactly at a limit is inside it. Rules that need something the project lacks say so ("na")."""
    rules = rules or load()

    def judge(rid: str) -> tuple[str, list, str]:
        lim = limits[rid]
        if not m.get("design"):
            return "na", [], "build or import the rocket first"
        if m.get("quick") and rid in ("overall_length", "large_tube", "second_tube", "parachute", "eggs"):
            return "na", [], "the rocket has only a mass, a diameter and a drag number (quick mode)"
        yes = lambda ok: "pass" if ok else "fail"  # noqa: E731
        if rid == "liftoff_mass":
            v = m.get("mass_kg")
            if v is None:
                return "na", [], "the rocket has no mass yet"
            if not m.get("motors_Ns"):
                return ("fail", [(v, "mass")], "too heavy even without a motor") if v > lim["max_kg"] + EPS else ("na", [(v, "mass")], "without a motor: choose one to weigh the rocket at lift-off")
            return yes(v <= lim["max_kg"] + EPS), [(v, "mass")], "" if v <= lim["max_kg"] + EPS else "too heavy"
        if rid == "overall_length":
            v = m.get("length_m")
            return ("na", [], "the rocket has no length yet") if v is None else (yes(v >= lim["min_m"] - EPS), [(v, "length")], "" if v >= lim["min_m"] - EPS else "too short")
        if rid in ("large_tube", "second_tube"):
            tubes, big = m.get("tubes") or [], limits["large_tube"]
            if not tubes:
                return "fail", [], "the rocket has no body tube"
            fits = [t for t in tubes if t[0] >= big["min_diameter_m"] - EPS and t[1] >= big["min_length_m"] - EPS]
            best_ = max(fits or tubes, key=lambda t: (t[0], t[1]))
            if rid == "large_tube":
                return yes(bool(fits)), [(best_[0], "length"), (best_[1], "length")], "" if fits else "no body tube is wide and long enough; this is the widest"
            other = [abs(t[0] - best_[0]) for t in tubes if t is not best_]
            if not other:
                return "fail", [], "the rocket has only one body tube"
            return yes(max(other) >= lim["min_step_m"] - EPS), [(max(other), "length")], "" if max(other) >= lim["min_step_m"] - EPS else "the diameters are too much alike"
        if rid == "one_stage":
            return yes(m["stages"] <= lim["max_count"]), [(m["stages"], "count")], "" if m["stages"] <= lim["max_count"] else "more than one stage"
        if rid in ("motor_class", "total_impulse"):
            v = (max(m["motors_Ns"]) if m.get("motors_Ns") else None) if rid == "motor_class" else m.get("impulse_Ns")
            return ("na", [], "choose a motor") if v is None else (yes(v <= lim["max_Ns"] + EPS), [(v, "impulse")], "" if v <= lim["max_Ns"] + EPS else "too much impulse")
        if rid == "parachute":
            ok = m["parachutes"] >= lim["min_count"]
            return yes(ok), [(m["parachutes"], "count")], "" if ok else "no parachute that opens"
        if rid == "eggs":
            n = sum(lim["min_kg"] - EPS <= x <= lim["max_kg"] + EPS for x in m["payload_kg"])
            return yes(n >= lim["count"]), [(n, "count")], "" if n >= lim["count"] else "add the eggs on this page" if not m["payload_kg"] else "not enough payload parts have an egg's mass"
        if rid == "guidance":
            v = m.get("guidance_m")
            return ("na", [], "the launch site's numbers cannot be read") if v is None else (yes(v >= lim["min_m"] - EPS), [(v, "length")], "" if v >= lim["min_m"] - EPS else "too short")
        raise CertError("UNKNOWN_RULE", f"no way to check the rule {rid!r}", rid)

    out = []
    for r in rules["rules"]:
        if r["group"] == "score":
            continue
        verdict, values, why = judge(r["id"]) if r["group"] == "design" else ("hand", [], "")
        out.append({**{k: r[k] for k in ("id", "group", "title", "section", "what", "how", "page", "tab")}, "verdict": verdict, "why": why, "values": [{"value": v, "kind": k} for v, k in values],
                    "limits": _limit_rows(r, limits)})
    return out


def _limit_rows(r: dict, limits: dict) -> list[dict]:
    return [{**x, "value": limits[r["id"]][x["field"]], "file_value": x["value"], "edited": limits[r["id"]][x["field"]] != x["value"]} for x in r["limits"]]


# ================================================================================ the eggs

def egg_places(design: dict | None, rules: dict) -> list[dict]:
    """The body tubes an egg fits into, the widest first."""
    from ..design import model
    from ..design.massprops import resolve_auto
    if not (design or {}).get("rocket"):
        return []
    rk = copy.deepcopy(design["rocket"])
    resolve_auto(rk)
    e, rows = rules["eggs"], []
    for c, _ in model.walk(rk):
        if c["type"] == "body_tube":
            wide = 2.0 * (float(c["outer_radius_m"]) - float(c.get("thickness_m") or 0.0))
            if wide >= e["diameter_m"] and float(c["length_m"]) >= e["length_m"]:
                rows.append({"id": c["id"], "name": c.get("name") or "Body tube", "inside_m": wide})
    return sorted(rows, key=lambda x: -x["inside_m"])


def egg_commands(design: dict, place: str | None, mass_kg: float | None, rules: dict, limits: dict) -> list[dict]:
    """The Rocket Designer's own edits: one payload part per egg, side by side along the middle of the tube."""
    lim, e = limits["eggs"], rules["eggs"]
    places = egg_places(design, rules)
    if not places:
        raise CertError("NO_PLACE", "no body tube is wide enough for an egg", "place", "the eggs need a tube of at least 45 mm inside")
    at = places[0]["id"] if place is None else place
    if at not in {p["id"] for p in places}:
        raise CertError("NO_PLACE", "an egg does not fit there", "place", "choose one of the tubes in the list")
    mass = mass_kg if mass_kg is not None else e["mass_kg"] if lim["min_kg"] <= e["mass_kg"] <= lim["max_kg"] else (lim["min_kg"] + lim["max_kg"]) / 2.0
    if not _number(mass) or not lim["min_kg"] - EPS <= mass <= lim["max_kg"] + EPS:
        raise CertError("BAD_MASS", "the rules ask for another egg mass", "mass_kg", "enter a mass inside the range of the rules")
    aboard = sum(lim["min_kg"] - EPS <= x <= lim["max_kg"] + EPS for x in _payloads(design))
    n = int(lim["count"]) - aboard
    if n <= 0:
        raise CertError("EGGS_ABOARD", "the eggs are already on board", "place", "change or delete them in the Rocket Designer")
    L = e["length_m"]
    return [{"op": "add", "type": "mass_component", "parent": at,
             "fields": {"name": f"Egg {aboard + i + 1}", "kind": "payload", "mass_kg": float(mass), "packed_length_m": L, "packed_radius_m": e["diameter_m"] / 2.0,
                        "position": {"method": "middle", "offset": round((i - (n - 1) / 2.0) * L, 6)}}} for i in range(n)]


def _payloads(design: dict) -> list[float]:
    from ..design import model
    return [_mass_of(c) for c, _ in model.walk(design["rocket"]) if c["type"] == "mass_component" and c.get("kind") == "payload"]


# ================================================================================ everything at once

def _flight(ctx: Any, goal: float, limits: dict, read: Callable[[float], float]) -> dict:
    fs = ctx.flight() or {}
    sm = ((fs.get("result") or {}).get("summary")) or {}
    agl, t = sm.get("apogee_agl_m"), sm.get("flight_time_s")
    if not _number(agl):
        return {"status": fs.get("status") or "absent", "why": "fly the rocket on the Flight page", "page": "flight"}
    r = read(agl)
    out = {"status": fs.get("status"), "engine": (fs.get("result") or {}).get("engine"), "apogee_m": agl, "reading_ft": r, "time_s": t, **{k: v for k, v in score(r, [t], goal, limits).items() if k != "time_s"}}
    return {**out, "why": out["why"] and "the flight does not reach the ground"}


def _spread(ctx: Any, goal: float, limits: dict, read: Callable[[float], float]) -> dict:
    def pick(v: Any, result_status: Any, status: str, *_: Any) -> dict:
        if result_status != "solved" or not (v or {}).get("runs"):
            return {"status": status, "rows": []}
        out = v["runs"]["out"]
        return {"status": status, "seed": v.get("seed"), "failed": len(v.get("failed") or []),
                "rows": [(a, t) for ok, a, t in zip(v["runs"]["ok"], out["apogee_agl_m"], out["flight_time_s"]) if ok and _number(a) and _number(t)]}
    m = ctx.sc.session.peek("mc", pick)
    rows = m.pop("rows")
    if not rows:
        return {**m, "why": "run the Monte Carlo to see how the score spreads", "page": "monte-carlo"}
    return {**m, "why": "", **distribution([(read(a), t) for a, t in rows], goal, limits)}


def goal_of(stored: dict | None, limits: dict) -> tuple[str, float]:
    """(event, goal in feet). The finals' goal is the user's own, inside the rules' range; the middle of the range until it is entered."""
    event = (stored or {}).get("event") or "qualification"
    if event == "finals":
        lo, hi = limits["finals_goal"]["min_ft"], limits["finals_goal"]["max_ft"]
        g = (stored or {}).get("finals_goal_ft")
        return event, float(g if g is not None and lo <= g <= hi else (lo + hi) / 2.0)
    return event, float(limits["altitude_goal"]["goal_ft"])


def _sheet(stored: dict | None, limits: dict) -> dict:
    rows = []
    for f in (stored or {}).get("flights") or []:
        goal = f.get("goal_ft") if f["kind"] == "finals" and f.get("goal_ft") is not None else goal_of({**(stored or {}), "event": "finals" if f["kind"] == "finals" else "qualification"}, limits)[1]
        s = score(f.get("reading_ft"), f.get("times_s") or [], goal, limits, f.get("eggs_ok", True))
        rows.append({**f, "goal_ft": goal, "mean_time_s": s["time_s"], **{k: s[k] for k in ("points", "altitude_points", "time_points", "why")}})
    n = int(limits["flights"]["counted"])
    q = [r["points"] for r in rows if r["kind"] == "qualification"]
    f = [r["points"] for r in rows if r["kind"] == "finals"]
    return {"rows": rows, "qualification": {"flown": len(q), "at_most": int(limits["flights"]["flown"]), "counted": n, "sum": best(q, n)}, "finals": {"flown": len(f), "sum": best(f, len(f)) if len(f) > 1 else None}}


def source_of(rules: dict, stored: dict | None = None) -> dict:
    """The rules' year, edition, date and link, and what the user changed."""
    own_year = (stored or {}).get("year")
    changed = sum(len(v) for v in ((stored or {}).get("limits") or {}).values())
    return {**rules["source"], "year": own_year or rules["source"]["year"], "file_year": rules["source"]["year"], "own_year": own_year is not None, "changed": changed}


def state(ctx: Any, stored: dict | None = None) -> dict:
    rules = load()
    limits = limits_of(rules, stored)
    event, goal = goal_of(stored, limits)
    rows = evaluate(measures(ctx), limits, rules)
    from ..flight import environment
    try:
        env = environment.resolve(ctx.inputs("environment") or {})
    except ValueError:
        env = None
    read = reader(env)
    design = (ctx.design() or {}).get("design")
    lim = limits["eggs"]
    aboard = sum(lim["min_kg"] - EPS <= x <= lim["max_kg"] + EPS for x in _payloads(design)) if (design or {}).get("rocket") else 0
    places = egg_places(design, rules)
    why = "" if places and aboard < lim["count"] else "the eggs are on board" if aboard >= lim["count"] else "no body tube is wide enough for an egg" if (design or {}).get("rocket") else "build or import the rocket first"
    return {"source": source_of(rules, stored), "read": rules["read"], "guidance": rules["guidance"], "note": rules["note"], "season": rules["season"], "event": event, "goal_ft": goal,
            "goal_entered": event != "finals" or (stored or {}).get("finals_goal_ft") == goal, "rows": rows, "count": {v: sum(r["verdict"] == v for r in rows) for v in ("pass", "fail", "na", "hand")},
            "scoring": [{**{k: r[k] for k in ("id", "title", "section", "what")}, "limits": _limit_rows(r, limits)} for r in rules["rules"] if r["group"] == "score"],
            "flight": _flight(ctx, goal, limits, read), "spread": _spread(ctx, goal, limits, read), "sheet": _sheet(stored, limits),
            "eggs": {"aboard": aboard, "wanted": int(lim["count"]), "mass_kg": rules["eggs"]["mass_kg"], "min_kg": lim["min_kg"], "max_kg": lim["max_kg"], "places": places, "note": rules["eggs"]["note"], "why": why},
            "used": bool(stored)}


# ================================================================================ what the user changed

def merge(stored: dict | None, patch: dict) -> dict | None:
    """patch: {"limit": {"rule", "field", "value" or null}}, {"year": 2028 or null}, {"event"}, {"finals_goal_ft"}, {"add_flight": {...}}, {"flight": {"id", ...}},
    {"remove_flight": id}, {"reset": true} (the file's limits and year). None when nothing is left that differs."""
    if not isinstance(patch, dict) or not set(patch) & {"limit", "year", "event", "finals_goal_ft", "add_flight", "flight", "remove_flight", "reset"}:
        raise CertError("BAD_PATCH", "say what to change", "limit")
    rules, new = load(), copy.deepcopy(stored or {})
    if patch.get("reset"):
        new.pop("limits", None)
        new.pop("year", None)
    if "limit" in patch:
        _set_limit(rules, new, patch["limit"] if isinstance(patch["limit"], dict) else {})
    if "year" in patch:
        y = patch["year"]
        if y is not None and (isinstance(y, bool) or not isinstance(y, int) or not 2000 <= y <= 2100):
            raise CertError("BAD_YEAR", "the rules' year is a year such as 2028", "year")
        new["year"] = None if y == rules["source"]["year"] else y
    if "event" in patch:
        if patch["event"] not in EVENTS:
            raise CertError("BAD_EVENT", "the event is " + " or ".join(EVENTS), "event")
        new["event"] = patch["event"]
    limits = limits_of(rules, new)
    if "finals_goal_ft" in patch:
        new["finals_goal_ft"] = _goal(patch["finals_goal_ft"], limits)
    flights = new.setdefault("flights", [])
    if "add_flight" in patch:
        f = _flight_row(patch["add_flight"], {}, limits)
        if len(flights) >= FLIGHTS_MAX:
            raise CertError("TOO_MANY", f"at most {FLIGHTS_MAX} flights", "add_flight")
        flights.append({"id": uuid.uuid4().hex[:8], **f})
    if "flight" in patch:
        row = next((x for x in flights if x["id"] == (patch["flight"] or {}).get("id")), None)
        if row is None:
            raise CertError("UNKNOWN_FLIGHT", "no such flight in the sheet", "flight")
        row.update(_flight_row({k: v for k, v in patch["flight"].items() if k != "id"}, row, limits))
    if "remove_flight" in patch:
        if not any(x["id"] == patch["remove_flight"] for x in flights):
            raise CertError("UNKNOWN_FLIGHT", "no such flight in the sheet", "remove_flight")
        new["flights"] = flights = [x for x in flights if x["id"] != patch["remove_flight"]]
    if ("add_flight" in patch or "flight" in patch) and sum(x["kind"] == "qualification" for x in flights) > int(limits["flights"]["flown"]):
        raise CertError("TOO_MANY", f"the rules allow {int(limits['flights']['flown'])} qualification flights", "kind", "enter the others as practice flights")
    return {k: v for k, v in new.items() if v} or None


def _set_limit(rules: dict, new: dict, x: dict) -> None:
    rule, field, value = x.get("rule"), x.get("field"), x.get("value")
    r = next((r for r in rules["rules"] if r["id"] == rule), None)
    lim = next((y for y in (r or {}).get("limits") or [] if y["field"] == field), None)
    if lim is None:
        raise CertError("UNKNOWN_LIMIT", f"no limit {str(field)[:40]!r} in the rule {str(rule)[:40]!r}", "field")
    own = new.setdefault("limits", {}).setdefault(rule, {})
    if value is None or value == lim["value"]:
        own.pop(field, None)
    else:
        lo, hi = BOUNDS[lim["kind"]]
        if not _number(value) or not lo <= value <= hi or (lim["kind"] == "count" and value != int(value)):
            raise CertError("BAD_LIMIT", f"this limit is a {'whole ' if lim['kind'] == 'count' else ''}number from {lo:g} to {hi:g}", field)
        own[field] = int(value) if lim["kind"] == "count" else float(value)
    new["limits"] = {k: v for k, v in new["limits"].items() if v}
    if rule in PAIRS:
        now = limits_of(rules, new)[rule]
        if now[PAIRS[rule][0]] > now[PAIRS[rule][1]]:
            raise CertError("BAD_LIMIT", "the lower limit would be above the upper one", field, "change the other limit first")


def _goal(v: Any, limits: dict) -> float | None:
    lo, hi = limits["finals_goal"]["min_ft"], limits["finals_goal"]["max_ft"]
    if v is None:
        return None
    if not _number(v) or not lo <= v <= hi:
        raise CertError("BAD_GOAL", f"the finals' goal lies between {lo:g} and {hi:g} ft", "finals_goal_ft")
    return float(v)


def _flight_row(x: Any, old: dict, limits: dict) -> dict:
    if not isinstance(x, dict) or set(x) - {"date", "kind", "reading_ft", "times_s", "eggs_ok", "goal_ft", "note"}:
        raise CertError("BAD_FLIGHT", "a flight has a date, a kind, a reading, two times, the eggs' state and a note", "flight")
    f = {"date": "", "kind": "practice", "reading_ft": None, "times_s": [None, None], "eggs_ok": True, "note": "", **{k: v for k, v in old.items() if k != "id"}, **x}
    if f["date"] and not DATE_RE.match(str(f["date"])):
        raise CertError("BAD_DATE", "a date is written as 2027-03-14", "date")
    if f["kind"] not in KINDS:
        raise CertError("BAD_KIND", "a flight is " + ", ".join(KINDS), "kind")
    if f["reading_ft"] is not None and (not _number(f["reading_ft"]) or not 0 <= f["reading_ft"] <= 1e5):
        raise CertError("BAD_READING", "the altimeter's reading is a number of feet", "reading_ft")
    if not isinstance(f["times_s"], list) or len(f["times_s"]) != 2 or any(t is not None and (not _number(t) or not 0 < t <= 3600) for t in f["times_s"]):
        raise CertError("BAD_TIME", "two stopwatch times in seconds; leave one out if a watch failed", "times_s")
    if not isinstance(f["eggs_ok"], bool) or not isinstance(f["note"], str) or len(f["note"]) > 200:
        raise CertError("BAD_FLIGHT", "the eggs are whole or not, and a note has at most 200 characters", "note")
    if f.get("goal_ft") is not None:
        f["goal_ft"] = _goal(f["goal_ft"], limits)
    return {k: v for k, v in f.items() if v is not None or k == "reading_ft"}


# ================================================================================ the document

UNIT = {"feet": " ft", "seconds": " s", "points": " points", "count": ""}


def _show(fmt: Any, v: Any, kind: str, key: str) -> list:
    if v is None:
        return ["—"]
    if kind in UNIT:
        r = round(float(v), 2)                                        # as the rules count: whole feet, hundredths of a second and of a point
        digits = f"{abs(r):.2f}".rstrip("0").rstrip(".").replace(".", "").lstrip("0")
        return [fmt.n(r, key, max(1, len(digits))), UNIT[kind]]
    return [fmt.q(v, kind, key)]


def _limit_runs(fmt: Any, row: dict, k: str) -> list:
    out: list = []
    for x in row["limits"]:
        out += [*([", "] if out else []), x["label"], " ", *_show(fmt, x["value"], x["kind"], f"{k}.{x['field']}"), *([" (changed by you)"] if x["edited"] else [])]
    return out


def section(ctx: Any, doc: Any, stored: dict | None = None) -> dict:
    from ..reports.kinds import T
    fmt, s = doc.fmt, state(ctx, stored)
    src = s["source"]
    sec = doc.section("arc", "Checks against the American Rocketry Challenge rules")
    sec.callout("info", T(fmt, s["guidance"], "arc.guidance"), " ", T(fmt, s["note"], "arc.note"))
    sec.kv([("Rules", T(fmt, src["title"], "arc.title")), ("Year", [fmt.label(str(src["year"]), "arc.year"), *([" (entered by you)"] if src["own_year"] else [])]), ("Edition", T(fmt, src["edition"], "arc.edition")),
            ("Dated", T(fmt, src["date"], "arc.date")), ("Read on", T(fmt, s["read"], "arc.read")), ("Published by", T(fmt, src["publisher"], "arc.publisher"))], cols=1)
    sec.para("Link: ", T(fmt, src["url"], "arc.url"), style="small")
    word = {"pass": "Pass", "fail": "Fail", "na": "Not checked", "hand": "Check by hand"}
    year = lambda k: fmt.label(str(src["year"]), f"{k}.y")  # noqa: E731
    rows = []
    for r in s["rows"]:
        k = f"arc.{r['id']}"
        val: list = []
        for i, v in enumerate(r["values"]):
            val += [*([" × "] if val else []), *_show(fmt, v["value"], v["kind"], f"{k}.v{i}")]
        rows.append([[T(fmt, r["title"], f"{k}.t"), " (", T(fmt, r["section"], f"{k}.s"), ", ", year(k), ")"], val or ["—"], _limit_runs(fmt, r, k) or [T(fmt, r["what"], f"{k}.w")],
                     [word[r["verdict"]], *([": ", T(fmt, r["why"], f"{k}.why")] if r["why"] else [])]])
    sec.table(["Rule (section, year)", "This rocket", "Limit", "Verdict"], rows, [0.32, 0.18, 0.28, 0.22])
    sec = doc.section("arc-score", "The score")
    sec.table(["Rule (section, year)", "Value"], [[[T(fmt, r["title"], f"arc.{r['id']}.t"), " (", T(fmt, r["section"], f"arc.{r['id']}.s"), ", ", year(f"arc.{r['id']}"), ")"], _limit_runs(fmt, r, f"arc.{r['id']}")] for r in s["scoring"]], [0.5, 0.5])
    f, m = s["flight"], s["spread"]
    n = lambda v, key: _show(fmt, v, "points", key)  # noqa: E731
    if f.get("reading_ft") is None:
        sec.para("The simulated flight: ", f["why"], ".")
    else:
        sec.kv([("Goal", _show(fmt, s["goal_ft"], "feet", "arc.f.goal")), ("Altimeter would show", _show(fmt, f["reading_ft"], "feet", "arc.f.r")), ("Time in the air", _show(fmt, f["time_s"], "seconds", "arc.f.t")),
                ("Score of the simulated flight", n(f["points"], "arc.f.p"))], cols=2)
    if m.get("n"):
        sec.kv([("Monte Carlo runs", fmt.n(m["n"], "arc.m.n", 6)), ("Mean score", n(m["points"]["mean"], "arc.m.mean")), ("Middle score", n(m["points"]["p50"], "arc.m.p50")), ("Nineteen of twenty at most", n(m["points"]["p95"], "arc.m.p95")),
                (["Best ", fmt.n(m["best"]["counted"], "arc.m.c", 2), " of ", fmt.n(m["best"]["flown"], "arc.m.f", 2), ", on average"], n(m["best"]["expected"], "arc.m.best"))], cols=2)
        if m["status"] == "stale":
            sec.para("The Monte Carlo is older than the last change of the project.", style="small")
    else:
        sec.para("Monte Carlo: ", m["why"], ".")
    if s["sheet"]["rows"]:
        sec = doc.section("arc-flights", "Flights flown")
        out = []
        for i, r in enumerate(s["sheet"]["rows"]):
            k = f"arc.s{i}"
            out.append([T(fmt, r.get("date") or "—", f"{k}.d"), r["kind"].capitalize(), _show(fmt, r.get("reading_ft"), "feet", f"{k}.r"), _show(fmt, r["mean_time_s"], "seconds", f"{k}.t"), n(r["points"], f"{k}.p") if r["points"] is not None else [r["why"]]])
        sec.table(["Date", "Kind", "Altimeter", "Mean time", "Score"], out, [0.18, 0.2, 0.18, 0.18, 0.26])
        q = s["sheet"]["qualification"]
        if q["sum"] is not None:
            sec.para("Best ", fmt.n(q["counted"], "arc.q.n", 2), " qualification flights: ", *n(q["sum"], "arc.q.sum"), ".")
    return s
