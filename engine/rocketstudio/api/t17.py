"""Sidecar side of the T17 pages: Reports (UX-RP1..RP3), Fly Day (Certification UX-CE1, CE2; Flight Card UX-FC1), Design diff
(UX-DF1), Help (UX-HE1 core) and Show calculation (HLP-02); RPT-01, RPT-06, CERT-01, EXP-04, HLP-01, HLP-05, HLP-07 (UI).

Every number comes from the solved results (rocketstudio.reports reads them through the other pages' functions) and is formatted
by the UI's own formatter. The pages compute nothing. Routes (SI; errors {code, message, why, fix, field}):

  GET  /v1/reports/kinds           report kinds with their sections (UX-RP1 checklist)
  GET  /v1/reports/settings        the project's report-builder choices (cover fields, sections, page size)
  POST /v1/reports/settings        {cover?, sections?, page_size?}: store them (fly-day settings, one undo step, stale nothing)
  POST /v1/reports/preview         {kind, sections?, cover?, page_size?, diff?}: the document model with the page of every number
                                   (UX-RP2), the status of the modules it quotes, pages; the PDF is kept for /pdf and /export
  POST /v1/reports/export          the same body: the PDF written to the export folder (UX-RP3) -> {path, name, bytes, id}; T25: format "html"
                                   writes the report as one HTML file (RPT-05)
  GET  /v1/reports/pdf?id=…        the PDF bytes of a preview or export (the Reports page's "Open PDF"; the page run saves it)
  GET  /v1/flycard/state           the card's fields (value, or "Missing: …" with what to do; stale fields marked), the card
                                   inputs, the preview model and its status
  POST /v1/flycard/fields          {card: {flyer, member_number, date, site_name, overrides}}: store them (one undo step)
  GET  /v1/cert/state              organisations and levels from the dated rules file (date, source, rule), the selection, the
                                   motor-class check, the checklist (UX-CE2) with each item's status and the page that makes it
  POST /v1/cert/select             {org, level}: the selection (also the Safety checks' flyer level, so both agree)
  POST /v1/cert/limits             {org, level, min_class?, max_class?}: edit a level's classes (stored only when different)
  POST /v1/cert/item               {id, done}: tick an item the app cannot check (written exam, witness)
  POST /v1/diff                    {a, b}: the design diff of two versions (EXP-04)
  GET  /v1/help/index · /v1/help/glossary · /v1/help/about · GET /v1/help/page?id=methods/<module>
  POST /v1/help/calc               {id, value?, kind?, context?}: Show calculation of a KPI card
  GET  /v1/simple/state            Simple mode: where the wizard stands (t17_simple)
"""

from __future__ import annotations

import copy
import threading
import time
import uuid
from typing import Any

from .ui_routes import RouteError, export_save

_LOCK = threading.Lock()
_PDFS: dict[str, tuple[float, str, bytes]] = {}       # id -> (time, file name, bytes); the last few previews and exports
KEEP = 12


def _err(exc: Exception, status: int = 422) -> RouteError:
    d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "FAILED", "message": str(exc)}
    return RouteError(d.get("code") or "FAILED", d.get("message") or str(exc), d.get("why", ""), d.get("fix", ""), d.get("field", ""), status=status)


def _keep(name: str, data: bytes) -> str:
    rid = uuid.uuid4().hex[:12]
    with _LOCK:
        _PDFS[rid] = (time.time(), name, data)
        for k in sorted(_PDFS, key=lambda k: _PDFS[k][0])[:-KEEP]:
            _PDFS.pop(k, None)
    return rid


def _opts(sc: Any, body: dict) -> dict:
    stored = (sc.session.fly_day().get("reports") or {})
    o = {k: body[k] for k in ("sections", "cover", "page_size", "diff", "card", "cert") if k in body}
    if "cover" not in o and stored.get("cover"):
        o["cover"] = stored["cover"]
    if "page_size" not in o and stored.get("page_size"):
        o["page_size"] = stored["page_size"]
    if body.get("format") == "html":
        o["html"] = True
    return o


def _build(sc: Any, body: dict) -> dict:
    from .. import reports
    kind = body.get("kind")
    try:
        return reports.build(str(kind), sc, _opts(sc, body))
    except reports.ReportError as exc:
        raise _err(exc) from None
    except Exception as exc:  # noqa: BLE001 - a source the diff cannot read, an unreadable file
        if hasattr(exc, "as_dict"):
            raise _err(exc) from None
        raise


def _file_name(sc: Any, r: dict) -> str:
    st = sc.session.status()
    base = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in (st.get("name") or "project")).strip().replace(" ", "_") or "project"
    return f"{base}_{r['kind']}.pdf"


def preview(sc: Any, body: dict) -> dict:
    r = _build(sc, body)
    rid = _keep(_file_name(sc, r), r["pdf"])
    return {"id": rid, "kind": r["kind"], "title": r["title"], "pages": r["pages"], "doc": r["doc"], "status": r["status"],
            "marks": r["marks"], **({"documents": r["documents"]} if "documents" in r else {}),                                    # T25
            "plot_pages": r["plot_pages"], "build_ms": r["build_ms"], "bytes": len(r["pdf"]), "page_size": r["page_size"],
            **({"card_fields": r["card_fields"]} if "card_fields" in r else {})}


def export(sc: Any, body: dict) -> dict:
    if body.get("format") not in (None, "pdf", "html"):
        raise RouteError("BAD_FORMAT", "a report is written as pdf or html", field="format")
    if body.get("format") == "html":                                                     # T25 (RPT-05): one file that opens without the app
        r = _build(sc, body)
        name = str(body.get("name") or _file_name(sc, r))
        name = name[:-4] if name.lower().endswith(".pdf") else name
        name += "" if name.lower().endswith(".html") else ".html"
        out = export_save(sc.export_dir, {"filename": name, "text": r["html"]})
        return {"id": None, "name": name, "path": out["path"], "bytes": out["bytes"], "pages": r["pages"], "status": r["status"], "marks": r["marks"]}
    r = _build(sc, body)
    name = str(body.get("name") or _file_name(sc, r))
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    import base64
    out = export_save(sc.export_dir, {"filename": name, "base64": base64.b64encode(r["pdf"]).decode("ascii")})
    rid = _keep(name, r["pdf"])
    return {"id": rid, "name": name, "path": out.get("path"), "bytes": len(r["pdf"]), "pages": r["pages"], "status": r["status"]}


def pdf_bytes(rid: str) -> tuple[str, bytes] | None:
    with _LOCK:
        v = _PDFS.get(rid)
    return (v[1], v[2]) if v else None


def kinds_get(sc: Any) -> dict:
    from .. import reports
    return {"kinds": reports.kinds()}


def settings_get(sc: Any) -> dict:
    return {"reports": sc.session.fly_day().get("reports") or {}}


def settings_set(sc: Any, body: dict) -> dict:
    cur = copy.deepcopy(sc.session.fly_day().get("reports") or {})
    for k in ("cover", "sections", "page_size"):
        if k in body:
            if body[k] in (None, {}, []):
                cur.pop(k, None)
            else:
                cur[k] = body[k]
    if cur.get("page_size") not in (None, "A4", "Letter"):
        raise RouteError("BAD_PAGE_SIZE", "page_size must be A4 or Letter", field="page_size")
    return {"reports": sc.session.set_fly_day("reports", cur or None).get("reports") or {}}


# ----------------------------------------------------------------------------- flight card

def flycard_state(sc: Any) -> dict:
    from .. import reports
    r = reports.build("flight_card", sc, {})
    rid = _keep(_file_name(sc, r), r["pdf"])
    fd = sc.session.fly_day()
    return {"id": rid, "fields": r["card_fields"], "status": r["status"], "doc": r["doc"], "pages": r["pages"], "card": fd.get("card") or {},
            "cert": fd.get("cert") or {}, "missing": [f["label"] for f in r["card_fields"] if f["status"] == "missing"],
            "stale": [f["label"] for f in r["card_fields"] if f.get("stale")]}


CARD_KEYS = ("flyer", "member_number", "date", "site_name", "overrides", "notes")


def flycard_fields(sc: Any, body: dict) -> dict:
    card = body.get("card")
    if not isinstance(card, dict):
        raise RouteError("BAD_CARD", "card must be an object", field="card")
    bad = [k for k in card if k not in CARD_KEYS]
    if bad:
        raise RouteError("BAD_FIELD", f"unknown card field {bad[0]!r}", field=bad[0], fix="one of: " + ", ".join(CARD_KEYS))
    cur = copy.deepcopy(sc.session.fly_day().get("card") or {})
    for k, v in card.items():
        if k == "overrides":
            if not isinstance(v, dict):
                raise RouteError("BAD_FIELD", "overrides must be an object {field: text}", field="overrides")
            ov = {f: str(t) for f, t in v.items() if str(t or "").strip()}
            if ov:
                cur["overrides"] = ov
            else:
                cur.pop("overrides", None)
        elif v is None or str(v).strip() == "":
            cur.pop(k, None)
        else:
            cur[k] = str(v)
    sc.session.set_fly_day("card", cur or None)
    return flycard_state(sc)


# ----------------------------------------------------------------------------- certification

def _cert_sel(sc: Any) -> dict:
    return copy.deepcopy(sc.session.fly_day().get("cert") or {})


def cert_state(sc: Any) -> dict:
    from .. import cert
    from .t13 import live_route
    try:
        rules = cert.load_rules()
    except cert.CertError as exc:
        raise _err(exc, 500) from None
    sel = _cert_sel(sc)
    org = sel.get("org") or (rules.get("organisations") or [{}])[0].get("id")
    level = sel.get("level")
    limits = sel.get("limits") or {}
    orgs = []
    for o in rules.get("organisations") or []:
        lvls = []
        for lv in o.get("levels") or []:
            r = cert.level_rule(o["id"], lv["level"], rules, limits)
            lvls.append({"level": lv["level"], "min_class": r["min_class"], "max_class": r["max_class"], "file_min_class": lv["min_class"],
                         "file_max_class": lv["max_class"], "edited": r["edited"], "rule": lv.get("rule"), "date": lv.get("date"), "source": lv.get("source"),
                         "requirements": lv.get("requirements") or []})
        orgs.append({"id": o["id"], "name": o.get("name"), "source": o.get("source"), "date": o.get("date"), "levels": lvls})
    L = {}
    try:
        L = live_route(sc, {}) if (sc.session.inputs_of("design")) else {}
    except Exception:  # noqa: BLE001
        L = {}
    cfg = ((L or {}).get("motor") or {}).get("configuration") or {}
    it = cfg.get("total_impulse_Ns")
    check = None
    if level and it:
        check = cert.check_motor(it, org, level, limits, rules)
    items = _checklist(sc, rules, org, level, sel, L)
    return {"rules": {"date": rules.get("date"), "source": rules.get("source"), "description": rules.get("description")},
            "guidance": rules.get("guidance"), "organisations": orgs, "selection": {"org": org, "level": level},
            "motor": {"total_impulse_Ns": it, "class": cfg.get("class"), "designations": ((L or {}).get("motor") or {}).get("designations") or []},
            "check": check, "checklist": items, "margin_cal": (L or {}).get("margin_cal"),
            "done": sum(1 for i in items if i["status"] == "done"), "open": sum(1 for i in items if i["status"] != "done")}


def _checklist(sc: Any, rules: dict, org: str | None, level: str | None, sel: dict, L: dict) -> list[dict]:
    """UX-CE2: what the level usually needs, each item with its status in this project and the page that makes it."""
    from .. import cert
    if not (org and level):
        return []
    try:
        lv = cert.level_rule(org, level, rules)
    except cert.CertError:
        return []
    from . import t14, t15
    st = sc.session.status()
    mods = st.get("modules") or {}
    try:
        fl = t15.state(sc)
    except Exception:  # noqa: BLE001
        fl = {}
    cards = {c["id"]: c for c in (fl.get("cards") or [])} if (fl or {}).get("result") else {}
    try:
        rec = t14.state(sc)
    except Exception:  # noqa: BLE001
        rec = {}
    rchecks = {c["id"]: c for c in (rec.get("checks") or [])}
    ticked = set(sel.get("done") or [])
    out = []
    for r in lv.get("requirements") or []:
        chk = r.get("check")
        status, why = "open", ""
        if chk == "manual":
            status = "done" if r["id"] in ticked else "manual"
            why = "tick it when it is done" if status == "manual" else "ticked by you"
        elif chk in ("stability", "rail_exit", "main_descent"):
            c = cards.get(chk) or rchecks.get(chk)
            v = (c or {}).get("verdict")
            status = {"pass": "done", "warn": "warning", "fail": "failed"}.get(v, "open")
            why = (c or {}).get("why") or "solve the flight"
        elif chk in ("flight", "mc", "aero"):
            s = (mods.get(chk) or {}).get("status")
            status = "done" if s == "solved" else ("stale" if s == "stale" else "open")
            why = {"done": "solved", "stale": "solved, but stale: solve again"}.get(status, "not solved yet")
        elif chk == "design_review":
            s = (mods.get("flight") or {}).get("status")
            status = "ready" if s == "solved" else "open"
            why = "export the design review report on the Reports page" if s == "solved" else "solve the flight first"
        elif chk == "single_motor":
            lk = ((L or {}).get("motor") or {}).get("linked") or []
            n = sum(int(x.get("count") or 1) for x in lk)
            status = "done" if n == 1 and len({x.get("stage") for x in lk}) <= 1 else ("open" if n == 0 else "failed")
            why = "one motor in one stage" if status == "done" else ("no motor yet" if n == 0 else "a cluster or more than one stage")
        elif chk == "electronic_deploy":
            devs = ((rec.get("result") or {}).get("devices") or [])
            ok = any(d.get("event") in ("apogee", "altitude", "accelerometer") for d in devs)
            status = "done" if ok else "open"
            why = "a device deploys from the altimeter" if ok else "every device uses the motor's ejection charge or a timer"
        out.append({"id": r["id"], "text": r.get("text"), "status": status, "why": why, "page": r.get("page"), "check": chk,
                    "date": r.get("date"), "source": r.get("source")})
    return out


def cert_select(sc: Any, body: dict) -> dict:
    from .. import cert
    org, level = body.get("org"), body.get("level")
    rules = cert.load_rules()
    try:
        if level is not None:
            cert.level_rule(str(org), str(level), rules)
        elif org is not None and not any(o.get("id") == org for o in rules.get("organisations") or []):
            raise cert.CertError("UNKNOWN_ORG", f"no organisation {org!r}", "org")
    except cert.CertError as exc:
        raise _err(exc) from None
    cur = _cert_sel(sc)
    if org is not None:
        cur["org"] = org
    cur["level"] = level
    if not cur.get("level"):
        cur.pop("level", None)
    sc.session.set_fly_day("cert", cur or None)
    # the Safety checks' "motor class for the flyer's level" reads the same level (T14 SET-09; stored only when set)
    from ..recovery import limits
    lv = level if level in limits.LEVELS else None
    try:
        sc.session.set_safety({"motor_class": {"level": lv}})
    except Exception:  # noqa: BLE001 - the safety limit is a convenience; the certification check stands on its own
        pass
    return cert_state(sc)


def cert_limits(sc: Any, body: dict) -> dict:
    from .. import cert
    cur = _cert_sel(sc)
    try:
        new = cert.merge_overrides(cur.get("limits"), str(body.get("org")), str(body.get("level")), body.get("min_class"), body.get("max_class"))
    except cert.CertError as exc:
        raise _err(exc) from None
    if new:
        cur["limits"] = new
    else:
        cur.pop("limits", None)
    sc.session.set_fly_day("cert", cur or None)
    return cert_state(sc)


def cert_item(sc: Any, body: dict) -> dict:
    cur = _cert_sel(sc)
    done = set(cur.get("done") or [])
    iid = str(body.get("id") or "")
    if not iid:
        raise RouteError("BAD_ITEM", "id is required", field="id")
    if body.get("done"):
        done.add(iid)
    else:
        done.discard(iid)
    if done:
        cur["done"] = sorted(done)
    else:
        cur.pop("done", None)
    sc.session.set_fly_day("cert", cur or None)
    return cert_state(sc)


# ----------------------------------------------------------------------------- design diff, help, calc

def diff_route(sc: Any, body: dict) -> dict:
    from .. import reports
    try:
        d = reports.run_diff(sc, {"a": body.get("a") or {}, "b": body.get("b") or {"current": True}})
    except Exception as exc:  # noqa: BLE001
        if hasattr(exc, "as_dict"):
            raise _err(exc) from None
        raise
    d.pop("doc_a", None)
    d.pop("doc_b", None)
    d["undo_checkpoints"] = sc.session.status().get("undo", 0)
    return d


def help_index(sc: Any) -> dict:
    from ..help import content
    return content.index()


def help_page(sc: Any, q: dict) -> dict:
    from ..help import content
    pid = (q.get("id") or [""])[0]
    mod = pid.split("/", 1)[1] if pid.startswith("methods/") else pid
    p = next((x for x in content.methods_pages() if x["module"] == mod), None)
    if p is None:
        raise RouteError("NOT_FOUND", f"no help page {pid!r}", field="id", status=404)
    out = copy.deepcopy(p)
    for b in out["blocks"]:
        if b.get("refs"):
            b["references"] = [content.ref_text(r) for r in b["refs"]]
    return out


def help_glossary(sc: Any) -> dict:
    from ..help import content
    terms = content.glossary()
    return {"terms": [dict(t, references=[content.ref_text(r) for r in t.get("refs") or []]) for t in terms]}


def help_about(sc: Any) -> dict:
    from ..help import content
    return content.about()


def help_calc(sc: Any, body: dict) -> dict:
    from ..help import calc
    cid = str(body.get("id") or "")
    try:
        return calc.calc(sc, cid, body.get("value"), body.get("kind"), body.get("context") if isinstance(body.get("context"), dict) else None)
    except KeyError:
        raise RouteError("NO_CALCULATION", f"no Show calculation for {cid!r}", field="id", status=404) from None


def simple_state(sc: Any) -> dict:
    from . import t17_simple
    return t17_simple.state(sc)


GET = {"/v1/reports/kinds": kinds_get, "/v1/reports/settings": settings_get, "/v1/flycard/state": flycard_state, "/v1/cert/state": cert_state,
       "/v1/help/index": help_index, "/v1/help/glossary": help_glossary, "/v1/help/about": help_about, "/v1/simple/state": simple_state}
POST = {"/v1/reports/preview": preview, "/v1/reports/export": export, "/v1/reports/settings": settings_set, "/v1/flycard/fields": flycard_fields,
        "/v1/cert/select": cert_select, "/v1/cert/limits": cert_limits, "/v1/cert/item": cert_item, "/v1/diff": diff_route, "/v1/help/calc": help_calc}
PREFIXES = ("/v1/reports/", "/v1/flycard/", "/v1/cert/", "/v1/help/", "/v1/simple/")


def handle(handler: Any, method: str, path: str, q: dict) -> bool:
    if not (path.startswith(PREFIXES) or path == "/v1/diff"):
        return False
    sc = handler.sc
    if method == "GET" and path == "/v1/reports/pdf":
        got = pdf_bytes((q.get("id") or [""])[0])
        if got is None:
            handler._err(404, "NOT_FOUND", "no such PDF (build the preview again)")
            return True
        name, data = got
        handler._send(200, data, "application/pdf", {"Content-Disposition": f'inline; filename="{name}"'})
        return True
    if method == "GET" and path == "/v1/help/page":
        handler._json(200, help_page(sc, q))
        return True
    if method == "GET" and path in GET:
        handler._json(200, GET[path](sc))
        return True
    if method == "POST" and path in POST:
        handler._json(200, POST[path](sc, handler._body()))
        return True
    if path in GET or path in POST:
        handler._err(405, "METHOD", f"{method} not allowed on {path}")
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
