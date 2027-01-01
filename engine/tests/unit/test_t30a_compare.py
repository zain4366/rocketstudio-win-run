"""T30a: what came back against the plan: where an event lands, the verdicts, and how long a test listens."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from rocketstudio.bench import settings as S
from rocketstudio.bench.compare import Matcher, summary
from t30a_helpers import PLANNED, inputs, rule


def matcher(*rules, t_first=-5.0) -> Matcher:
    return Matcher([S.Rule.model_validate(r) for r in rules], PLANNED, t_first)


def row(m, i=0, until=None) -> dict:
    return m.rows(until)[i]


@pytest.mark.parametrize("off,verdict", [(-0.0501, "early"), (-0.05, "on_time"), (0.0, "on_time"), (0.05, "on_time"), (0.0501, "late")])
def test_the_window(off, verdict):
    m = matcher(rule("main"))
    m.line("event MAIN now", 0.30 + off)
    r = row(m)
    assert r["verdict"] == verdict and r["off_s"] == pytest.approx(off) and r["planned_s"] == 0.30 and r["by"] == "event MAIN now"


def test_nothing_came():
    m = matcher(rule("main"), rule("none", text="ERROR"), rule("booster", text="X"))
    assert [r["verdict"] for r in m.rows()] == ["missing", "as_wanted", "no_event"]
    assert [row(m, 0, t)["verdict"] for t in (0.1, 0.299, 0.31, 0.349, 0.351)] == ["not_sent", "not_sent", "waiting", "waiting", "missing"]
    m.line("ERROR 7", 0.1)
    assert row(m, 1)["verdict"] == "unexpected"


def test_the_first_counts_and_the_others_are_repeats():
    m = matcher(rule("main"))
    for t in (0.29, 0.31, 0.45):
        m.line("EVENT MAIN", t)
    assert row(m)["landed_s"] == 0.29 and row(m)["repeats"] == 2


@pytest.mark.parametrize("text,line,want", [("MAIN {t_ms}", "main 5300 ms", 0.300), ("MAIN {t_ms}", "MAIN   5310", 0.310), ("main at {t_s} s", "MAIN AT 5.295 s", 0.295), ("{t_ms} main", "t=5301 MAIN", 0.301)])
def test_the_boards_own_time_counts(text, line, want):
    m = matcher(rule("main", text=text))
    m.line(line, 0.42)
    assert row(m)["landed_s"] == pytest.approx(want) and row(m)["arrived_s"] == 0.42 and row(m)["own_time"]


def test_words_are_no_pattern():
    m = matcher(rule("main", text="fire (1).*"))
    m.line("fire 11", 0.3)
    assert row(m)["verdict"] == "missing"
    m.line("FIRE (1).* ok", 0.3)
    assert row(m)["verdict"] == "on_time"
    assert row(matcher(rule("main", text="MAIN {t_ms}")))["verdict"] == "missing"


def test_pins():
    m = matcher(rule("main", way="pin", pin="dsr", edge="on"), rule("apogee", way="pin", pin="cts", edge="off"))
    rest = {"cts": True, "dsr": False, "cd": False, "ri": False}
    m.pin(rest, -5.0)                                                                                                   # how they are at rest is no event
    m.pin({**rest, "cts": False}, 0.21)
    m.pin({**rest, "dsr": True, "cts": False}, 0.31)
    m.pin({**rest, "dsr": True}, 0.4)
    assert [(r["landed_s"], r["verdict"], r["repeats"]) for r in m.rows()] == [(0.31, "on_time", 0), (0.21, "on_time", 0)] and row(m)["by"] == "pin DSR went on"


def test_outputs():
    m = matcher(rule("main", way="actuator", channel=3, above=0.6))
    for t, x in ((0.1, 0.0), (0.2, 0.6), (0.31, 0.61), (0.32, 1.0), (0.33, 0.0), (0.34, 1.0)):
        m.actuators((0.0, 0.0, x, *[0.0] * 13), t)
    assert row(m)["landed_s"] == 0.31 and row(m)["repeats"] == 1                                                        # each rise counts, not each packet


def test_a_rule_that_is_off_is_not_asked():
    m = matcher(rule("main", on=False), rule("apogee"))
    m.line("EVENT MAIN", 0.3)
    assert [r["rule"] for r in m.rows()] == ["apogee"]


def test_summary():
    m = matcher(rule("main"), rule("apogee"), rule("none", text="ERROR"))
    m.line("EVENT MAIN", 0.3)
    s = summary(m.rows())
    assert s == {"rules": 3, "as_planned": 2, "all_as_planned": False, "counts": {"on_time": 1, "missing": 1, "as_wanted": 1}}
    m.line("EVENT APOGEE", 0.2)
    assert summary(m.rows())["all_as_planned"] and not summary([])["all_as_planned"]


def test_until_when_the_stream_goes():
    ev = [{"key": "apogee", "t_s": 10.0, "kind": "apogee"}, {"key": "main", "t_s": 20.0, "kind": "deployment"}, {"key": "landing", "t_s": 40.0, "kind": "landing"}]
    end = lambda **kw: S.end_of(i := inputs(**{"stop": "after_last", "stop_after_s": 5, **kw}), ev, S.rules_of(i, ev))  # noqa: E731
    assert end() == 25.0 and end(stop="landing") == 40.0 and end(stop_after_s=100) == 40.0
    assert end(rules=[rule("apogee")]) == 15.0 and end(rules=[rule("apogee", late_s=12.0)]) == 22.0                       # never before the last rule's time is over
    assert end(rules=[rule("none", text="ERROR")]) == 25.0 and end(rules=[]) == 25.0
    assert S.end_of(inputs(), [], []) == 0.0


def test_rules_to_start_with():
    assert [(r["event"], r["text"]) for r in S.start_rules(PLANNED)] == [("apogee", "EVENT APOGEE"), ("main", "EVENT MAIN")]
    two = [*PLANNED, {**PLANNED[1], "key": "main:2"}]
    assert [(r["id"], r["text"]) for r in S.start_rules(two)][-1] == ("main-2", "EVENT MAIN2")


@pytest.mark.parametrize("bad", [{"text": ""}, {"text": "{t_ms}"}, {"text": "A {t_ms} {t_s}"}, {"text": "A\nB"}, {"way": "pin", "pin": "rts"}, {"way": "actuator", "channel": 17}, {"late_s": -1}, {"sound": 1}])
def test_rules_that_wait_for_nothing(bad):
    with pytest.raises(ValidationError):
        S.Rule.model_validate({**rule("main"), **bad})


def test_settings_of_the_whole_bench():
    with pytest.raises(ValidationError):
        inputs(rules=[rule("main"), rule("main")])
    with pytest.raises(ValidationError):
        inputs(send_first="grüß")
    assert S.stored({}, []) is None and S.stored({"pad_s": 3.0}, []) == {"inputs": {"pad_s": 3.0}}
