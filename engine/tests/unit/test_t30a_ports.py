"""T30a: which names are ports, how pySerial is asked to open one, and that nothing of the bench can reach a network. A made-up `serial` stands in for the port; real and virtual ports: tools/run_T30a.py."""

from __future__ import annotations

import ast
import sys
import types

import pytest

from rocketstudio.bench import ports
from rocketstudio.bench.settings import Serial
from rocketstudio.bench.trace import BenchError
from t30a_helpers import ROOT, inputs


@pytest.mark.parametrize("name,want", [("COM5", "COM5"), (" com12 ", "COM12"), ("cncb0", "CNCB0"), ("/dev/ttyUSB0", "/dev/ttyUSB0"), ("/dev/ttyACM1", "/dev/ttyACM1"), ("/dev/tty.usbmodem14101", "/dev/tty.usbmodem14101"), ("/dev/cu.SLAB_USBtoUART", "/dev/cu.SLAB_USBtoUART")])
def test_names_of_ports(name, want):
    assert ports.checked(name) == want


@pytest.mark.parametrize("name", ["", None, "COM0", "COM", "COM5 COM6", "socket://10.0.0.1:23", "rfc2217://host:1", "loop://", "spy://COM5", "hwgrep://USB", "192.168.1.5", "/dev/sda", "/etc/passwd", "/dev/ttyUSB0/../sda",
                                  "/dev/tty.x/../../etc/passwd", "\\\\.\\COM5", "\\\\server\\pipe\\x", "C:\\a.txt", "NUL", "PRN", "COM5:", 5, ["COM5"]])
def test_everything_else_is_refused(name):
    with pytest.raises(BenchError) as e:
        ports.checked(name)
    assert e.value.code == "BAD_PORT" and e.value.field == "port"


class FakeSerial:
    opened: list = []
    fail: str = ""

    def __init__(self):
        self.dtr = self.rts = True
        self.out_waiting, self.in_waiting, self.cts, self.dsr, self.cd, self.ri = 7, 0, True, False, False, False

    def open(self):
        if self.fail:
            raise sys.modules["serial"].SerialException(self.fail)
        self.opened.append(self)

    def reset_input_buffer(self):
        self.cleared = True

    def close(self):
        self.closed = True


@pytest.fixture
def fake(monkeypatch):
    m = types.ModuleType("serial")
    m.Serial, m.SerialException, m.SerialTimeoutException = FakeSerial, type("SerialException", (OSError,), {}), type("SerialTimeoutException", (OSError,), {})
    m.PARITY_NONE, m.PARITY_EVEN, m.PARITY_ODD, m.STOPBITS_ONE, m.STOPBITS_TWO = "N", "E", "O", 1, 2
    monkeypatch.setitem(sys.modules, "serial", m)
    FakeSerial.opened, FakeSerial.fail = [], ""
    return m


def test_the_settings_reach_the_port(fake):
    p = ports.SerialPort("com7", Serial(baud=57600, parity="even", stop_bits=2, reset=False))
    s, = FakeSerial.opened
    assert (s.port, s.baudrate, s.parity, s.stopbits, s.dtr, s.rts) == ("COM7", 57600, "E", 2, False, False) and s.cleared
    assert p.pins() == {"cts": True, "dsr": False, "cd": False, "ri": False} and p.left() == 7
    p.close()
    assert s.closed
    ports.SerialPort("COM7", Serial())
    assert FakeSerial.opened[1].dtr and FakeSerial.opened[1].rts and FakeSerial.opened[1].baudrate == 115200


@pytest.mark.parametrize("words,fix", [("could not open port 'COM7': PermissionError(13, 'Access is denied.', None, 5)", "close the other program"), ("could not open port 'COM7': FileNotFoundError(2, ...)", "plug the board in"),
                                       ("Cannot configure port", "port's settings")])
def test_a_port_that_does_not_open(fake, words, fix):
    FakeSerial.fail = words
    with pytest.raises(BenchError) as e:
        ports.SerialPort("COM7", Serial())
    assert e.value.code == "PORT_NOT_OPEN" and fix in e.value.fix and e.value.why == words


def test_a_port_that_stops(fake):
    p = ports.SerialPort("COM7", Serial())
    s = FakeSerial.opened[0]

    def stuck(_):
        raise fake.SerialTimeoutException()

    def gone(*_):
        raise fake.SerialException("device reports readiness to read but returned no data")
    s.write, s.read = stuck, gone
    with pytest.raises(BenchError) as e:
        p.write(b"x")
    assert e.value.code == "PORT_STUCK"
    with pytest.raises(BenchError) as e:
        p.read()
    assert e.value.code == "PORT_LOST"


def test_the_list_of_ports(monkeypatch, fake):
    q = lambda d, words="n/a", maker=None, vid=None, pid=None: types.SimpleNamespace(device=d, description=words, manufacturer=maker, vid=vid, pid=pid)  # noqa: E731
    tools, lp = types.ModuleType("serial.tools"), types.ModuleType("serial.tools.list_ports")
    lp.comports = lambda: [q("COM10", "USB Serial Device (COM10)", "Microsoft", 0x2341, 0x43), q("COM2"), q("LPT1"), q("/dev/ttyS0")]
    tools.list_ports = lp
    monkeypatch.setitem(sys.modules, "serial.tools", tools)
    monkeypatch.setitem(sys.modules, "serial.tools.list_ports", lp)
    got = ports.listed()
    assert [p["name"] for p in got] == ["/dev/ttyS0", "COM2", "COM10"]
    assert got[2] == {"name": "COM10", "description": "USB Serial Device", "maker": "Microsoft", "usb": "2341:0043"} and got[1]["usb"] == got[1]["description"] == ""


def test_bits_on_the_line():
    assert ports.bits_per_byte(Serial()) == 10 and ports.bits_per_byte(Serial(parity="odd", stop_bits=2)) == 12
    assert inputs().serial.baud == 115200


def test_no_way_to_a_network():
    files = [*sorted((ROOT / "engine" / "rocketstudio" / "bench").glob("*.py")), ROOT / "engine" / "rocketstudio" / "api" / "t30a.py"]
    assert len(files) == 11
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        asked = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not {a.split(".")[0] for a in asked} & {"socket", "ssl", "http", "urllib", "requests", "asyncio", "multiprocessing"}, f.name
        assert not any(isinstance(n, (ast.Attribute, ast.Name)) and getattr(n, "attr", getattr(n, "id", "")) in ("serial_for_url", "protocol_handler_packages") for n in ast.walk(tree)), f.name
