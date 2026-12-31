"""T30a: a test from the first line to the verdicts, in the loop-back and against a port of the test's own. The traces are 0.6 s long, so each test takes about two seconds."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from rocketstudio.bench import mavlink, runner, text
from rocketstudio.bench.settings import BenchInputs, Text
from rocketstudio.bench.trace import BenchError, check_rate
from t30a_helpers import Port, inputs, rule, small, test_of

SLACK_S = 0.05                                                         # a busy test machine; how well the pace is kept is measured by tools/run_T30a.py


@pytest.mark.parametrize("fmt", ["text", "mavlink"])
def test_every_line_once_and_in_order(fmt):
    p, tr = Port(), small()
    r = test_of(tr, p, format=fmt, rules=[rule("main")])
    assert p.sent == runner.frames_of(tr, inputs(format=fmt)) and p.closed
    assert r["state"] == "finished" and r["lines"] == r["lines_of_the_trace"] == 61 and r["samples"] == {"accelerometer": 61, "gyroscope": 61, "barometer": 31, "gnss": 7}
    assert r["events"][0]["verdict"] == "missing" and r["bytes"] == sum(map(len, p.sent)) and r["until_s"] == pytest.approx(0.5)


def test_the_header_goes_first():
    p = Port()
    test_of(small(), p, text={"header": True}, rules=[])
    assert p.sent[0] == text.header(Text(header=True)) and len(p.sent) == 62


def test_a_late_line_does_not_move_the_others():
    p, tr = Port(slow={20: 0.1}), small()
    r = runner.Run(tr, inputs(rules=[]), p)
    r()
    late = r.late * 1e3
    assert 80.0 < late[21] < 100.0 + SLACK_S * 1e3 and late[-1] < SLACK_S * 1e3                          # a tenth of a second is made up for at once: the stream does not drift
    assert not r.timing()["kept"]


@pytest.mark.parametrize("fmt", ["text", "mavlink"])
def test_the_perfect_computer(fmt):
    r = test_of(format=fmt, rules=[rule("apogee"), rule("main"), rule("none", text="ERROR")]) if fmt == "text" else \
        test_of(format=fmt, rules=[rule("apogee"), rule("main", way="actuator", channel=2), rule("none", text="ERROR")])
    assert [e["verdict"] for e in r["events"]] == ["on_time", "on_time", "as_wanted"] and r["summary"]["all_as_planned"]
    assert all(-1e-6 <= e["off_s"] < SLACK_S for e in r["events"][:2]) and r["events"][0]["planned_height_m"] == pytest.approx(120.0)


def test_pins_of_the_perfect_computer():
    r = test_of(rules=[rule("apogee", way="pin", pin="cts"), rule("main", way="pin", pin="ri", edge="off")])
    assert [e["verdict"] for e in r["events"]] == ["on_time", "on_time"]


def test_the_boards_own_time():
    r = test_of(rules=[rule("main", text="MAIN {t_ms}")])
    e = r["events"][0]
    assert e["own_time"] and e["off_s"] == pytest.approx(0.0, abs=1e-6) and e["arrived_s"] >= e["landed_s"] - 1e-6


@pytest.mark.parametrize("fmt", ["text", "mavlink"])
def test_the_wire(fmt):
    r = test_of(player="wire", format=fmt, rules=[rule("main", text="$SIM")])
    assert r["echo"]["lines"] == r["echo"]["of"] == 61 and 0 <= r["echo"]["delay_50_ms"] < SLACK_S * 1e3
    assert r["events"][0]["verdict"] == "missing" and [x["kind"] for x in r["log"]] == ["note"]          # the bench does not take its own words for an answer


def test_the_practice_computer_says_what_it_lacks():
    r = test_of(player="practice", text={"columns": [{"key": "clock", "unit": "ms", "digits": 0}]})
    assert r["log"][0]["text"] == "PRACTICE COMPUTER READY, BUT THE STREAM LACKS THE ACCELERATION AND THE AIR PRESSURE"


def test_cancel_keeps_what_there_is():
    n = []
    r = test_of(cancelled=lambda: bool(n) and n[-1]["live"]["sent"] > 4, emit=n.append, rules=[rule("apogee", early_s=9), rule("landing")])      # at the first report, long before the landing
    assert r["state"] == "cancelled" and 0 < r["lines"] < 61 and r["events"][1]["verdict"] == "not_sent" and r["lines"] == r["timing"]["lines"]
    assert n[0]["live"]["of"] == 61


def test_a_cancel_inside_the_window_is_no_verdict():
    p = Port()
    r = test_of(small(), p, cancelled=lambda: len(p.sent) > 42, rules=[rule("main", late_s=9.0)])
    assert r["state"] == "cancelled" and r["events"][0]["verdict"] == "not_sent"


def test_it_listens_while_an_event_can_still_come():
    p = Port()

    def late_answer():
        while len(p.sent) < 61:
            time.sleep(0.005)
        time.sleep(1.3)                                                # the lines are out and one second of listening is over by then
        p.answers.append(b"EVENT LANDING\n")

    threading.Thread(target=late_answer, daemon=True).start()
    r = test_of(small(), p, rules=[rule("landing", late_s=1.6)])
    assert r["events"][0]["verdict"] == "on_time" and r["events"][0]["off_s"] > 1.0


def test_a_full_line_does_not_start():
    port = {"connection": "port", "serial": {"baud": 9600}}
    with pytest.raises(BenchError) as e:
        runner.run(small(), inputs(**port), "COM1")                                                    # said before the port is touched
    assert e.value.code == "LINE_FULL" and "9,600" in e.value.message
    usb = runner.load(small().t, [90] * 61, inputs(connection="port", serial={"baud": 9600, "own_usb": True}))
    assert usb["percent"] is None and usb["bytes_per_s"] == 90 * 61


def test_how_full_the_line_is():
    t = np.arange(301) / 100.0
    x = runner.load(t, [96] * 301, BenchInputs(serial={"baud": 115200}))
    assert x["percent"] == pytest.approx(100 * 100 * 96 / 11520) and x["line_s"] == pytest.approx(96 / 11520)
    assert runner.load(t, [96] * 301, BenchInputs(serial={"baud": 115200, "parity": "even", "stop_bits": 2}))["percent"] == pytest.approx(100 * 100 * 96 * 12 / 115200)
    with pytest.raises(BenchError):
        check_rate(501.0)


def test_it_waits_for_the_board():
    p = Port()
    threading.Timer(0.3, lambda: p.answers.append(b"boot\r\nready v2\r\n")).start()
    t0 = time.perf_counter()
    r = test_of(small(), p, send_first="GO", wait_for="READY", wait_s=5, rules=[])
    assert p.sent[0] == b"GO\n" and len(p.sent) == 62 and time.perf_counter() - t0 > 0.9 and [x["text"] for x in r["log"]] == ["boot", "ready v2"] and r["log"][0]["t_s"] is None
    q = Port()
    q.answers.append(b"hello\n")
    with pytest.raises(BenchError) as e:
        test_of(small(), q, wait_for="READY", wait_s=1, rules=[])
    assert e.value.code == "NO_ANSWER" and "1 lines" in e.value.why and q.sent == [] and q.closed


def test_a_port_that_goes_away_is_said():
    class Gone(Port):
        def write(self, data):
            super().write(data)
            if len(self.sent) == 10:
                raise BenchError("PORT_LOST", "gone")
    p = Gone()
    with pytest.raises(BenchError) as e:
        test_of(small(), p, rules=[])
    assert e.value.code == "PORT_LOST" and p.closed


def test_long_and_strange_answers():
    p = Port()
    p.answers += [b"x" * 3000 + b"\n", bytes(range(128, 200)) + b"\n", b"\r\n", b"no end"]
    r = test_of(small(), p, rules=[])
    assert len(r["log"]) == 2 and len(r["log"][0]["text"]) == runner.LINE_MOST and r["back"]["lines"] == 2


def test_status_text_is_a_line():
    p = Port()
    p.answers.append(mavlink.packet(mavlink.STATUSTEXT, (6, b"EVENT MAIN", 0, 0), 0, 1, 1))
    r = test_of(small(), p, format="mavlink", rules=[rule("none", text="EVENT MAIN")])
    assert [x["text"] for x in r["log"]] == ["EVENT MAIN"]
