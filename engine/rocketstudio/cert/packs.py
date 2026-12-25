"""Document packs (CERT-02 level 3 package, CERT-03 competition pack, UX-CE3; T25, ADR-025 decision 13).

A pack names its documents as data (data/rules/packs.json). The user picks from them; the result is one report with a cover, a list of what is
missing and where to make it, the contents with the right pages, and every document that can be made, each on pages of its own. A document that
cannot be made is never left out in silence. The texts a program cannot write (how it was built, the checklists) are templates: the user edits
them, the project keeps what differs from the template (fly-day settings, part "packs": {"pack", "docs": {pack: [ids]}, "texts": {id: text}}).

    state(ctx, fly, pack)      the packs, and every document of one with ready / stale / template / missing / not_needed and the page that makes it
    build(ctx, doc, pack, fly, options)      the report (rocketstudio.reports.build, kinds l1_package .. competition_pack)
    edited(stored, patch)      the stored part after a change, checked
"""

from __future__ import annotations

import copy
import json
from typing import Any

from . import CertError, rules_path

KIND_OF = {"l1_package": "l1", "l2_package": "l2", "l3_package": "l3", "competition_pack": "competition"}
MAX_TEXT = 6000
WORDS = {"ready": "Ready", "stale": "Ready, but a result is stale", "template": "Texts not edited yet", "missing": "Missing", "not_needed": "Not needed"}


def data() -> dict:
    p = rules_path().with_name("packs.json")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CertError("RULES_UNREADABLE", f"the packs file cannot be read: {exc}", fix=str(p)) from None


def _pack(d: dict, pid: str) -> dict:
    p = next((x for x in d["packs"] if x["id"] == pid), None)
    if p is None:
        raise CertError("UNKNOWN_PACK", f"no pack {pid!r}", "pack", "one of: " + ", ".join(x["id"] for x in d["packs"]))
    return p


# ================================================================================ what is there

def _needs(ctx: Any, fly: dict) -> dict[str, tuple[bool, str, str | None, str | None]]:
    """need -> (met, what to do, the page that does it, its tab); a need the project does not have is told apart from one not met yet."""
    from ..reports.full import values
    st = (ctx.status() or {}).get("modules") or {}
    L = ctx.live() or {}
    fs = ctx.flight() or {}
    devs = ((ctx.recovery() or {}).get("result") or {}).get("devices") or []
    motor = bool(((L.get("motor") or {}).get("designations")))
    own = _own_motor(ctx)
    hot = [r for r in (values(ctx, "test_data").get("records") or {}).values() if r.get("kind") != "cold_flow"]
    return {"design": (bool((ctx.design() or {}).get("has_design")), "Build or import the rocket", "designer", None),
            "motor": (motor, "Put a motor in the motor mount", "motor-library", "Configurations"),
            "flight": (bool(fs.get("result")), "Run the flight", "flight", None),
            "recovery": (bool(devs), "Add a recovery device and solve the recovery", "structures", "Recovery"),
            "electronics": (any(d.get("event") in ("apogee", "altitude", "accelerometer", "launch") for d in devs),
                            "No device is fired by an altimeter or a timer: set when each opens", "structures", "Recovery"),
            "mc": (st.get("mc", {}).get("status") in ("solved", "stale") and bool(values(ctx, "mc")), "Run the Monte Carlo", "monte-carlo", None),
            "structures": (bool(values(ctx, "structures")), "Solve the loads", "structures", "Loads"),
            "own_motor": (own is not None and bool(values(ctx, own)), "Solve the motor", own or "solid", None),
            "test_data": (bool(hot), "Import a static fire and reduce it", "test-data", "Import"),
            "level": (bool((fly.get("cert") or {}).get("level")), "Choose your organisation and level", "certification", "Level")}


def _own_motor(ctx: Any) -> str | None:
    """"solid" or "hybrid" when the rocket flies a motor of the project's own (or the project is only such a motor)."""
    from ..reports.full import values
    ml = values(ctx, "motor_library")
    cfg = next((c for c in ml.get("configurations") or [] if c.get("id") == ml.get("active")), {})
    mounts = [str(m.get("motor") or "") for s in cfg.get("stages") or [] for m in s.get("mounts") or []]
    for m in ("solid", "hybrid"):
        if f"project:{m}" in mounts or (not mounts and ctx.inputs(m)):
            return m
    return None


MODULES = {"design": ("design",), "aero": ("aero",), "motor_library": ("motor_library",), "recovery": ("recovery",), "flight": ("flight",), "checks": ("flight",), "mc": ("mc",),
           "structures": ("structures",), "test_data": ("test_data",), "stability": ("flight",), "irec": ("flight",), "flight_card": ("design", "flight", "recovery"), "deployments": ("recovery", "flight"),
           "own_motor": ("solid", "hybrid"), "charges": ("recovery",), "arc": ("design",)}


def documents(ctx: Any, fly: dict, pid: str, d: dict | None = None) -> list[dict]:
    d = d or data()
    p, by = _pack(d, pid), {x["id"]: x for x in d["documents"]}
    chosen = ((fly.get("packs") or {}).get("docs") or {}).get(pid)
    texts = (fly.get("packs") or {}).get("texts") or {}
    needs = _needs(ctx, fly)
    mods = (ctx.status() or {}).get("modules") or {}
    out = []
    for did in p["documents"]:
        x = by[did]
        row = {"id": did, "title": x["title"], "what": x["what"], "chosen": chosen is None or did in chosen, "page": x["page"], "tab": x["tab"], "texts": x["texts"], "why": "", "status": "ready"}
        if "own_motor" in x["needs"] and _own_motor(ctx) is None:
            row.update(status="not_needed", why="The rocket flies a motor that is on sale.")
        elif "arc" in x["needs"] and not fly.get("arc"):                       # T24a: only a project that uses the Rocketry Challenge tab
            row.update(status="not_needed", why="The project is not set up for the American Rocketry Challenge.")
        else:
            gone = [needs[n] for n in x["needs"] if n in needs and not needs[n][0]]
            if gone:
                row.update(status="missing", why="; ".join(g[1] for g in gone) + ".", page=gone[0][2], tab=gone[0][3])
            else:
                old = sorted({mods[m]["title"] for t in x["topics"] for m in MODULES.get(t, ()) if (mods.get(m) or {}).get("status") == "stale"})
                empty = [t for t in x["texts"] if t not in texts]
                if old:
                    row.update(status="stale", why=f"Solve again: {', '.join(old)}.")
                elif empty:
                    row.update(status="template", why="Write the texts of this document on the Document packs page.", page="certification", tab="Document packs")
        out.append(row)
    return out


def state(ctx: Any, fly: dict, pid: str | None = None) -> dict:
    d = data()
    pid = pid or (fly.get("packs") or {}).get("pack") or d["packs"][0]["id"]
    p = _pack(d, pid)
    mine = (fly.get("packs") or {}).get("texts") or {}
    docs = documents(ctx, fly, pid, d)
    used = {t for x in docs for t in x["texts"]}
    return {"packs": [{k: x[k] for k in ("id", "kind", "title", "for")} for x in d["packs"]], "pack": pid, "kind": p["kind"], "title": p["title"], "guidance": d["guidance"], "documents": docs,
            "texts": [{**t, "template": t["text"], "text": mine.get(t["id"], t["text"]), "edited": t["id"] in mine} for t in d["texts"] if t["id"] in used],
            "missing": [x["id"] for x in docs if x["chosen"] and x["status"] == "missing"], "words": WORDS}


def edited(stored: dict | None, patch: dict) -> dict | None:
    """patch: {"pack": id}, {"docs": {pack: [ids] or null for all}}, {"texts": {id: text or null for the template}}."""
    d = data()
    if not isinstance(patch, dict) or not set(patch) & {"pack", "docs", "texts"}:
        raise CertError("BAD_PATCH", "say what to change: pack, docs or texts", "pack")
    new = copy.deepcopy(stored or {})
    if "pack" in patch:
        new["pack"] = _pack(d, patch["pack"])["id"]
    for pid, ids in (patch.get("docs") or {}).items():
        all_ = _pack(d, pid)["documents"]
        docs = new.setdefault("docs", {})
        if ids is None or (isinstance(ids, list) and set(ids) == set(all_)):
            docs.pop(pid, None)
            continue
        if not isinstance(ids, list) or not set(ids) <= set(all_):
            raise CertError("UNKNOWN_DOCUMENT", f"the pack {pid!r} has no such document", "docs")
        docs[pid] = [x for x in all_ if x in ids]
    known = {t["id"]: t["text"] for t in d["texts"]}
    for tid, text in (patch.get("texts") or {}).items():
        if tid not in known:
            raise CertError("UNKNOWN_TEXT", f"no text {tid!r}", "texts")
        texts = new.setdefault("texts", {})
        if text is None or text == known[tid]:
            texts.pop(tid, None)
        elif not isinstance(text, str) or len(text) > MAX_TEXT:
            raise CertError("BAD_TEXT", f"a text has at most {MAX_TEXT} characters", "texts")
        else:
            texts[tid] = text
    return {k: v for k, v in new.items() if v} or None


# ================================================================================ the report

def _text_section(doc: Any, t: dict, mine: dict) -> None:
    from ..reports.kinds import T
    sec = doc.section(f"text-{t['id']}", t["title"])
    text = mine.get(t["id"], t["text"])
    if t["id"] not in mine:
        sec.callout("warning", "Template, not edited yet. ", T(doc.fmt, t["hint"], f"pk.{t['id']}.hint"))
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if t["title"].startswith("Checklist"):
        if lines:
            sec.table(["Step", "Done"], [[T(doc.fmt, x, f"pk.{t['id']}.{i}"), "[  ]"] for i, x in enumerate(lines)], [0.88, 0.12])
        return
    for i, x in enumerate(lines):
        sec.para(T(doc.fmt, x, f"pk.{t['id']}.{i}"))
    if not lines:
        sec.para("Not written yet.", style="muted")


def _topic(ctx: Any, doc: Any, did: str, tid: str, fly: dict, opts: dict) -> None:
    from ..reports import full
    from ..reports.kinds import T, count
    fmt = doc.fmt
    if tid == "flight_card":
        from ..reports.flightcard import build_card
        st = doc.status
        build_card(ctx, doc, fly.get("card") or {}, fly.get("cert") or {})
        doc.status = st                                                    # the pack's own, over all it quotes
    elif tid == "irec":
        from . import irec
        irec.section(ctx, doc, fly.get("irec"))
    elif tid == "arc":
        from . import arc
        arc.section(ctx, doc, fly.get("arc"))
    elif tid == "charges":
        from ..api import t24a
        from ..recovery import ejection
        ejection.section(doc, ctx.get("charges", lambda: t24a.charges(ctx.sc)) or {})
    elif tid == "fmea":
        from . import fmea
        fmea.section(ctx, doc, fly.get("fmea"))
    elif tid == "own_motor":
        full.topic(ctx, doc, _own_motor(ctx) or "solid")
    elif tid == "inputs":
        full.inputs_section(ctx, doc, full.solved(ctx))
    elif tid == "assumptions":
        full.assumptions_section(ctx, doc, full.solved(ctx))
    elif tid == "parts":
        full.parts_table(ctx, doc.section("parts", "Parts"), "pk.parts")
    elif tid == "stability":
        sec = doc.section("stability", "Margin from the rail to the first deployment")
        full.stability_curve(ctx, sec, "pk")
        sm = ((ctx.flight() or {}).get("result") or {}).get("summary") or {}
        sec.kv([("Smallest margin", fmt.q(sm.get("min_stability_margin_cal"), "stability", "pk.margin.min")), ("At", fmt.q(sm.get("min_stability_margin_t_s"), "time", "pk.margin.t"))], cols=2)
    elif tid == "deployments":
        sec = doc.section("deployments", "What fires, and when")
        rows = []
        for i, x in enumerate(((ctx.recovery() or {}).get("result") or {}).get("devices") or []):
            k = f"pk.dep{i}"
            rows.append([T(fmt, x.get("name"), f"{k}.n"), str(x.get("event") or "never").replace("_", " "), fmt.q(x.get("altitude_m"), "apogee", f"{k}.alt") if x.get("event") == "altitude" else "—",
                         fmt.q(x.get("delay_s"), "time", f"{k}.delay"), fmt.q(x.get("speed_m_s"), "speed", f"{k}.v")])
        sec.table(["Device", "Fired at", "Altitude (AGL)", "Delay", "Speed then"], rows, [0.3, 0.2, 0.18, 0.14, 0.18])
    elif tid == "build_steps":
        from ..api import t24
        ck = (ctx.get("build", lambda: t24.build_state(ctx.sc)) or {}).get("checklist") or {}
        sec = doc.section("build", "Steps of the build")
        sec.para(count(fmt, ck.get("done"), "pk.build.done"), " of ", count(fmt, ck.get("total"), "pk.build.total"), " steps are done.")
        sec.table(["Step", "Done"], [[T(fmt, x["text"], f"pk.build.{i}"), "yes" if x["done"] else "[  ]"] for i, x in enumerate(ck.get("rows") or [])], [0.88, 0.12])
    elif tid == "requirements":
        from ..api import t17
        c = ctx.get("cert", lambda: t17.cert_state(ctx.sc)) or {}
        sec = doc.section("requirements", "The level and its list")
        sel = c.get("selection") or {}
        sec.para(T(fmt, f"{sel.get('org')} {sel.get('level')}", "pk.req.level"), ". ", T(fmt, c.get("guidance"), "pk.req.guidance"))
        chk = c.get("check")
        if chk:
            sec.para("Motor: ", T(fmt, chk.get("why"), "pk.req.motor"), ".")
        sec.table(["Point", "State", "Read on", "Source"], [[T(fmt, x["text"], f"pk.req.{i}"), [str(x["status"]).capitalize(), ": ", T(fmt, x["why"], f"pk.req.{i}.why")], fmt.label(str(x.get("date") or "—"), f"pk.req.{i}.d"),
                                                             T(fmt, x.get("source"), f"pk.req.{i}.s")] for i, x in enumerate(c.get("checklist") or [])], [0.38, 0.26, 0.12, 0.24])
    else:
        full.topic(ctx, doc, tid)


def build(ctx: Any, doc: Any, pid: str, fly: dict, opts: dict) -> None:
    from ..reports import full
    from ..reports.kinds import T, _details, _stale_section, quoted_status
    fmt, d = doc.fmt, data()
    want = opts.get("docs")
    if want is not None and not set(want) <= set(_pack(d, pid)["documents"]):
        raise CertError("UNKNOWN_DOCUMENT", f"the pack {pid!r} has no such document", "docs")
    docs = documents(ctx, fly, pid, d)
    chosen = [x for x in docs if (x["chosen"] if want is None else x["id"] in want)]
    put = [x for x in chosen if x["status"] in ("ready", "stale", "template")]
    by, texts = {x["id"]: x for x in d["documents"]}, {t["id"]: t for t in d["texts"]}
    mine = (fly.get("packs") or {}).get("texts") or {}
    mods = tuple(dict.fromkeys(m for x in put for t in by[x["id"]]["topics"] for m in MODULES.get(t, ())))
    doc.status = quoted_status(ctx, doc.kind, mods)
    _details(ctx, doc, opts)
    name = (((ctx.design() or {}).get("design") or {}).get("rocket") or {}).get("name")
    sec = doc.section("about", "What this pack holds")
    if name:
        sec.para("Rocket: ", T(fmt, name, "pk.rocket"), ".")
    sec.para(T(fmt, d["guidance"], "pk.guidance"), style="small")
    at = len(doc.sections)
    left = [x for x in chosen if x not in put]
    if left:
        sec = doc.section("missing", "Not in this pack yet")
        sec.table(["Document", "Why", "Page in the app"], [[T(fmt, x["title"], f"pk.miss.{x['id']}"), T(fmt, x["why"], f"pk.miss.{x['id']}.why"),
                                                            T(fmt, _page_title(x) if x["status"] == "missing" else "—", f"pk.miss.{x['id']}.page")] for x in left], [0.32, 0.42, 0.26])
    for x in put:
        doc.part(x["id"], x["title"])
        n = len(doc.sections)
        for t in by[x["id"]]["topics"]:
            _topic(ctx, doc, x["id"], t, fly, opts)
        for t in by[x["id"]]["texts"]:
            _text_section(doc, texts[t], mine)
        if x["status"] == "stale" and len(doc.sections) > n:
            doc.sections[n].callout("stale", "Stale: ", T(fmt, x["why"], f"pk.stale.{x['id']}"))
            doc.sections[n].blocks.insert(0, doc.sections[n].blocks.pop())
    if put:
        full.contents_section(doc, at)
    doc.documents = [{k: x[k] for k in ("id", "title", "status", "why", "page", "tab")} for x in chosen]


PAGES = {"designer": "Rocket Designer", "motor-library": "Motor Library", "flight": "Flight", "structures": "Structures & Recovery", "monte-carlo": "Monte Carlo", "solid": "Solid Motor",
         "hybrid": "Hybrid Motor", "test-data": "Test Data", "certification": "Certification & Competition", "flight-card": "Flight Card", "reports": "Reports"}


def _page_title(x: dict) -> str:
    return PAGES.get(x["page"], x["page"]) + (f", {x['tab']}" if x["tab"] else "")
