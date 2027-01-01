"""The far end of a serial line, in a process of its own (verify_T30a J2): keeps every byte with the moment it came, and answers on request.

`python tools/t30a/board.py pty` makes a pseudo-terminal pair (Linux) and prints its other end's name; `python tools/t30a/board.py COM21` opens one end of a virtual pair (com0com).
Prints `READY <name>` first. Commands on its input, one per line: `say <text>` sends a line, `pin on|off` switches RTS (the other end's CTS), `stop` ends it: it prints one JSON line
{"chunks": [[moment, bytes so far], ...], "data": base64}. The moments are time.perf_counter's, which all processes of one computer share."""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time


def main(where: str) -> int:
    port = None
    if where == "pty":
        import pty
        import tty
        fd, other = pty.openpty()
        tty.setraw(fd)
        tty.setraw(other)
        name = os.ttyname(other)
        read, write = (lambda: os.read(fd, 65536)), (lambda b: os.write(fd, b))
    else:
        import serial
        port = serial.Serial(where, 115200, timeout=0.02, write_timeout=5)
        port.rts = False
        name = where
        read, write = (lambda: port.read(max(1, port.in_waiting))), port.write
    data, chunks, stop = bytearray(), [], threading.Event()

    def listen() -> None:
        while not stop.is_set():
            try:
                b = read()
            except OSError:
                return
            if b:
                data.extend(b)
                chunks.append([time.perf_counter(), len(data)])
    t = threading.Thread(target=listen, daemon=True)
    t.start()
    print(f"READY {name}", flush=True)
    for line in sys.stdin:
        word, _, rest = line.rstrip("\r\n").partition(" ")
        if word == "say":
            write(rest.encode() + b"\n")
        elif word == "pin" and port is not None:
            port.rts = rest == "on"
        elif word == "stop":
            break
    stop.set()
    t.join(0.5)
    print(json.dumps({"chunks": chunks, "data": base64.b64encode(bytes(data)).decode()}), flush=True)
    return 0


if __name__ == "__main__":
    code = main(sys.argv[1])
    sys.stdout.flush()
    os._exit(code)                                                     # a read on a pseudo-terminal cannot be ended
