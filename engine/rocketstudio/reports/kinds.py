"""The report kinds (RPT-01 solid motor, flight and design review; RPT-06 flight card; EXP-04 design diff; T17).

Every builder reads the solved results through the same sidecar functions the pages draw from (t9 solid review, t12 aero
analysis, t13 live numbers, t14 recovery state, t15 flight state and series, t16 Monte Carlo state), so a number in a report is
the number on the page that shows it; numbers are formatted by the report's Formatter (the UI's formatter, reports.doc). A
report quotes a list of modules; when any of them is stale or unsolved the report says so on its first page and names them
(UX-X1; stale propagation), and its status carries the list (the Reports and Flight Card pages show it).

No builder computes physics: the only arithmetic here is the design diff's new - old (EXP-04) and unit-free counting.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Callable

from ..help.words import plain, plain_values
from .doc import Document, Formatter, Num, Section

KINDS = {
    "solid_motor": {"title": "Solid motor report", "quotes": ("solid",), "page": "solid"},
    "flight": {"title": "Flight report", "quotes": ("design", "aero", "environment", "recovery", "flight"), "page": "flight"},
    "design_review": {"title": "Design review", "quotes": ("design", "aero", "environment", "recovery", "flight"), "page": "designer"},
    "flight_card": {"title": "Flight card", "quotes": ("design", "aero", "environment", "recovery", "flight"), "page": "flight-card"},
    "design_diff": {"title": "Design diff", "quotes": (), "page": "explorer"},
    # T25: the combined review, the failure table and the document packs (rocketstudio.reports.full, cert.fmea, cert.packs)
    "full_review": {"title": "Combined design review", "quotes": (), "page": "home"},
    "fmea": {"title": "Failure modes and effects", "quotes": ("design", "aero", "environment", "recovery", "flight"), "page": "certification"},
    "l1_package": {"title": "Level 1 pack", "quotes": (), "page": "certification"},
    "l2_package": {"title": "Level 2 pack", "quotes": (), "page": "certification"},
    "l3_package": {"title": "Level 3 documentation package", "quotes": (), "page": "certification"},
    "competition_pack": {"title": "Competition report pack", "quotes": (), "page": "certification"},
}
SECTIONS = {   # UX-RP1: the checklist of sections per kind (id, title); all on by default
    "solid_motor": [("summary", "Summary"), ("inputs", "Inputs and sources"), ("performance", "Solved values and targets"),
                    ("curves", "Curves"), ("events", "Events"), ("warnings", "Warnings and assumptions"), ("provenance", "Provenance")],
    "flight": [("summary", "Summary"), ("checks", "Safety checks"), ("events", "Events"), ("curves", "Curves"),
               ("environment", "Launch site and environment"), ("warnings", "Warnings and basis"), ("provenance", "Provenance")],
    "design_review": [("vehicle", "Vehicle"), ("stability", "Stability and aerodynamics"), ("motor", "Motor"), ("recovery", "Recovery"),
                      ("flight", "Flight"), ("checks", "Safety checks"), ("curves", "Curves"), ("warnings", "Warnings and assumptions"),
                      ("provenance", "Provenance")],
    "flight_card": [("card", "Flight card")],
    "design_diff": [("inputs", "Changed inputs"), ("kpis", "Key results"), ("curves", "Overlay plots")],
}
CHECK_KIND = {"stability": ("stability", None), "rail_exit": ("speed", None), "thrust_weight": (None, None), "max_mach": ("mach", None),
              "max_q": ("pressure", "kpa"), "main_descent": ("speed", None), "drogue_descent": ("speed", None),
              "landing_ke": ("energy", None), "main_deploy_speed": ("speed", None), "altitude_ceiling": ("apogee", None),
              "motor_class": (None, None)}
LIMIT_FIELDS = {"min_cal": "min", "max_cal": "max", "min_m_s": "min", "max_m_s": "max", "min": "min", "warn_above": "warn above",
                "ceiling": "ceiling", "max_Pa": "max", "max_J": "max", "max_m": "max"}
VERDICT = {"pass": "Pass", "warn": "Warning", "fail": "Fail", "na": "Not checked"}


class Ctx:
    """What a builder reads: the sidecar's session, the user's preferences and the page functions."""

    def __init__(self, sc: Any, fmt: Formatter):
        self.sc, self.fmt = sc, fmt
        self.errors: dict[str, str] = {}
        self._cache: dict[str, Any] = {}

    def get(self, name: str, fn: Callable[[], Any]) -> Any:
        if name not in self._cache:
            try:
                self._cache[name] = fn()
            except Exception as exc:  # noqa: BLE001 - a missing module makes a section say so, never breaks the report
                self.errors[name] = getattr(exc, "message", None) or str(exc)
                self._cache[name] = None
        return self._cache[name]

    def kpa(self) -> dict | None:
        """Max-Q reads in kPa in SI, as on the Flight page (ADR-015, flight.js qUnit)."""
        p = self.sc.prefs.get() if hasattr(self.sc, "prefs") else {}
        return {"overrides": {"pressure": "kPa"}} if (p.get("unit_system") or "SI") == "SI" else None

    def status(self) -> dict:
        return self.get("status", lambda: self.sc.session.status())

    def flight(self):
        from ..api import t15
        return self.get("flight", lambda: t15.state(self.sc))

    def series(self, vars_: list[str]):
        from ..api import t15
        return self.get("series:" + ",".join(vars_), lambda: t15.series(self.sc, {"vars": vars_}))

    def recovery(self):
        from ..api import t14
        return self.get("recovery", lambda: t14.state(self.sc))

    def live(self):
        from ..api import t13
        return self.get("live", lambda: t13.live_route(self.sc, {"fmt": {"system": "SI"}}))

    def design(self):
        from ..api import t13
        return self.get("design", lambda: t13.state(self.sc))

    def aero(self):
        from ..api import t12
        return self.get("aero", lambda: t12.analyze(self.sc, {}) if (t12.state(self.sc) or {}).get("has_design") else None)

    def solid(self):
        from ..api import t9
        return self.get("solid", lambda: t9.solid_review(self.sc))

    def mc(self):
        from ..api import t16
        return self.get("mc", lambda: t16.state(self.sc))

    def inputs(self, mid: str):
        return self.get("inputs:" + mid, lambda: self.sc.session.inputs_of(mid))


def deg(v: Any) -> Any:
    """An angle the project stores in degrees, as SI radians for the formatter (the unit table's own conversion)."""
    from ..units.parse import to_si
    try:
        return to_si(float(v), "deg", "angle")
    except (TypeError, ValueError):
        return None


DEG = {"unit": "deg"}


def count(fmt: Formatter, n: Any, key: str) -> Any:
    """A whole count, printed whole (the formatter's number format with as many figures as it has)."""
    if n is None:
        return "—"
    return fmt.n(n, key, max(1, len(str(abs(int(n))))))


def utc_text(iso: Any) -> str:
    """An ISO time as the reports print it: 2026-11-19 14:03 UTC."""
    s = str(iso or "")
    return (s[:10] + " " + s[11:16] + " UTC") if len(s) >= 16 and s[10] in "T " else (s or "—")


def T(fmt: Formatter, text: Any, key: str) -> Any:
    """External text (names, labels, warnings): a label Num when it holds a digit, so every printed number is in the manifest."""
    s = "" if text is None else str(text)
    return fmt.label(s, key) if any(ch.isdigit() for ch in s) else s


def quoted_status(ctx: Ctx, kind: str, extra: tuple[str, ...] = ()) -> dict:
    """Stale propagation (UX-X1): the state of every module the report quotes, and the ones that make it stale."""
    st = ctx.status() or {}
    mods = st.get("modules") or {}
    out = {"quoted": [], "stale": [], "unsolved": [], "fresh": True}
    for m in tuple(KINDS[kind]["quotes"]) + tuple(extra):
        if m not in mods:
            continue
        info = mods[m]
        row = {"id": m, "title": info.get("title") or m, "status": info.get("status"), "why": info.get("why") or []}
        out["quoted"].append(row)
        if info.get("status") == "stale":
            out["stale"].append(row)
        elif info.get("status") in ("unsolved", "failed") and info.get("has_solver"):
            out["unsolved"].append(row)
    out["fresh"] = not out["stale"] and not out["unsolved"]
    return out


def _stale_section(doc: Document, sec: Section) -> None:
    s = doc.status
    if s.get("stale"):
        names = ", ".join(r["title"] for r in s["stale"])
        why = "; ".join(w for r in s["stale"] for w in (r.get("why") or [])[:2])
        sec.callout("stale", "Stale: ", T(doc.fmt, names, "status.stale"), " changed since these results were solved. ",
                    T(doc.fmt, why, "status.why") if why else "", " Solve again before you rely on this report.")
    if s.get("unsolved"):
        sec.callout("warning", "Not solved: ", T(doc.fmt, ", ".join(r["title"] for r in s["unsolved"]), "status.unsolved"),
                    ". The numbers that depend on it are shown as —.")


def _details(ctx: Ctx, doc: Document, opts: dict) -> Section:
    fmt = doc.fmt
    st = ctx.status() or {}
    from ..core.appinfo import app_ref
    now = opts.get("now") or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    sec = doc.section("details", "Report details")
    cover = opts.get("cover") or {}
    rows = []
    for k, lab in (("author", "Author"), ("organisation", "Organisation")):
        if str(cover.get(k) or "").strip():
            rows.append((lab, T(fmt, cover[k], f"cover.{k}")))
    rows += [("Project", T(fmt, st.get("name") or "Untitled", "meta.project")),
             ("Revision", fmt.label(f"r{st.get('revision', 0)}{', unsaved' if st.get('dirty') else ''}", "meta.revision")),
             ("Units", T(fmt, (ctx.sc.prefs.get().get("unit_system") if hasattr(ctx.sc, "prefs") else "SI") or "SI", "meta.units")),
             ("Date", fmt.label(str(cover.get("date") or now), "meta.date")),
             ("App", [f"{app_ref().get('name', '')} ", fmt.label(str(app_ref().get('version', '')), "meta.app")])]
    sec.kv(rows, cols=2)
    _stale_section(doc, sec)
    return sec


def _limit_runs(fmt: Formatter, cid: str, limit: dict, key: str) -> list:
    kind, ov = CHECK_KIND.get(cid, (None, None))
    runs: list = []
    for f, v in (limit or {}).items():
        if f in ("enabled", "level", "max_class", "by_level") or v is None:
            continue
        lab = LIMIT_FIELDS.get(f, f.replace("_", " "))
        if runs:
            runs.append(", ")
        runs.append(f"{lab} ")
        if kind:
            runs.append(fmt.q(v, kind, f"{key}.{f}", {"overrides": {"pressure": "kPa"}} if ov == "kpa" and fmt.system == "SI" else None))
        else:
            runs.append(fmt.n(v, f"{key}.{f}", 3))
    if cid == "motor_class":
        mc = (limit or {}).get("max_class")
        if mc:
            runs += ["up to class ", mc]
    return runs or ["not set"]


def _check_rows(ctx: Ctx, cards: list[dict], key: str) -> list[list]:
    fmt = ctx.fmt
    rows = []
    for c in cards or []:
        if not c.get("enabled", True):
            continue
        kind, ov = CHECK_KIND.get(c["id"], (None, None))
        k = f"{key}.{c['id']}"
        v = c.get("value")
        if isinstance(v, list):
            val = [fmt.q(x, kind, f"{k}.v{i}") if kind else fmt.n(x, f"{k}.v{i}", 3) for i, x in enumerate(v)]
            val = [x for i, x in enumerate(val) for x in ([", "] if i else []) + [x]] or ["—"]
        elif isinstance(v, str):
            val = [T(fmt, v, f"{k}.v")]
        elif kind:
            val = [fmt.q(v, kind, f"{k}.v", {"overrides": {"pressure": "kPa"}} if ov == "kpa" and fmt.system == "SI" else None)]
        else:
            val = [fmt.n(v, f"{k}.v", 3)]
        rows.append([c.get("title") or c["id"], val, _limit_runs(fmt, c["id"], c.get("limit") or {}, k), VERDICT.get(c.get("verdict"), str(c.get("verdict")))])
    return rows


# ----------------------------------------------------------------------------- flight

FLIGHT_KPIS = [  # (label, summary key, kind, page element id, options); the Flight page's cards (flight.js renderSummary)
    ("Apogee (AGL)", "apogee_agl_m", "apogee", "fl-kpi-apogee", None), ("Max speed", "max_speed_m_s", "speed", "fl-kpi-vmax", None),
    ("Max acceleration", "max_acceleration_m_s2", "acceleration", "fl-kpi-accel", None),
    ("Rail-exit speed", "rail_exit_speed_m_s", "speed", "fl-kpi-rail", None),
    ("Min stability margin", "min_stability_margin_cal", "stability", "fl-kpi-margin", None),
    ("Max-Q", "max_q_Pa", "pressure", "fl-kpi-maxq", "kpa"), ("Landing distance", "landing_distance_m", "altitude", "fl-kpi-landing", None),
    ("Descent rate (main)", "main_descent_m_s", "speed", "fl-kpi-descent", None), ("Flight time", "flight_time_s", "time", "fl-kpi-time", None),
]


def _flight_kpis(ctx: Ctx, sec: Section, sm: dict, key: str, screen: bool = True) -> None:
    fmt = ctx.fmt
    items = []
    for lab, f, kind, el, ov in FLIGHT_KPIS:
        o = ctx.kpa() if ov == "kpa" else None
        items.append((lab, fmt.q(sm.get(f), kind, f"{key}.{f}", o, screen=f"flight#{el}" if screen else None)))
    sec.kpis(items[:5])
    sec.kpis(items[5:])


def _flight_curves(ctx: Ctx, sec: Section, key: str) -> list[dict]:
    from . import plots
    ser = ctx.series(["altitude", "speed"])
    if not ser:
        sec.para("Curves appear once the flight is solved.")
        return []
    t = ser.get("t") or []
    V = ser.get("vars") or {}
    out = []
    p1 = plots.build(ctx.fmt, f"{key}.alt", "Altitude above ground against time", {"kind": "time", "label": "Time"},
                     {"kind": "apogee", "label": "Altitude AGL"}, [{"name": "Altitude", "x": t, "y": V.get("altitude") or []}])
    p2 = plots.build(ctx.fmt, f"{key}.speed", "Speed against time", {"kind": "time", "label": "Time"},
                     {"kind": "speed", "label": "Speed"}, [{"name": "Speed", "x": t, "y": V.get("speed") or []}])
    for p in (p1, p2):
        sec.plot(p)
        out.append(p)
    return out


def build_flight(ctx: Ctx, doc: Document, sel: set[str], opts: dict) -> None:
    fmt = doc.fmt
    fs = ctx.flight() or {}
    r = fs.get("result") or {}
    sm = r.get("summary") or {}
    _details(ctx, doc, opts)
    if "summary" in sel:
        sec = doc.section("summary", "Summary")
        if not r:
            sec.para(T(fmt, fs.get("fix") or "Run the flight on the Flight page; this report then fills in.", "flight.fix"))
        else:
            cfg = r.get("configuration") or {}
            sec.para("Engine ", T(fmt, "6-DOF" if r.get("engine") == "6dof" else "3-DOF (estimate)", "flight.engine"), "; motor configuration ",
                     T(fmt, cfg.get("name") or "—", "flight.cfg"), " (", T(fmt, ", ".join(cfg.get("designations") or []) or "—", "flight.desig"),
                     "); credibility ", r.get("badge") or "—", ".")
            _flight_kpis(ctx, sec, sm, "flight.kpi")
    if "checks" in sel and r:
        sec = doc.section("checks", "Safety checks")
        g = str(fs.get("guidance") or "")
        sec.para("Each check uses the limits in Settings > Safety checks. ", T(fmt, g[:1].upper() + g[1:], "flight.guidance"), ".")
        sec.table(["Check", "Value", "Limit", "Verdict"], _check_rows(ctx, fs.get("cards"), "flight.check"), [0.34, 0.2, 0.3, 0.16])
    if "events" in sel and r:
        sec = doc.section("events", "Events")
        sec.table(["Event", "Time", "Altitude AGL"],
                  [[T(fmt, e.get("label"), f"flight.ev{i}.label"), fmt.q(e.get("t_s"), "time", f"flight.ev{i}.t"),
                    fmt.q(e.get("altitude_agl_m"), "apogee", f"flight.ev{i}.alt")] for i, e in enumerate(r.get("events") or [])],
                  [0.5, 0.25, 0.25], ["left", "right", "right"])
    if "curves" in sel and r:
        _flight_curves(ctx, doc.section("curves", "Curves"), "flight.plot")
    if "environment" in sel and r:
        sec = doc.section("environment", "Launch site and environment")
        env = fs.get("environment") or {}
        site, rail = env.get("site") or {}, env.get("rail") or {}
        sec.kv([("Elevation", fmt.q(site.get("elevation_m"), "altitude", "flight.env.elev")),
                ("Latitude", fmt.q(deg(site.get("latitude_deg")), "angle", "flight.env.lat", DEG)),
                ("Longitude", fmt.q(deg(site.get("longitude_deg")), "angle", "flight.env.lon", DEG)),
                ("Rail length", fmt.q(rail.get("length_m"), "length", "flight.env.rail")),
                ("Rail inclination", fmt.q(deg(rail.get("inclination_deg")), "angle", "flight.env.incl", DEG)),
                ("Rail heading", fmt.q(deg(rail.get("heading_deg")), "angle", "flight.env.head", DEG)),
                ("Atmosphere", T(fmt, (env.get("atmosphere") or {}).get("model") or "—", "flight.env.atm"))], cols=2)
        lv = (env.get("wind") or {}).get("levels") or []
        if lv:
            sec.table(["Height above ground", "Wind speed", "From"],
                      [[fmt.q(w.get("height_agl_m"), "altitude", f"flight.wind{i}.h"), fmt.q(w.get("speed_m_s"), "speed", f"flight.wind{i}.v"),
                        fmt.q(deg(w.get("from_deg")), "angle", f"flight.wind{i}.d", DEG)] for i, w in enumerate(lv)], [0.4, 0.3, 0.3])
        else:
            sec.para("Calm: no wind levels in the project.")
    if "warnings" in sel and r:
        _warnings(fmt, doc.section("warnings", "Warnings and basis"), [w.get("message") for w in fs.get("warnings") or []] + list(r.get("warnings") or []),
                  r.get("method") or {}, "flight")
    if "provenance" in sel:
        _provenance(ctx, doc.section("provenance", "Provenance"), ["flight", "recovery", "aero", "design"],
                    {"RocketPy": r.get("rocketpy_version")} if r else {})


def _warnings(fmt: Formatter, sec: Section, warnings: list, method: dict, key: str) -> None:
    ws, method = [plain(w) for w in warnings if w], plain_values(method)
    if ws:
        sec.table(["Warning"], [[T(fmt, w, f"{key}.warn{i}")] for i, w in enumerate(ws)], [1.0])
    else:
        sec.para("No warnings.")
    rows = []
    for k, lab in (("name", "Method"), ("integrator", "Integrator"), ("ascent", "Ascent"), ("descent", "Descent"), ("drift", "Drift")):
        if method.get(k):
            rows.append((lab, T(fmt, method[k], f"{key}.method.{k}")))
    if rows:
        sec.kv(rows)
    left = method.get("effects_left_out") or []
    if left:
        sec.table(["Effects left out"], [[T(fmt, x, f"{key}.left{i}")] for i, x in enumerate(left)], [1.0])
    refs = method.get("references") or []
    if refs:
        sec.table(["References"], [[T(fmt, x, f"{key}.ref{i}")] for i, x in enumerate(refs)], [1.0])


def _provenance(ctx: Ctx, sec: Section, modules: list[str], extra: dict) -> None:
    fmt = ctx.fmt
    rows = []
    for m in modules:
        pv = ctx.get("prov:" + m, lambda m=m: ctx.sc.session.provenance(m))
        if not pv:
            continue
        eng = ", ".join(f"{k} {v}" for k, v in (pv.get("engines") or {}).items()) or "—"
        app = pv.get("app") or {}
        rows.append([m, fmt.label(utc_text(pv.get("finished_utc")), f"prov.{m}.t"), [f"{app.get('name', '')} ", T(fmt, str(app.get('version', '')), f"prov.{m}.app")],
                     T(fmt, eng, f"prov.{m}.eng")])
    if rows:
        sec.table(["Module", "Solved (UTC)", "App", "Engines"], rows, [0.16, 0.26, 0.22, 0.36])
    for k, v in extra.items():
        if v:
            sec.para(f"{k}: ", T(fmt, v, f"prov.{k}"))


# ----------------------------------------------------------------------------- solid motor

def _segments(sec: Section, fmt: Formatter, v: dict) -> None:
    """SOL-14, SOL-15 (T21a): what each segment gives, and the core Mach number against the project's limits."""
    by, core = v.get("by_segment") or {}, v.get("core_mach") or {}
    segs = by.get("segments") or []
    if len(segs) > 1:
        sec.table(["Segment", "Propellant mass", "Share of impulse", "Burnout", "Highest core Mach"],
                  [[fmt.label(f"{r['segment']}" + (f" ({r['propellant']})" if by.get("mixed") else ""), f"solid.by{i}.seg"), fmt.q(r["propellant_mass_kg"], "mass", f"solid.by{i}.m"),
                    fmt.n(r["impulse_fraction"], f"solid.by{i}.it", 3), fmt.q(r["t_burnout_s"], "time", f"solid.by{i}.tb"), fmt.n(r["core_mach_max"], f"solid.by{i}.mach", 2)]
                   for i, r in enumerate(segs)], [0.28, 0.18, 0.18, 0.18, 0.18])
    if core.get("text"):
        sec.para(T(fmt, core["text"], "solid.core.text"), *([" ", T(fmt, f"Limits: {core['source']}; {core['guidance']}.", "solid.core.source")] if core.get("mach") is not None else []))


def build_solid(ctx: Ctx, doc: Document, sel: set[str], opts: dict) -> None:
    from . import plots
    fmt = doc.fmt
    v = ctx.solid() or {}
    _details(ctx, doc, opts)
    if not v.get("kpis"):
        doc.section("summary", "Summary").para(T(fmt, v.get("message") or "Solve the motor on the Solid Motor page; this report then fills in.", "solid.empty"))
        return
    if "summary" in sel:
        sec = doc.section("summary", "Summary")
        cl = v.get("class") or {}
        sec.para("Motor ", fmt.label(cl.get("designation") or "—", "solid.designation"), "; credibility ", v.get("badge") or "—",
                 "; combustion properties from ", T(fmt, v.get("thermo_source") or "—", "solid.thermo"), ".")
        items = [(k["label"], fmt.q(k["value"], k["kind"], f"solid.kpi.{k['id']}", screen=f"solid#solid-kpi-{k['id']}")) for k in v["kpis"]]
        sec.kpis(items[:3])
        if items[3:]:
            sec.kpis(items[3:6])
    if "inputs" in sel:
        sec = doc.section("inputs", "Inputs and sources")
        inp = ctx.inputs("solid") or {}
        prop = inp.get("propellant") or {}
        noz = inp.get("nozzle") or {}
        by = v.get("by_segment") or {}
        mixed = bool(by.get("mixed"))                                  # SOL-14 (T21a)
        what = " + ".join(p["name"] for p in by["propellants"]) if mixed else prop.get("library_id") or prop.get("name") or "reference values"
        sec.kv([("Propellants" if mixed else "Propellant", T(fmt, what, "solid.in.prop")),
                ("Throat diameter", fmt.q(noz.get("throat_diameter_m"), "length", "solid.in.dt")),
                ("Exit diameter", fmt.q(noz.get("exit_diameter_m"), "length", "solid.in.de")),
                ("Combustion source", T(fmt, v.get("thermo_source") or "—", "solid.in.src")),
                ("Thermochemistry note", T(fmt, v.get("thermo_note") or "—", "solid.in.note"))])
        segs = inp.get("segments") or (inp.get("grain") or {}).get("segments") or []
        if segs:
            rows = []
            for i, sgm in enumerate(segs):
                rows.append([T(fmt, sgm.get("shape") or sgm.get("type") or "segment", f"solid.seg{i}.shape"),
                             fmt.q(sgm.get("outer_diameter_m") or sgm.get("diameter_m"), "length", f"solid.seg{i}.od"),
                             fmt.q(sgm.get("core_diameter_m") or sgm.get("core_m"), "length", f"solid.seg{i}.core"),
                             fmt.q(sgm.get("length_m"), "length", f"solid.seg{i}.len")])
            if mixed:
                rows = [[r[0], T(fmt, b["propellant"], f"solid.seg{i}.prop"), *r[1:]] for i, (r, b) in enumerate(zip(rows, by["segments"]))]
                sec.table(["Grain segment", "Propellant", "Outer diameter", "Core", "Length"], rows, [0.2, 0.26, 0.18, 0.18, 0.18])
            else:
                sec.table(["Grain segment", "Outer diameter", "Core", "Length"], rows, [0.34, 0.22, 0.22, 0.22])
    if "performance" in sel:
        sec = doc.section("performance", "Solved values and targets")
        pk, s = v.get("peak") or {}, v.get("summary") or {}
        sec.kv([("Peak chamber pressure", fmt.q(pk.get("pc_Pa"), "pressure", "solid.peak.pc")),
                ("Peak thrust", fmt.q(pk.get("thrust_N"), "thrust", "solid.peak.thrust")),
                ("Peak Kn", fmt.q(pk.get("kn"), "kn", "solid.peak.kn")), ("Initial Kn", fmt.q(pk.get("kn_initial"), "kn", "solid.peak.kn0")),
                ("Vacuum Isp", fmt.q(s.get("isp_vac_s"), "isp", "solid.sum.isp")),
                ("Effective c*", fmt.q(s.get("cstar_effective_m_s"), "cstar", "solid.sum.cstar")),
                ("Delivered Cf (vacuum)", fmt.n(s.get("cf_vac_delivered"), "solid.sum.cf", 4)),
                ("Expansion ratio", fmt.n(s.get("expansion_ratio"), "solid.sum.eps", 4)),
                ("Volumetric loading", fmt.n(s.get("volumetric_loading"), "solid.sum.vl", 3)),
                ("Mean chamber pressure", fmt.q(s.get("pc_average_Pa"), "pressure", "solid.sum.pcavg"))], cols=2)
        _segments(sec, fmt, v)
        tg = v.get("targets")
        if tg:
            rows = []
            for i, t in enumerate(tg if isinstance(tg, list) else tg.get("rows") or []):
                kind = t.get("kind") or "ratio"
                rows.append([T(fmt, t.get("label") or t.get("id"), f"solid.tg{i}.l"), fmt.q(t.get("target"), kind, f"solid.tg{i}.t"),
                             fmt.q(t.get("value"), kind, f"solid.tg{i}.v"), T(fmt, t.get("verdict") or "", f"solid.tg{i}.ok")])
            if rows:
                sec.table(["Target", "Wanted", "Solved", "Verdict"], rows, [0.34, 0.22, 0.22, 0.22])
    if "curves" in sel:
        sec = doc.section("curves", "Curves")
        c = v.get("curves") or {}
        t = c.get("t_s") or []
        sec.plot(plots.build(fmt, "solid.thrust", "Thrust against time", {"kind": "time", "label": "Time"}, {"kind": "thrust", "label": "Thrust"},
                             [{"name": "Sea level", "x": t, "y": c.get("thrust_amb_N") or []}, {"name": "Vacuum", "x": t, "y": c.get("thrust_vac_N") or [], "style": "dashed"}]))
        sec.plot(plots.build(fmt, "solid.pc", "Chamber pressure against time", {"kind": "time", "label": "Time"}, {"kind": "pressure", "label": "Chamber pressure"},
                             [{"name": "Nominal", "x": t, "y": c.get("pc_Pa") or []}]))
    if "events" in sel:
        sec = doc.section("events", "Events")
        ev = v.get("events") or []
        sec.table(["Event", "Time"], [[T(fmt, e.get("label"), f"solid.ev{i}.l"), fmt.q(e.get("t_s"), "time", f"solid.ev{i}.t")] for i, e in enumerate(ev)],
                  [0.7, 0.3], ["left", "right"])
    if "warnings" in sel:
        sec = doc.section("warnings", "Warnings and assumptions")
        _warnings(fmt, sec, list(v.get("warnings") or []) + [u.get("title") for u in v.get("unverified") or []],
                  {"references": [c.get("reference") for c in v.get("credibility") or [] if c.get("reference")]}, "solid")
    if "provenance" in sel:
        _provenance(ctx, doc.section("provenance", "Provenance"), ["solid"], {})


# ----------------------------------------------------------------------------- design review

def build_review(ctx: Ctx, doc: Document, sel: set[str], opts: dict) -> None:
    from . import plots
    fmt = doc.fmt
    L = ctx.live() or {}
    a = ctx.aero() or {}
    fs = ctx.flight() or {}
    r = fs.get("result") or {}
    rec = ctx.recovery() or {}
    _details(ctx, doc, opts)
    if "vehicle" in sel:
        sec = doc.section("vehicle", "Vehicle")
        d = (ctx.design() or {}).get("design") or {}
        sec.para("Rocket ", T(fmt, ((d.get("rocket") or {}).get("name")) or "—", "rev.name"), "; motor ",
                 T(fmt, " + ".join((L.get("motor") or {}).get("designations") or []) or "none", "rev.motor"), ".")
        m = L.get("mass") or {}
        sec.kpis([("Length", fmt.q(L.get("length_m"), "length", "rev.length", screen="designer#rd-strip-length")),
                  ("Diameter", fmt.q(L.get("diameter_m"), "length", "rev.diameter", screen="designer#rd-strip-diameter")),
                  ("Lift-off mass", fmt.q(m.get("launch_kg"), "mass", "rev.mass", screen="designer#rd-strip-mass")),
                  ("CG", fmt.q(L.get("cg_x_m"), "length", "rev.cg", screen="designer#rd-strip-cg")),
                  ("CP", fmt.q(L.get("cp_x_m"), "length", "rev.cp", screen="designer#rd-strip-cp"))])
        rows = (a.get("table") or {}).get("rows") or []
        if rows:
            sec.table(["Component", "Type", "CN alpha (per rad)", "CP from the nose", "Drag coefficient"],
                      [[T(fmt, x.get("name"), f"rev.comp{i}.n"), T(fmt, (x.get("type") or "").replace("_", " "), f"rev.comp{i}.t"),
                        fmt.n(x.get("cna"), f"rev.comp{i}.cna", 4), fmt.q(x.get("cp_x_m"), "length", f"rev.comp{i}.cp"),
                        fmt.n(x.get("cd"), f"rev.comp{i}.cd", 3)] for i, x in enumerate(rows)], [0.28, 0.2, 0.18, 0.18, 0.16],
                      ["left", "left", "right", "right", "right"])
    if "stability" in sel:
        sec = doc.section("stability", "Stability and aerodynamics")
        if a:
            tot = (a.get("table") or {}).get("total") or {}
            cond = (a.get("condition") or {})
            sec.kpis([("CN alpha (per rad)", fmt.n(a.get("cna"), "rev.cna", 4)),
                      ("CP from the nose tip", fmt.q(a.get("cp_x_m"), "length", "rev.aero.cp", screen="aero#aero-kpi-cp")),
                      ("Stability margin at launch", fmt.q((a.get("margin_cal") or {}).get("launch"), "stability", "rev.aero.margin", screen="aero#aero-kpi-margin")),
                      ("Drag coefficient", fmt.n(tot.get("cd"), "rev.aero.cd", 4))])
            sec.para("Condition: Mach ", fmt.n(cond.get("mach"), "rev.cond.mach", 3), ", angle of attack ",
                     fmt.q(deg(cond.get("alpha_deg")), "angle", "rev.cond.alpha", DEG), "; regime ", a.get("regime") or "—",
                     "; credibility ", a.get("badge") or "—", ".")
            if L.get("margin_cal") is not None:
                sec.para("Live margin with the motor (Rocket Designer): ", fmt.q(L.get("margin_cal"), "stability", "rev.live.margin"), ".")
        else:
            sec.para("Add a rocket on the Rocket Designer page.")
    if "motor" in sel:
        sec = doc.section("motor", "Motor")
        mot = L.get("motor") or {}
        cfg = mot.get("configuration") or {}
        sec.kv([("Configuration", T(fmt, cfg.get("name") or "—", "rev.mot.cfg")),
                ("Designation", T(fmt, " + ".join(mot.get("designations") or []) or "none", "rev.mot.desig")),
                ("Class", T(fmt, cfg.get("class") or "—", "rev.mot.class")),
                ("Total impulse", fmt.q(cfg.get("total_impulse_Ns"), "impulse", "rev.mot.it"))])
    if "recovery" in sel:
        sec = doc.section("recovery", "Recovery")
        rr = rec.get("result") or {}
        devs = rr.get("devices") or []
        if devs:
            sec.table(["Device", "Diameter", "Drag coefficient", "Deploys at", "Deploy altitude"],
                      [[T(fmt, x.get("name"), f"rev.dev{i}.n"), fmt.q(x.get("diameter_m"), "length", f"rev.dev{i}.d"),
                        fmt.n(x.get("cd"), f"rev.dev{i}.cd", 3), T(fmt, (x.get("event") or "").replace("_", " "), f"rev.dev{i}.e"),
                        fmt.q(x.get("altitude_m"), "apogee", f"rev.dev{i}.alt") if x.get("event") == "altitude" else "—"] for i, x in enumerate(devs)],
                      [0.26, 0.18, 0.18, 0.2, 0.18])
            ds = rr.get("descent") or {}
            sec.kv([("Main descent rate", fmt.q(ds.get("main_rate_m_s"), "speed", "rev.rec.main", screen="structures#sr-kpi-main")),
                    ("Drogue descent rate", fmt.q(ds.get("drogue_rate_m_s"), "speed", "rev.rec.drogue", screen="structures#sr-kpi-drogue")),
                    ("Descent time", fmt.q(ds.get("descent_time_s"), "time", "rev.rec.time"))], cols=2)
        else:
            sec.para("No recovery device in the rocket.")
    if "flight" in sel:
        sec = doc.section("flight", "Flight")
        if r:
            _flight_kpis(ctx, sec, r.get("summary") or {}, "rev.flight")
            m = ctx.mc() or {}
            mr = m.get("result") if m.get("status") == "solved" else None
            if mr:
                s = (mr.get("stats") or {}).get("apogee_agl_m") or {}
                sec.para("Monte Carlo, ", count(fmt, mr.get("runs_ok"), "rev.mc.runs"), " runs: apogee mean ", fmt.q(s.get("mean"), "apogee", "rev.mc.mean"),
                         ", one sigma ", fmt.q(s.get("sd"), "apogee", "rev.mc.sd"), ".")
        else:
            sec.para("Run the flight on the Flight page.")
    if "checks" in sel and fs.get("cards"):
        sec = doc.section("checks", "Safety checks")
        sec.table(["Check", "Value", "Limit", "Verdict"], _check_rows(ctx, fs.get("cards"), "rev.check"), [0.34, 0.2, 0.3, 0.16])
    if "curves" in sel:
        sec = doc.section("curves", "Curves")
        if r:
            _flight_curves(ctx, sec, "rev.plot")
        dr = ((a.get("drag") or {}).get("power_off") or {}) if a else {}
        if dr.get("mach"):
            sec.plot(plots.build(fmt, "rev.cd", "Drag coefficient against Mach (power off)", {"kind": "mach", "label": "Mach"},
                                 {"kind": "ratio", "label": "Drag coefficient"}, [{"name": "Total", "x": dr["mach"], "y": dr.get("cd") or []}]))
    if "warnings" in sel:
        sec = doc.section("warnings", "Warnings and assumptions")
        ws = list(L.get("warnings") or []) + [w.get("message") for w in (a.get("warnings") or []) if isinstance(w, dict)]
        ws += [w.get("message") for w in fs.get("warnings") or []] + list(r.get("warnings") or [])
        ws += list((rec.get("result") or {}).get("warnings") or [])
        meth = dict(r.get("method") or {})
        meth["references"] = list((a.get("method") or {}).get("references") or []) + list(((rec.get("result") or {}).get("method") or {}).get("references") or [])
        _warnings(fmt, sec, ws, meth, "rev")
    if "provenance" in sel:
        _provenance(ctx, doc.section("provenance", "Provenance"), ["design", "aero", "recovery", "flight", "mc"], {})


# ----------------------------------------------------------------------------- dispatch

BUILDERS = {"solid_motor": build_solid, "flight": build_flight, "design_review": build_review}


SUBTITLES = {"solid_motor": "Grains, ballistics and performance of the solid motor", "flight": "Six-degree-of-freedom flight from rail to landing",
             "design_review": "Vehicle, stability, motor, recovery and flight in one review", "flight_card": "Pre-launch card for the range safety officer",
             "design_diff": "What changed between two versions and how the key results moved", "full_review": "Every solved module in one document, with its inputs, sources and warnings",
             "fmea": "A template, not a safety analysis", "l1_package": "The documents for a first high-power certification flight",
             "l2_package": "The documents for a second-level certification flight", "l3_package": "Design, construction, recovery, electronics, simulations and checklists for the reviewers",
             "competition_pack": "Flight with its spread, stability, recovery, motor data and tests"}


def subtitle(kind: str) -> str:
    return SUBTITLES[kind]


def now_text() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def doc_for(kind: str, fmt: Formatter, page_size: str = "A4") -> Document:
    return Document(kind=kind, title=KINDS[kind]["title"], subtitle=subtitle(kind), fmt=fmt, page_size=page_size)


__all__ = ["deg", "DEG", "count", "utc_text", "KINDS", "SECTIONS", "Ctx", "T", "quoted_status", "BUILDERS", "doc_for", "Num", "now_text", "_check_rows", "_flight_kpis",
           "_details", "_stale_section", "_warnings", "_flight_curves"]
