# Offline notes

The app computes everything on this computer. The user interface talks only to the app's own engine
service on 127.0.0.1, and that service and its engines open no connection off the machine. Online
features (motor curve and weather downloads, from T10) go through one module, are off by default and
run only from a Download button (ADR-003).

## Online data (T10, ADR-010)

Settings > Online data is a master switch, OFF on every new installation. While it is OFF the app sends
nothing and shows no Download button. When it is ON, still nothing is sent until you press a Download
button; today there is one, "Download ThrustCurve database" (Motor Library and Settings), which contacts
only `www.thrustcurve.org` through the app's one network module (`rocketstudio.net`): metadata, one
search per impulse class, then the motor files 20 motors at a time, at least 1 s apart. Nothing about
you, your project or your computer is sent. Every request is written to `logs/net_log.jsonl` in the
app's data folder and summarised under "What was sent". The downloaded files stay on this computer with
each file's licence and source (`cache/thrustcurve/manifest.json`); they are never bundled with the app.

Every release is checked with a packet and per-process network capture while the app tours itself
with Wi-Fi on (`tools/offline_check.ps1`, verify_T2 K5, verify_T6 O1).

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

- v0.1.0 (T18, 2026-12-24): WebView2 runtime 158.0.4370.61; tour of every page with an example solved and a PDF exported; 0 app network events and 0 DNS queries outside EX-01/EX-02, 2218 loopback events; PASS (results/T18/logs/offline/offline_check_app.json, GitHub Windows machine).
