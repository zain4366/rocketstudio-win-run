"""Digitise Fernandez 2009 Fig. 4.2.1a (vector PDF) 'AIAA 2005-3549 TANK' series: green polyline points in page coordinates,
axes from the drawn gridlines (y: 11 lines, 0 to 5.0e6 Pa) and the plot-area ends (x: 0 to 6 s)."""
import sys, json
import numpy as np
segs = json.load(open(sys.argv[1]))
grid = [s for s in segs if s["c"].startswith("gray") and s["p"][0][1] > 400]
hl = sorted({round(s["p"][0][1], 3) for s in grid if abs(s["p"][0][1] - s["p"][-1][1]) < 1e-6})
x0 = min(min(p[0] for p in s["p"]) for s in grid); x1 = max(max(p[0] for p in s["p"]) for s in grid)
vals = [i * 0.5e6 for i in range(len(hl))]
ay, by = np.polyfit(vals, hl, 1)
res = max(abs(ay * v + by - y) for v, y in zip(vals, hl))
ax = (x1 - x0) / 6.0
print(f"x: {x0}..{x1} pt = 0..6 s ({ax:.4f} pt/s); y: {len(hl)} gridlines, {ay * 1e6:.4f} pt/MPa, max residual {res:.3f} pt "
      f"= {res / ay / 1e3:.2f} kPa")
pts = []
for s in segs:
    if s["c"] == "0 1 0" and s["p"][0][1] > 400:
        for x, y in s["p"]:
            if x0 - 0.01 <= x <= x1 + 0.01:
                pts.append(((x - x0) / ax, (y - by) / ay))
pts = sorted(set(pts))
t = np.array([p[0] for p in pts]); p = np.array([p[1] for p in pts])
print(f"{len(pts)} vertices, t {t.min():.3f}..{t.max():.3f} s, p {p.min() / 1e6:.3f}..{p.max() / 1e6:.3f} MPa")
out = []
for tc in np.arange(0.0, 6.0001, 0.25):
    w = (t >= tc - 0.125) & (t <= tc + 0.125)
    if w.sum() < 3:
        continue
    out.append({"t_s": round(float(tc), 3), "p_Pa": float(np.median(p[w])), "n": int(w.sum()),
                "p10_Pa": float(np.percentile(p[w], 10)), "p90_Pa": float(np.percentile(p[w], 90))})
# knee (liquid run-out): two straight lines fitted to the 0.05 s window medians between 3.5 and 6 s, breakpoint by least squares
tm = np.arange(3.5, 5.95, 0.05)
pm = np.array([np.median(p[(t >= a - 0.025) & (t < a + 0.025)]) for a in tm])
best = None
for k in range(4, len(tm) - 4):
    e = 0.0
    for sl in (slice(0, k + 1), slice(k, None)):
        c = np.polyfit(tm[sl], pm[sl], 1)
        e += float(((np.polyval(c, tm[sl]) - pm[sl]) ** 2).sum())
    if best is None or e < best[0]:
        best = (e, k)
kb = best[1]
c1 = np.polyfit(tm[:kb + 1], pm[:kb + 1], 1); c2 = np.polyfit(tm[kb:], pm[kb:], 1)
t_knee = float((c2[1] - c1[1]) / (c1[0] - c2[0]))
# sensitivity of the knee to the fit window (start 3.0-4.0 s, end 5.6-5.95 s)
ks = []
for a0 in (3.0, 3.5, 4.0):
    for a1 in (5.6, 5.8, 5.95):
        tt = np.arange(a0, a1, 0.05)
        pp = np.array([np.median(p[(t >= a - 0.025) & (t < a + 0.025)]) for a in tt])
        bb = None
        for k in range(4, len(tt) - 4):
            e = sum(float(((np.polyval(np.polyfit(tt[sl], pp[sl], 1), tt[sl]) - pp[sl]) ** 2).sum())
                    for sl in (slice(0, k + 1), slice(k, None)))
            if bb is None or e < bb[0]:
                bb = (e, k)
        k = bb[1]
        d1 = np.polyfit(tt[:k + 1], pp[:k + 1], 1); d2 = np.polyfit(tt[k:], pp[k:], 1)
        ks.append(float((d2[1] - d1[1]) / (d1[0] - d2[0])))
print(f"knee {t_knee:.3f} s; over 9 fit windows {min(ks):.3f}..{max(ks):.3f} s")
json.dump({"calibration": {"x_pt": [x0, x1], "x_pt_per_s": ax, "y_gridlines_pt": hl, "y_pt_per_Pa": ay, "y0_pt": by,
                           "y_residual_pt": res, "y_residual_Pa": res / ay},
           "vertices": len(pts), "points": out, "knee_s": t_knee, "knee_windows_s": ks}, open(sys.argv[2], "w"), indent=1)
for o in out:
    print(f"t {o['t_s']:5.2f}  p {o['p_Pa'] / 1e6:.4f} MPa  (10-90 %: {o['p10_Pa'] / 1e6:.3f}-{o['p90_Pa'] / 1e6:.3f}, n {o['n']})")
