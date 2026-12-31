"""The two things a test can talk to: a serial port of this computer, or a loop inside this process.

A serial port is opened with pySerial's `Serial` class and nothing else of that package: its `serial_for_url` also opens network connections, so it is never called, and a name must look like a
port's name (`checked`)."""

from __future__ import annotations

import queue
import re
import threading
import time
from typing import Any

from .settings import PINS, Serial
from .trace import BenchError

# Windows: COM5, CNCA0 (a virtual pair); Linux and macOS: the serial devices' own names. No addresses, no other files.
NAME = re.compile(r"(COM[1-9]\d{0,2}|CNC[AB]\d{1,2}|/dev/(tty(S|USB|ACM|AMA|XRUSB|THS)\d{1,3}|(tty|cu)\.[A-Za-z0-9][A-Za-z0-9._-]{0,80}|rfcomm\d{1,2}|pts/\d{1,5}))")
READ = 0.05


def checked(name: Any) -> str:
    n = str(name or "").strip()
    n = n.upper() if re.fullmatch(r"(?i)(com|cnc[ab])\d+", n) else n
    if not NAME.fullmatch(n) or ".." in n:
        raise BenchError("BAD_PORT", "that is not the name of a serial port" if n else "choose the port that the flight computer is on", "a port is called COM5 on Windows, or /dev/ttyUSB0, /dev/ttyACM0 on Linux" if n else "",
                         "choose one from the list, or type its name", "port")
    return n


def listed() -> list[dict]:
    """The serial ports of this computer: [{name, description, maker, usb}] in the order of their names."""
    from serial.tools import list_ports
    out = []
    for p in list_ports.comports():
        if NAME.fullmatch(str(p.device)):
            words = str(p.description or "")
            words = "" if words in ("n/a", p.device) else re.sub(r"\s*\(" + re.escape(str(p.device)) + r"\)$", "", words)
            out.append({"name": p.device, "description": words[:80], "maker": str(p.manufacturer or "")[:60], "usb": f"{p.vid:04X}:{p.pid:04X}" if p.vid is not None and p.pid is not None else ""})
    return sorted(out, key=lambda x: [int(q) if q.isdigit() else q for q in re.split(r"(\d+)", x["name"])])


def bits_per_byte(cfg: Serial) -> float:
    return 1 + 8 + (cfg.parity != "none") + cfg.stop_bits


class SerialPort:
    """An open serial port."""

    def __init__(self, name: str, cfg: Serial):
        import serial
        name = checked(name)
        self.name, self._pins = name, True
        p = self.port = serial.Serial()
        p.port, p.baudrate, p.timeout, p.write_timeout = name, cfg.baud, READ, 5.0
        p.parity = {"none": serial.PARITY_NONE, "even": serial.PARITY_EVEN, "odd": serial.PARITY_ODD}[cfg.parity]
        p.stopbits = {1: serial.STOPBITS_ONE, 2: serial.STOPBITS_TWO}[cfg.stop_bits]
        if not cfg.reset:
            p.dtr = p.rts = False
        try:
            p.open()
        except (serial.SerialException, OSError, ValueError) as exc:
            words = str(exc)
            busy = "Permission" in words or "Access" in words or "busy" in words or "exclusively" in words
            there = not ("FileNotFound" in words or "No such file" in words)
            raise BenchError("PORT_NOT_OPEN", f"{name} could not be opened", words[:200],
                             "close the other program that uses it (a serial monitor, the board's own tool)" if busy else "plug the board in and look at the list of ports again" if not there else "look at the port's settings",
                             "port") from None
        try:
            p.reset_input_buffer()
        except (serial.SerialException, OSError):
            pass

    def write(self, data: bytes) -> None:
        import serial
        try:
            self.port.write(data)
        except serial.SerialTimeoutException:
            raise BenchError("PORT_STUCK", f"{self.name} takes no more data", "nothing left the port for five seconds: the board may hold the line, or it is gone", "look at the cable and at the baud rate", "port") from None
        except (serial.SerialException, OSError) as exc:
            raise BenchError("PORT_LOST", f"{self.name} went away during the test", str(exc)[:200], "look at the cable, then start again", "port") from None

    def read(self) -> bytes:
        """What has arrived, waiting a moment for the first byte."""
        import serial
        try:
            return self.port.read(max(1, self.port.in_waiting))
        except (serial.SerialException, OSError, TypeError) as exc:
            raise BenchError("PORT_LOST", f"{self.name} went away during the test", str(exc)[:200], "look at the cable, then start again", "port") from None

    def pins(self) -> dict[str, bool] | None:
        """The four input pins; None where the port has none."""
        if self._pins:
            try:
                return {k: bool(getattr(self.port, k)) for k in PINS}
            except (OSError, ValueError):
                self._pins = False
        return None

    def left(self) -> int:
        """Bytes still waiting to go out."""
        try:
            return int(self.port.out_waiting)
        except (OSError, AttributeError, ValueError):
            return 0

    def close(self) -> None:
        try:
            self.port.close()
        except Exception:  # noqa: BLE001 - a port that is gone cannot be closed
            pass


class LoopPort:
    """A pair of ends in this process. What is written goes to `player.receive(data, now)` on a thread of its own, as a computer at the other end of a cable would get it."""

    name = "loop-back"

    def __init__(self, player: Any):
        self._to, self._from = queue.SimpleQueue(), queue.SimpleQueue()
        self._state = dict.fromkeys(PINS, False)
        self.error: BaseException | None = None
        self.player = player
        player.port = self
        player.begin()
        self._thread = threading.Thread(target=self._run, name="bench-player", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            while (data := self._to.get()) is not None:
                self.player.receive(data, time.perf_counter())
        except BaseException as exc:  # noqa: BLE001 - said by the runner
            self.error = exc

    # what the player does
    def send(self, data: bytes) -> None:
        self._from.put(data)

    def set_pin(self, pin: str, on: bool) -> None:
        self._state[pin] = on

    # what the runner does
    def write(self, data: bytes) -> None:
        if self.error is not None:
            raise self.error
        self._to.put(data)

    def read(self) -> bytes:
        try:
            out = [self._from.get(timeout=READ)]
        except queue.Empty:
            return b""
        while True:
            try:
                out.append(self._from.get_nowait())
            except queue.Empty:
                return b"".join(out)

    def pins(self) -> dict[str, bool]:
        return dict(self._state)

    def left(self) -> int:
        return 0

    def close(self) -> None:
        self._to.put(None)
        self._thread.join(2.0)
