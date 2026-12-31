"""T25's network capture (verify_T25 O1; ADR-003): the app solves an example, flies with a plugin that tries to reach other computers, has the
agent server on and shows every page (app/ui/shell/js/tour.js t25Tour), and no packet may leave the machine.

Linux (the cloud): the sidecar and Chromium run in a network namespace of their own. Its only way out is a TUN device whose other end is this
program, so every packet that leaves is read here, whichever process sent it; there is nothing else in the namespace, and nothing goes on from
here. A control before and after the tour sends UDP, TCP and DNS to outside addresses and must be seen. Needs root and /dev/net/tun.
Windows: tools/offline_check.ps1 -Task T25 -Tour tools/t25/tour_T25.ps1 (the installed app; ETW and pktmon; needs an elevated PowerShell).

Usage: python tools/run_T25.py capture                 -> results/T25/capture.json
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = Path(__file__).resolve().parent / "plugin_outside.py"
CONTROL = ("import socket\nsocket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('192.0.2.1', 9))\ns = socket.socket()\ns.settimeout(1)\n"
           "try:\n    s.connect(('192.0.2.1', 80))\nexcept OSError:\n    pass\ntry:\n    socket.getaddrinfo('control.example.org', 80)\nexcept OSError:\n    pass\n")


def of_tour(report: dict) -> dict:
    """What the tour itself reports, for capture.json."""
    report = report.get("tour") or report                                     # the sidecar puts its own facts around it
    return {"pages": len(report.get("pages") or []), "seconds": round(report.get("duration_s") or 0), "plugin_refused": report.get("refused") or [], "plugin_tried_to_connect": "connect" in " ".join(report.get("refused") or []),
            "mcp_server_on": report.get("agent_on") is True, "bench": report.get("bench"), "reports_written": report.get("html") is True and report.get("review") is True, "tour_errors": report.get("errors") or [], "external_requests_of_the_page": report.get("external") or []}


# --------------------------------------------------------------------------------- Linux

def _netlink(kind: int, flags: int, payload: bytes) -> None:
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 0) as s:
        s.bind((0, 0))
        s.send(struct.pack("=LHHLL", 16 + len(payload), kind, flags | 0x5, 1, 0) + payload)       # NLM_F_REQUEST | NLM_F_ACK
        r = s.recv(65535)
    err = struct.unpack("=i", r[16:20])[0]
    if err:
        raise OSError(-err, os.strerror(-err))


def _attr(kind: int, data: bytes) -> bytes:
    return struct.pack("=HH", 4 + len(data), kind) + data + b"\0" * (-len(data) % 4)


def _up(name: str) -> int:
    """The interface up, without multicast (the kernel's own router and group messages are no packets of the app)."""
    i = socket.if_nametoindex(name)
    _netlink(16, 0, struct.pack("=BxHiII", 0, 0, i, 0x1, 0x1 | (0x1000 if name != "lo" else 0)))   # RTM_NEWLINK: IFF_UP, no IFF_MULTICAST
    return i


def _way_out() -> tuple[int, list[str]]:
    """lo and a TUN device up; the default routes of IPv4 and IPv6 go to the device. (its file, the families that have a route)"""
    import fcntl
    fd = os.open("/dev/net/tun", os.O_RDWR)
    fcntl.ioctl(fd, 0x400454CA, struct.pack("16sH22x", b"out0", 0x0001 | 0x1000))                  # TUNSETIFF: IFF_TUN | IFF_NO_PI
    _up("lo")
    i, have = _up("out0"), []
    for fam, addr, bits in ((socket.AF_INET, "10.99.0.2", 24), (socket.AF_INET6, "fd99::2", 64)):
        try:
            a = socket.inet_pton(fam, addr)
            _netlink(20, 0x600, struct.pack("=BBBBi", fam, bits, 0x02 if fam == socket.AF_INET6 else 0, 0, i) + _attr(2, a) + _attr(1, a))        # RTM_NEWADDR (no address check for IPv6)
            _netlink(24, 0x600, struct.pack("=BBBBBBBBI", fam, 0, 0, 0, 254, 4, 0, 1, 0) + _attr(4, struct.pack("=i", i)))                         # RTM_NEWROUTE: 0/0 dev out0
            have.append("IPv4" if fam == socket.AF_INET else "IPv6")
        except OSError as exc:
            print(f"no {'IPv4' if fam == socket.AF_INET else 'IPv6'} on this machine: {exc}")
    return fd, have


def _read(p: bytes) -> dict:
    """What a packet is: {version, protocol, to, port}."""
    v = p[0] >> 4
    if v == 4 and len(p) >= 20:
        proto, to, rest = p[9], socket.inet_ntop(socket.AF_INET, p[16:20]), p[(p[0] & 15) * 4:]
    elif v == 6 and len(p) >= 40:
        proto, to, rest = p[6], socket.inet_ntop(socket.AF_INET6, p[24:40]), p[40:]
    else:
        return {"version": v, "bytes": len(p)}
    return {"version": v, "protocol": {6: "TCP", 17: "UDP", 1: "ICMP", 58: "ICMPv6"}.get(proto, proto), "to": to, "port": struct.unpack("!H", rest[2:4])[0] if proto in (6, 17) and len(rest) >= 4 else None}


def _loopback_packets() -> int:
    for line in Path("/proc/net/dev").read_text().splitlines():
        if line.strip().startswith("lo:"):
            return int(line.split(":")[1].split()[1])
    return 0


def inside(out: Path) -> int:
    """In the namespace: the way out, the control, the app with its tour, the control again."""
    fd, families = _way_out()
    seen: list[dict] = []
    threading.Thread(target=lambda: [seen.append({"t": time.monotonic(), **_read(os.read(fd, 65535))}) for _ in iter(int, 1)], daemon=True).start()
    env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}      # a proxy on this computer would hide where a request was going

    def control() -> list[dict]:
        n = len(seen)
        subprocess.run([sys.executable, "-c", CONTROL], env=env, check=True, timeout=60)
        time.sleep(0.5)
        return [{k: v for k, v in p.items() if k != "t"} for p in seen[n:]]
    first = control()
    with tempfile.TemporaryDirectory() as tmp:
        user, report = Path(tmp) / "user", Path(tmp) / "tour.json"
        (user / "plugins").mkdir(parents=True)
        shutil.copy(PLUGIN, user / "plugins" / PLUGIN.name)
        env.update(ROCKETSTUDIO_TOKEN="capture", ROCKETSTUDIO_USER_DATA=str(user), ROCKETSTUDIO_TOUR=str(report), ROCKETSTUDIO_TOUR_KIND="t25", PYTHONPATH=str(ROOT / "engine"))
        n0, lo0, log = len(seen), _loopback_packets(), open(out / "sidecar.log", "wb")
        app = subprocess.Popen([sys.executable, "-m", "rocketstudio.api"], env=env, cwd=ROOT / "engine", stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        try:
            port, end = None, time.time() + 60
            while port is None and time.time() < end:
                time.sleep(0.2)
                for line in (out / "sidecar.log").read_text(errors="replace").splitlines():
                    if line.startswith("ROCKETSTUDIO_READY "):
                        port = json.loads(line.split(" ", 1)[1])["port"]
            page = subprocess.run(["node", str(Path(__file__).with_name("open_page.cjs")), f"http://127.0.0.1:{port}/auth?token=capture", str(report)], env=env, capture_output=True, text=True, timeout=1000)
        finally:
            os.killpg(app.pid, signal.SIGTERM)
            app.wait(30)
            log.close()
        time.sleep(0.5)
        during, lo = seen[n0:], _loopback_packets() - lo0
        tour = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else {"errors": [f"no report: {page.stdout[-800:]} {page.stderr[-800:]}"]}
    last = control()
    want = {("UDP", "192.0.2.1"), ("TCP", "192.0.2.1")}
    ok = all(want <= {(p.get("protocol"), p.get("to")) for p in c} and any(p.get("port") == 53 for p in c) for c in (first, last))
    doc = {"method": f"network namespace; every packet of the default route ({' and '.join(families)}) read from a TUN device", "control_packet_seen": ok, "control": first[:6], "packets_off_machine": len(during),
           "first": [{k: v for k, v in p.items() if k != "t"} for p in during[:5]], "packets_seen": lo + len(first) + len(last), "loopback_packets_of_the_app": lo, **of_tour(tour)}
    (out / "inside.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
    return 0


def linux(logs: Path) -> dict:
    r = subprocess.run(["unshare", "-n", sys.executable, str(Path(__file__).resolve()), str(logs)], capture_output=True, text=True, timeout=1500)
    f = logs / "inside.json"
    if r.returncode or not f.is_file():
        return {"error": f"the capture did not run: {(r.stdout + r.stderr)[-1500:]}"}
    print(r.stdout.strip()[-600:])
    return json.loads(f.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------------- Windows

def windows(logs: Path) -> dict:
    offline = ROOT / "results" / "T25" / "logs" / "offline"
    for f in ("offline_check_app.json", "tour_report.json"):
        (offline / f).unlink(missing_ok=True)
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "offline_check.ps1"), "-Task", "T25", "-Tour", "tools\\t25\\tour_T25.ps1"], cwd=ROOT, timeout=2400)
    try:
        c, tour = (json.loads((offline / f).read_text(encoding="utf-8-sig")) for f in ("offline_check_app.json", "tour_report.json"))
    except (OSError, ValueError) as exc:
        return {"error": f"offline_check.ps1 left no record: {exc}"}
    return {"method": c["method"] + "; the installed app", "control_packet_seen": c["etw_ok"] is True and c["app_events_loopback"] > 0 and c["packets_non_loopback"] > 0,
            "packets_off_machine": c["app_events_not_excepted"] + c["app_dns_not_excepted"], "first": [*c["app_remote_addresses"][:3], *c["app_dns_names"][:3]], "packets_seen": c["app_events_loopback"],
            "named_exceptions": c["exceptions_applied"], **of_tour(tour)}


def main(argv: list[str], source: str, save, code_hash: str) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        doc = windows(Path(tmp)) if os.name == "nt" else linux(Path(tmp))
        for f in Path(tmp).glob("sidecar.log"):
            (ROOT / "results" / "T25" / "logs").mkdir(parents=True, exist_ok=True)
            shutil.copy(f, ROOT / "results" / "T25" / "logs" / "capture_sidecar.log")
    save("capture.json", {"source": source, "code_hash": code_hash, "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "platform": sys.platform, **doc})
    print(json.dumps({k: v for k, v in doc.items() if k not in ("control",)}, indent=1)[:2500])
    return 1 if doc.get("error") or doc.get("tour_errors") else 0


if __name__ == "__main__":
    sys.exit(inside(Path(sys.argv[1])))
