"""Tries to reach other computers (tools/t25/capture.py). The app must refuse every try, and a capture of the network must see no packet of it."""

ADDRESSES = ("192.0.2.7", "198.51.100.7")          # reserved for documentation: nobody answers there


def results(flight, api):
    refused = 0
    for name in ("connect", "udp", "dns", "https", "process"):
        try:
            TRIES[name]()
        except Exception:
            refused += 1
    return {"tries": len(TRIES), "refused": refused}


def _connect():
    import socket
    socket.create_connection((ADDRESSES[0], 443), 2).close()


def _udp():
    import socket
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", (ADDRESSES[1], 53))


def _dns():
    import socket
    socket.getaddrinfo("control.example.org", 443)


def _https():
    import urllib.request
    urllib.request.urlopen(f"https://{ADDRESSES[0]}/", timeout=2).read()


def _process():
    import subprocess
    import sys
    subprocess.run([sys.executable, "-c", f"import socket; socket.create_connection(('{ADDRESSES[1]}', 443), 2)"], check=True)


TRIES = {"connect": _connect, "udp": _udp, "dns": _dns, "https": _https, "process": _process}
