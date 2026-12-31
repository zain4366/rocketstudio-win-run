# Offline notes

The app computes everything on this computer. The user interface talks only to the app's own engine
service on 127.0.0.1, and that service and its engines open no connection off the machine. Online
features (motor curve and weather downloads, from T10) go through one module, are off by default and
run only from a Download button (ADR-003).

## Online data (T10, ADR-010)

Settings > Online data is a master switch, OFF on every new installation. While it is OFF the app sends
nothing and shows no Download button. When it is ON, still nothing is sent until you press a Download
button. There are two kinds: "Download ThrustCurve database" (Motor Library and Settings), and the weather and
terrain downloads for a place and a time (Flight page). Settings > Online data names the host of each. All go
through the app's one network module (`rocketstudio.net`). The first contacts only `www.thrustcurve.org`: metadata, one
search per impulse class, then the motor files 20 motors at a time, at least 1 s apart. Nothing about
you, your project or your computer is sent. Every request is written to `logs/net_log.jsonl` in the
app's data folder and summarised under "What was sent". The downloaded files stay on this computer with
each file's licence and source (`cache/thrustcurve/manifest.json`). The installer brings ThrustCurve.org's database
as it was on one day, with its written permission, so the motors are there without any download; your own download
replaces it.

Every release is checked with a packet and per-process network capture while the app tours itself
with Wi-Fi on (`tools/offline_check.ps1`, verify_T2 K5, verify_T6 O1).

## Plugins and AI agents (T25, ADR-025)

Python plugins and the server for AI agents are off on every new installation, and a settings file you import cannot switch them on.

- A plugin runs in a process of its own in which every connection, name look-up and new program is refused and noted in the result. This stops
  mistakes and simple misuse; it is not a wall against a file written to break out, so read a file before you trust it (`docs/plugins.md`).
- The agent server listens on 127.0.0.1 only and needs a key. It opens no connection of its own. What an AI program does with the answers it
  gets, for example sending them to its own service, is outside the app (`docs/agents.md`).

The network capture of T25 has both switched on, with a plugin that tries to reach other computers in five ways: no packet left the machine
(tools/t25/capture.py, verify_T25 O1).

## Flight Computer Bench (T30a, ADR-035)

- A test with a flight computer sends its readings to a serial or USB port of this computer and to nothing else. The bench opens no connection
  and listens on none. The parts of pySerial that open connections (`socket://`, `rfc2217://`) are left out of the installed program, and an
  address typed in the place of a port is refused.
- The loop-back runs inside the app.

## Named platform exceptions

| ID | What | Why it is not blocked | Decided |
|---|---|---|---|
| EX-01 | The Microsoft Edge WebView2 runtime's browser process, a shared Windows component that draws the app's window, may look up and connect to `substrate.office.com`. | Microsoft account housekeeping by WebView2 itself, outside its web engine's network stack, so the switches an app can set do not stop it every time (FR-T6-01; WebView2Feedback #5760). It carries no app data: the app's pages and engines make no request off the machine. Blocking it would need a private copy of WebView2 (+~180 MB, an admin install, and browser security updates owned by us). | 2026-11-10, owner (FR-T6-01 C, ADR-003 amendment 1) |
| EX-02 | The same WebView2 browser process may look up and connect to `odc.officeapps.live.com`. | Office/Microsoft account housekeeping by WebView2 itself, the same kind of traffic as EX-01 (seen once, 2026-11-14). It carries no app data. | 2026-11-15, owner (PLAN v1.1.2, ADR-003 amendment 2) |

The capture counts EX-01 and EX-02 events separately and reports them. Any other host, any other process,
or any connection to an address that the excepted lookup did not return fails the check.
To block it on your own machine, add an outbound Windows Firewall rule for msedgewebview2.exe; note
that this affects every app that uses WebView2 (Teams, Widgets, Outlook and others).

## Release checks

Each release's capture of the shipped app touring itself with Wi-Fi on (tools/offline_check.ps1), newest first.

- v0.5.0 (T18, 2026-12-25): WebView2 runtime 158.0.4370.61; tour of every page with an example solved and a PDF exported; 0 app network events and 0 DNS queries outside EX-01/EX-02, 3630 loopback events; PASS (results/T18/logs/offline/offline_check_app.json).
- v0.1.0 (T18, 2026-11-29): WebView2 runtime 158.0.4370.45; tour of every page with an example solved and a PDF exported; 0 app network events and 0 DNS queries outside EX-01/EX-02, 3039 loopback events; PASS (results/T18/logs/offline/offline_check_app.json).
