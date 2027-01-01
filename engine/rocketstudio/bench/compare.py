"""What came back against what the flight planned (ADR-035 decisions 9 to 11). Times are flight times: seconds from ignition, on the axis of the timeline."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .settings import Rule

NUMBER = r"\s*([-+]?\d+(?:\.\d*)?|[-+]?\.\d+)"


class Matcher:
    """Feeds on what the port gives and keeps, for each rule, the first time it was met and how often after that."""

    def __init__(self, rules: list[Rule], planned: list[dict], t_first: float):
        self.rules, self.at, self.t_first = rules, {e["key"]: e for e in planned}, t_first
        self.landed: dict[str, dict] = {}
        self.again: dict[str, int] = {}
        self.pins: dict[str, bool] | None = None
        self.high: dict[int, bool] = {}
        self.patterns = {r.id: self._pattern(r.text) for r in rules if r.on and r.way == "text"}
        self.first: Callable[[Rule, float], None] | None = None        # told of each rule's first hit and when it arrived

    @staticmethod
    def _pattern(words: str) -> tuple[Any, float]:
        for mark, scale in (("{t_ms}", 1e-3), ("{t_s}", 1.0)):
            if mark in words:
                a, b = words.split(mark)
                return re.compile(re.escape(a.strip()) + NUMBER + r"\s*" + re.escape(b.strip()) if b.strip() else re.escape(a.strip()) + NUMBER, re.IGNORECASE), scale
        return re.compile(re.escape(words.strip()), re.IGNORECASE), 0.0

    def _hit(self, r: Rule, t: float, arrived: float, by: str, own_time: bool) -> None:
        if r.id in self.landed:
            self.again[r.id] = self.again.get(r.id, 0) + 1
        else:
            self.landed[r.id] = {"t_s": t, "arrived_s": arrived, "by": by[:200], "own_time": own_time}
            if self.first is not None:
                self.first(r, arrived)

    def line(self, words: str, t: float) -> None:
        for r in self.rules:
            if r.id in self.patterns:
                pattern, scale = self.patterns[r.id]
                m = pattern.search(words)
                if m:
                    self._hit(r, self.t_first + float(m.group(1)) * scale if scale else t, t, words, bool(scale))

    def pin(self, state: dict[str, bool], t: float) -> None:
        """The state of the input pins; the first look only says how they are at rest."""
        before, self.pins = self.pins, dict(state)
        if before is None:
            return
        for r in self.rules:
            if r.on and r.way == "pin" and state.get(r.pin) != before.get(r.pin) and state.get(r.pin) == (r.edge == "on"):
                self._hit(r, t, t, f"pin {r.pin.upper()} went {r.edge}", False)

    def actuators(self, controls: tuple, t: float) -> None:
        for i, r in enumerate(self.rules):
            if r.on and r.way == "actuator":
                now = controls[r.channel - 1] > r.above
                if now and not self.high.get(i, False):
                    self._hit(r, t, t, f"output {r.channel} at {controls[r.channel - 1]:.3g}", False)
                self.high[i] = now

    def rows(self, sent_until: float | None = None) -> list[dict]:
        """One row per rule that is on. `sent_until`: the flight time up to which the stream has gone out; an event after it is still to come."""
        out = []
        for r in self.rules:
            if not r.on:
                continue
            plan, hit = self.at.get(r.event), self.landed.get(r.id)
            row = {"rule": r.id, "event": r.event, "label": plan["label"] if plan else "Must not come" if r.event == "none" else r.event, "way": r.way, "planned_s": plan["t_s"] if plan else None,
                   "landed_s": hit["t_s"] if hit else None, "arrived_s": hit["arrived_s"] if hit else None, "own_time": bool(hit and hit["own_time"]), "by": hit["by"] if hit else "",
                   "off_s": hit["t_s"] - plan["t_s"] if hit and plan else None, "repeats": self.again.get(r.id, 0), "early_s": r.early_s, "late_s": r.late_s}
            if r.event == "none":
                row["verdict"] = "unexpected" if hit else "as_wanted"
            elif plan is None:
                row["verdict"] = "no_event"
            elif hit is None:
                row["verdict"] = "missing" if sent_until is None or sent_until >= plan["t_s"] + r.late_s else "not_sent" if sent_until < plan["t_s"] else "waiting"
            else:
                row["verdict"] = "early" if row["off_s"] < -r.early_s - 1e-9 else "late" if row["off_s"] > r.late_s + 1e-9 else "on_time"
            out.append(row)
        return out


GOOD = ("on_time", "as_wanted")


def summary(rows: list[dict]) -> dict:
    """How the test went: {verdict: number}, and whether every rule came as it should."""
    n: dict[str, int] = {}
    for r in rows:
        n[r["verdict"]] = n.get(r["verdict"], 0) + 1
    return {"rules": len(rows), "as_planned": sum(n.get(k, 0) for k in GOOD), "all_as_planned": bool(rows) and all(r["verdict"] in GOOD for r in rows), "counts": n}
