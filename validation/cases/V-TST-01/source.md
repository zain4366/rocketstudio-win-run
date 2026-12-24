# V-TST-01

Citation: Tripoli Motor Testing (TMT, Tripoli Rocketry Association), static test-stand data of the Hypertek 440CC125J-J250 hybrid
motor (54 mm, nitrous oxide oxidizer, certified by TRA), 2001 and 1998 firings, as converted to RASP files and published by
ThrustCurve.org (J. Coker): motor page www.thrustcurve.org/motors/Hypertek/440CC125J-J250 and data files
thrustcurve.org/simfiles/5f4294d20002e900000000d5 (2001) and thrustcurve.org/simfiles/5f4294d20002e900000000e7 (1998), both
listed as certification data, uploaded 2006-05-30; retrieved 2026-11-27.

Table or figure: the two data files' time-thrust tables (26 points each, s and N) and their header lines (propellant and total
mass, length); the motor page's certified totals (total impulse 744.5 N s, average thrust 250.0 N, burn time 3.0 s, maximum
thrust 357.1 N, propellant 405 g, total 1292 g, 54 x 614 mm, Isp 188 s). The page carries the note "These values are calculated;
not reported in the certification document" without saying which values it applies to.

How the numbers were read: the files are plain text; every time-thrust pair in case.yaml is typed from that text as printed (3
decimals), nothing derived, nothing resampled. The totals are typed from the motor page as printed. No file of the source is stored
in the repository; case.yaml holds our transcription only. Not a digitised figure (no read error).

Why the case is marked doubtful (FR-T20-01, ADR-020):
1. The published totals are the certification values of the motor type, not the totals of either firing: the 1998 firing's own
   curve integrates far below them (ThrustCurve's own page shows -12 % on total impulse for that file), so the certified numbers
   cannot be per-firing totals, and the certifier's averaging and burn-time definition are not stated.
2. The certified maximum thrust (357.1 N) matches the 1998 firing's peak (357.6 N) while the 2001 firing peaks at 453 N.
3. The files are a converter's decimation of the stand data (one point every 0.13 s); the raw stand record is not published.
4. Thrust only: no chamber pressure, tank pressure or mass flow, so c*, Cf, Cd and O/F cannot be checked against this source.
Before our reducer ran, the page's comparison of the 2001 file with the certified values (-2 % total impulse, -3 % average thrust,
+1 % burn time, computed by ThrustCurve) was seen while reading the source; it is recorded here so the reader knows it.

Tolerance (written in "T20: checks" before our reducer ran on these points): total impulse <= 2 %, average thrust <= 3 %, burn
time <= max(3 %, one sample interval), Isp from the published propellant mass <= 2 %, motor class letter equal. Firing A (2001)
is the primary firing. verify_T20 R1 uses this case only once its reference_status is "accepted" (owner's decision on FR-T20-01).

Decision on FR-T20-01 (2026-12-04, owner delegated): C. No same-firing source could be read in the cloud workspace (searches in
ADR-020), so this case stays "doubtful" and verify_T20 R1 is the known failure FR-T20-01 until a source whose time history and
totals are of the same firing replaces it. The certified totals above are never accepted as a firing's own (option B ruled out).
