"""Flight card (RPT-06, UX-FC1; T17): every field a club's flight card needs, filled from the solved project.

Fields come from the same page functions the screens use (Rocket Designer live numbers, Structures & Recovery, Flight, the
environment) and from what the flyer types on the card (flyer, certification number, date, launch site name). A field that
cannot be filled is never left blank: it says "Missing: <field>." and what to do. A field the flyer typed over is marked
"entered by hand". When a module the card quotes is stale, the card says so and names the module, and each field that reads it
carries "(stale)".
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

from .doc import Document, Num
from .kinds import DEG, Ctx, T, _check_rows, _stale_section, count, deg, quoted_status

FIELDS = [  # (id, label, the module it reads); verify_T17 FC_REQUIRED
    ("flyer", "Flyer", None), ("certification", "Certification level and number", None), ("date", "Date", None),
    ("rocket", "Rocket", "design"), ("motor", "Motor", "design"), ("motor_class", "Motor class", "design"),
    ("total_impulse", "Total impulse", "design"), ("liftoff_mass", "Mass at lift-off", "design"), ("cg", "CG", "design"),
    ("cp", "CP", "design"), ("stability", "Stability margin", "design"), ("apogee", "Predicted apogee", "flight"),
    ("max_speed", "Maximum speed", "flight"), ("rail_exit", "Rail-exit speed", "flight"),
    ("ejection_delay", "Recommended ejection delay", "flight"), ("recovery", "Recovery setup", "recovery"),
    ("deployment", "Deployment events and altitudes", "recovery"), ("launch_site", "Launch site", "environment"),
    ("rail", "Launch rail", "environment"), ("wind", "Wind", "environment"), ("safety_checks", "Safety-check results", "flight"),
    ("signoff_flyer", "Flyer signature", None), ("signoff_rso", "RSO/LCO signature", None),
]
FIX = {
    "flyer": "Enter the flyer's name on the Flight Card page.", "certification": "Choose the level on the Certification page and enter your number on the card.",
    "rocket": "Add a rocket on the Rocket Designer page.", "motor": "Put a motor in the motor mount (Rocket Designer or Motor Library).",
    "motor_class": "Put a motor in the motor mount.", "total_impulse": "Put a motor in the motor mount.",
    "liftoff_mass": "Add a rocket with a motor.", "cg": "Add a rocket with a motor.", "cp": "Add a rocket with fins.",
    "stability": "Add a rocket with a motor and fins.", "apogee": "Run the flight on the Flight page.", "max_speed": "Run the flight on the Flight page.",
    "rail_exit": "Run the flight on the Flight page.", "ejection_delay": "Run the flight on the Flight page.", "recovery": "Add a parachute or streamer in the Rocket Designer.",
    "deployment": "Add a recovery device and set when it deploys (Structures & Recovery).",
    "launch_site": "Enter the launch site on the card, or its position on the Flight page.", "rail": "Set the launch rail on the Flight page.",
    "wind": "Set the wind on the Flight page.", "safety_checks": "Run the flight on the Flight page.",
}
EVENT_WORDS = {"apogee": "at apogee", "altitude": "at altitude", "ejection": "at motor ejection", "launch": "by timer after lift-off",
               "accelerometer": "by accelerometer", "never": "never"}


def _missing(label: str, fid: str) -> str:
    return f"Missing: {label}. {FIX.get(fid, '')}".strip()


def card_fields(ctx: Ctx, card: dict, cert: dict) -> tuple[list[dict], dict]:
    """[{id, label, status: ok|missing|signoff, runs (text and Nums), flag, module, stale, entered}], and the card's status."""
    fmt = ctx.fmt
    status = quoted_status(ctx, "flight_card")
    stale_mods = {r["id"] for r in status["stale"]}
    L = ctx.live() if (ctx.design() or {}).get("has_design") else None
    L = L if isinstance(L, dict) and not L.get("error") else None
    fs = ctx.flight() or {}
    r = fs.get("result") or {}
    sm = r.get("summary") or {}
    rec = (ctx.recovery() or {}).get("result") or {}
    env = fs.get("environment") or {}
    over = card.get("overrides") or {}
    out: list[dict] = []

    def add(fid, label, module, runs):
        f = {"id": fid, "label": label, "module": module}
        if fid in over and str(over[fid]).strip():
            f.update(status="ok", runs=[T(fmt, over[fid], f"card.{fid}.entered"), " (entered by hand)"], entered=True)
        elif fid.startswith("signoff"):
            f.update(status="signoff", runs=[])
        elif runs is None or runs == [] or all(x == "—" for x in runs):
            f.update(status="missing", runs=[T(fmt, _missing(label, fid), f"card.{fid}.flag")], flag=_missing(label, fid))
        else:
            f.update(status="ok", runs=list(runs))
        f["stale"] = bool(module and module in stale_mods and f["status"] == "ok" and not f.get("entered"))
        if f["stale"]:
            f["runs"] = f["runs"] + [" (stale)"]
        out.append(f)

    lab = dict((i, l) for i, l, _ in FIELDS)
    mods = dict((i, m) for i, _, m in FIELDS)
    add("flyer", lab["flyer"], None, [T(fmt, card["flyer"], "card.flyer")] if str(card.get("flyer") or "").strip() else None)
    lvl = cert.get("level")
    num = str(card.get("member_number") or "").strip()
    add("certification", lab["certification"], None,
        [T(fmt, f"{lvl} ({cert.get('org')})" + (f", member {num}" if num else ""), "card.cert")] if lvl else None)
    date = str(card.get("date") or "").strip() or _dt.date.today().isoformat()
    add("date", lab["date"], None, [fmt.label(date, "card.date")])
    dname = (((ctx.design() or {}).get("design") or {}).get("rocket") or {}).get("name")
    add("rocket", lab["rocket"], "design", [T(fmt, dname, "card.rocket")] if dname else None)
    mot = (L or {}).get("motor") or {}
    cfg = mot.get("configuration") or {}
    des = mot.get("designations") or []
    add("motor", lab["motor"], "design", [T(fmt, " + ".join(des), "card.motor")] if des else None)
    add("motor_class", lab["motor_class"], "design", [T(fmt, cfg.get("class"), "card.class")] if cfg.get("class") and des else None)
    add("total_impulse", lab["total_impulse"], "design", [fmt.q(cfg.get("total_impulse_Ns"), "impulse", "card.it")] if des else None)
    m = (L or {}).get("mass") or {}
    add("liftoff_mass", lab["liftoff_mass"], "design", [fmt.q(m.get("launch_kg"), "mass", "card.mass", screen="designer#rd-strip-mass")] if des else None)
    add("cg", lab["cg"], "design", [fmt.q((L or {}).get("cg_x_m"), "length", "card.cg", screen="designer#rd-strip-cg"), " from the nose tip"] if L else None)
    add("cp", lab["cp"], "design", [fmt.q((L or {}).get("cp_x_m"), "length", "card.cp", screen="designer#rd-strip-cp"), " from the nose tip"]
        if L and (L or {}).get("cp_x_m") is not None else None)
    add("stability", lab["stability"], "design", [fmt.q((L or {}).get("margin_cal"), "stability", "card.margin", screen="designer#rd-strip-margin")]
        if L and (L or {}).get("margin_cal") is not None else None)
    if r:
        add("apogee", lab["apogee"], "flight", [fmt.q(sm.get("apogee_agl_m"), "apogee", "card.apogee", screen="flight#fl-kpi-apogee"), " above ground"])
        add("max_speed", lab["max_speed"], "flight", [fmt.q(sm.get("max_speed_m_s"), "speed", "card.vmax", screen="flight#fl-kpi-vmax"),
                                                      ", Mach ", fmt.q(sm.get("max_mach"), "mach", "card.mach")])
        add("rail_exit", lab["rail_exit"], "flight", [fmt.q(sm.get("rail_exit_speed_m_s"), "speed", "card.rail_exit", screen="flight#fl-kpi-rail")])
    else:
        for fid in ("apogee", "max_speed", "rail_exit"):
            add(fid, lab[fid], "flight", None)
    add("ejection_delay", lab["ejection_delay"], "flight", _delay(ctx) if r else None)
    devs = rec.get("devices") or []
    if devs:
        runs: list[Any] = []
        for i, d in enumerate(devs):
            if i:
                runs.append("; ")
            runs += [T(fmt, d.get("name") or d.get("kind"), f"card.dev{i}.n"), " ", fmt.q(d.get("diameter_m"), "length", f"card.dev{i}.d"),
                     ", drag coefficient ", fmt.n(d.get("cd"), f"card.dev{i}.cd", 3)]
        add("recovery", lab["recovery"], "recovery", runs)
        dr: list[Any] = []
        for i, d in enumerate(devs):
            if i:
                dr.append("; ")
            ev = d.get("event") or "never"
            dr += [T(fmt, d.get("name") or d.get("kind"), f"card.dep{i}.n"), " ", EVENT_WORDS.get(ev, ev.replace("_", " "))]
            if ev == "altitude":
                dr += [" ", fmt.q(d.get("altitude_m"), "apogee", f"card.dep{i}.alt"), " above ground"]
            if d.get("delay_s"):
                dr += [" plus ", fmt.q(d.get("delay_s"), "time", f"card.dep{i}.delay")]
        add("deployment", lab["deployment"], "recovery", dr)
    else:
        add("recovery", lab["recovery"], "recovery", None)
        add("deployment", lab["deployment"], "recovery", None)
    site = env.get("site") or {}
    sname = str(card.get("site_name") or "").strip()
    srun: list[Any] = []
    if sname:
        srun.append(T(fmt, sname, "card.site"))
    if site.get("latitude_deg") is not None and site.get("longitude_deg") is not None:
        srun += [" (" if srun else "", fmt.q(deg(site.get("latitude_deg")), "angle", "card.lat", DEG), ", ",
                 fmt.q(deg(site.get("longitude_deg")), "angle", "card.lon", DEG), ", elevation ",
                 fmt.q(site.get("elevation_m"), "altitude", "card.elev"), ")" if sname else ""]
    add("launch_site", lab["launch_site"], "environment", srun or None)
    rail = env.get("rail") or {}
    add("rail", lab["rail"], "environment", [fmt.q(rail.get("length_m"), "length", "card.rail.len"), " long, ",
                                             fmt.q(deg(rail.get("inclination_deg")), "angle", "card.rail.incl", DEG), " from horizontal, heading ",
                                             fmt.q(deg(rail.get("heading_deg")), "angle", "card.rail.head", DEG)] if rail else None)
    lv = (env.get("wind") or {}).get("levels") or []
    if env:
        if lv:
            w = lv[0]
            add("wind", lab["wind"], "environment", [fmt.q(w.get("speed_m_s"), "speed", "card.wind.v"), " from ",
                                                     fmt.q(deg(w.get("from_deg")), "angle", "card.wind.d", DEG), " at ground"]
                + ([", ", count(fmt, len(lv), "card.wind.n"), " levels"] if len(lv) > 1 else []))
        else:
            add("wind", lab["wind"], "environment", ["calm (no wind levels)"])
    else:
        add("wind", lab["wind"], "environment", None)
    cards = [c for c in fs.get("cards") or [] if c.get("enabled", True)] if r else []
    if cards:
        cnt = {}
        for c in cards:
            cnt[c.get("verdict")] = cnt.get(c.get("verdict"), 0) + 1
        runs = []
        for v, one, many in (("pass", "passed", "passed"), ("warn", "warning", "warnings"), ("fail", "failed", "failed"), ("na", "not checked", "not checked")):
            if cnt.get(v):
                if runs:
                    runs.append(", ")
                runs += [count(fmt, cnt[v], f"card.checks.{v}"), f" {one if cnt[v] == 1 else many}"]
        bad = [c.get("title") for c in cards if c.get("verdict") in ("warn", "fail")]
        if bad:
            runs += [" (", T(fmt, "; ".join(bad), "card.checks.bad"), ")"]
        add("safety_checks", lab["safety_checks"], "flight", runs)
    else:
        add("safety_checks", lab["safety_checks"], "flight", None)
    add("signoff_flyer", lab["signoff_flyer"], None, None)
    add("signoff_rso", lab["signoff_rso"], None, None)
    for f in out:
        f.setdefault("module", mods.get(f["id"]))
    return out, status


def _delay(ctx: Ctx) -> list[Any] | None:
    """T23a (MOT-06): the delay to fly with, how far the ideal one is off, and what the motor configuration is set to."""
    from ..api import t23a
    fmt = ctx.fmt
    d = t23a.recommended_delay(ctx.sc)
    if not d.get("available"):
        return None
    ideal = ["ideal ", fmt.q(d["ideal_s"], "time", "card.delay.ideal", screen="flight#fl-delay-ideal")]
    if d.get("plus_minus_s") is not None:
        ideal += [" ± ", fmt.q(d["plus_minus_s"], "time", "card.delay.sd")]
    if d.get("delay_s") is None:
        return [T(fmt, f"{d['warning'][:1].upper()}{d['warning'][1:]}", "card.delay.why"), " (", *ideal, ")"]
    out = [fmt.q(d["delay_s"], "time", "card.delay", screen="flight#fl-delay-value"), " (", *ideal, ")"]
    if d.get("warning"):
        out += [T(fmt, f": {d['warning']}", "card.delay.warning")]
    now = d.get("current")
    if isinstance(now, (int, float)) and not d["in_use"]:
        out += ["; the motor is set to ", fmt.q(now, "time", "card.delay.set")]
    return out


def field_text(f: dict) -> str:
    return "".join(x.text if isinstance(x, Num) else str(x) for x in f.get("runs") or [])


def build_card(ctx: Ctx, doc: Document, card: dict, cert: dict) -> list[dict]:
    fields, status = card_fields(ctx, card, cert)
    doc.status = status
    sec = doc.section("card", "Flight card")
    _stale_section(doc, sec)
    by = {f["id"]: f for f in fields}
    groups = [("Flyer", ["flyer", "certification", "date"]),
              ("Rocket and motor", ["rocket", "motor", "motor_class", "total_impulse", "liftoff_mass", "cg", "cp", "stability"]),
              ("Predicted flight", ["apogee", "max_speed", "rail_exit"]), ("Recovery", ["ejection_delay", "recovery", "deployment"]),
              ("Launch", ["launch_site", "rail", "wind"]), ("Checks", ["safety_checks"])]
    for title, ids in groups:
        sec.para(title, style="group")
        sec.kv([(by[i]["label"], by[i]["runs"]) for i in ids if by[i]["status"] != "signoff"])
    sec.para("Guidance: the safety checks use the limits in Settings > Safety checks; follow your club's safety code and the range "
             "safety officer's instructions.", style="small")
    sec.signoff([by["signoff_flyer"]["label"], by["signoff_rso"]["label"]])
    return fields
