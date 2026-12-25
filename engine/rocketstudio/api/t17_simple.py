"""Simple mode (CERT-07, UX-S9; T17): where the one-page wizard stands, kit or .ork -> stability -> motor -> parachute ->
flight card.

This file holds no calculation (verify_T17 S1 scans it): every number of every step is the Rocket Designer's live answer
(t13), the Structures & Recovery result (t14), the Flight result (t15) or the flight card (t17), read through their own
functions. The wizard page calls the same routes those pages call to change the rocket, put a motor in, size the parachute and
fly; nothing here is a second copy of any of them.
"""

from __future__ import annotations

from typing import Any

STEPS = ("rocket", "stability", "motor", "parachute", "flight_card")


def state(sc: Any) -> dict:
    from . import t13, t14, t15, t17
    st = sc.session.status()
    design = sc.session.inputs_of("design")
    out: dict[str, Any] = {"mode": st.get("mode"), "steps": list(STEPS), "has_design": bool(design)}
    L: dict = {}
    if design:
        try:
            L = t13.live_route(sc, {}) or {}
        except Exception:  # noqa: BLE001 - a rocket the live numbers cannot handle says why on its step
            L = {}
    src = ((design or {}).get("source") or {}).get("kind") if design else None
    out["rocket"] = {"done": bool(design), "source": src, "name": (((design or {}).get("rocket") or {}).get("name")),
                     "length_m": L.get("length_m"), "diameter_m": L.get("diameter_m"), "error": (L.get("error") or {}).get("message")}
    out["stability"] = {"done": L.get("margin_cal") is not None and L.get("stability_status") == "green", "margin_cal": L.get("margin_cal"),
                        "cg_x_m": L.get("cg_x_m"), "cp_x_m": L.get("cp_x_m"), "status": L.get("stability_status"), "guide": L.get("guide"),
                        "note": L.get("stability_note")}
    mot = L.get("motor") or {}
    out["motor"] = {"done": bool(mot.get("designations")), "designations": mot.get("designations") or [],
                    "configuration": mot.get("configuration"), "mounts": [{"id": m.get("mount_id"), "name": m.get("mount_name")} for m in mot.get("linked") or []],
                    "mass_kg": (L.get("mass") or {}).get("launch_kg"), "apogee_estimate_m": (L.get("apogee") or {}).get("apogee_m")}
    try:
        mounts = (t13.state(sc) or {}).get("mounts") or []
    except Exception:  # noqa: BLE001
        mounts = []
    out["motor"]["mount_ids"] = [m.get("id") for m in mounts]
    rec: dict = {}
    if design:
        try:
            rec = t14.state(sc) or {}
        except Exception:  # noqa: BLE001
            rec = {}
    rr = rec.get("result") or {}
    devs = rr.get("devices") or rec.get("devices") or []       # before the first solve: the rocket's own, so that the step can size and solve them
    checks = {c["id"]: c for c in rec.get("checks") or []}
    main = (checks.get("main_descent") or {}) if rr else {}    # nothing to judge before the first solve
    # done only when a parachute opens and the main descent check passes (a chute left closed, e.g. a plugged motor's ejection
    # charge, makes the check "na": that is not a finished recovery step)
    main_rate = (rr.get("descent") or {}).get("main_rate_m_s")
    out["parachute"] = {"done": bool(devs) and rec.get("status") == "solved" and main_rate is not None and main.get("verdict") in ("pass", "warn"),
                        "warnings": [str(w) for w in rr.get("warnings") or []],
                        "status": rec.get("status"), "devices": [{"id": d.get("id"), "name": d.get("name"), "diameter_m": d.get("diameter_m"),
                                                                    "cd": d.get("cd"), "event": d.get("event"), "altitude_m": d.get("altitude_m")} for d in devs],
                        "main_descent_m_s": ((rr.get("descent") or {}).get("main_rate_m_s")), "verdict": main.get("verdict"), "why": main.get("why")}
    fl: dict = {}
    if design:
        try:
            fl = t15.state(sc) or {}
        except Exception:  # noqa: BLE001
            fl = {}
    fr = fl.get("result") or {}
    card = {}
    try:
        card = t17.flycard_state(sc)
    except Exception:  # noqa: BLE001
        card = {}
    out["flight_card"] = {"done": fl.get("status") == "solved" and not card.get("missing"), "flight_status": fl.get("status"),
                          "apogee_agl_m": ((fr.get("summary") or {}).get("apogee_agl_m")), "missing": card.get("missing") or [],
                          "stale": card.get("stale") or [], "fields": card.get("fields") or []}
    out["modules"] = {m: v.get("status") for m, v in (st.get("modules") or {}).items()}
    out["next"] = next((s for s in STEPS if not out[s]["done"]), None)
    return out
