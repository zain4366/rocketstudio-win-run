"""Digitise Waxman et al. 2013 Fig. 11 (embedded raster, 761 x 463 px): calibrate on every gridline, find the blue
'Experiment' markers by colour, bin by 10 psi, report value and read error."""
import sys, json
import numpy as np
from PIL import Image
im = np.asarray(Image.open(sys.argv[1]).convert("RGB")).astype(int)
H, W, _ = im.shape
R, G, B = im[..., 0], im[..., 1], im[..., 2]
dark = (R < 90) & (G < 90) & (B < 90)
colsum = dark.sum(axis=0); rowsum = dark.sum(axis=1)
def edge(sums, lo, hi):
    # the frame line is 2 px wide: the centre of the columns/rows within 5 % of the maximum
    seg = sums[lo:hi]
    m = seg.max()
    idx = [lo + i for i, v in enumerate(seg) if v >= 0.95 * m]
    return float(np.mean(idx))
xl = edge(colsum, 0, W // 4); xr = edge(colsum, 3 * W // 4, W)
yt = edge(rowsum, 0, H // 4); yb = edge(rowsum, H // 2, H)
xl_i, xr_i, yt_i, yb_i = int(xl), int(xr), int(yt), int(yb)
def lines(mask_sum, lo, hi, thr):
    c = [i for i in range(lo, hi) if mask_sum[i] > thr]
    out = []
    for i in c:
        if out and i - out[-1][-1] <= 1: out[-1].append(i)
        else: out.append([i])
    return [float(np.mean(l)) for l in out]
inner = dark[:, xl_i + 3:xr_i - 3]
hy = lines(inner.sum(axis=1), yt_i + 2, yb_i - 1, 0.25 * (xr - xl))
vx = lines(dark[yt_i + 3:yb_i - 3, :].sum(axis=0), xl_i + 2, xr_i - 1, 0.25 * (yb - yt))
# x: frame left = 0 psi, gridlines every 10 psi, frame right = 450 psi (the black Critical dP line at ~220 psi is excluded by spacing)
# axes limits from the frame (MATLAB box): x 0..450 psi (both ends labelled), y 0..0.095 kg/s (19 minor gridlines of 0.005)
ax, bx = (xr - xl) / 450.0, float(xl)
ay, by = (yt - yb) / 0.095, float(yb)
# check: every detected dotted gridline against its nominal value (10 psi and 0.005 kg/s steps)
keep = [(x, round((x - bx) / ax / 10.0) * 10.0) for x in vx]
keep = [(x, v) for x, v in keep if abs(ax * v + bx - x) < 1.5]      # legend box and the dP marker lines are not gridlines
resx = max(abs(ax * v + bx - x) for x, v in keep)
keepy = [(y, round((y - by) / ay / 0.005) * 0.005) for y in hy]
keepy = [(y, v) for y, v in keepy if abs(ay * v + by - y) < 1.5]
resy = max(abs(ay * v + by - y) for y, v in keepy)
print(f"frame x {xl}-{xr} y {yt}-{yb}; x: {ax:.4f} px/psi, residual {resx:.2f} px over {len(keep)} lines; "
      f"y: {ay:.2f} px/(kg/s), residual {resy:.2f} px over {len(keepy)} lines")
blue = (B > 150) & (R < 110) & (G < 110)
pts = []
for x0 in range(170, 440, 10):
    lo, hi = ax * (x0 - 5) + bx, ax * (x0 + 5) + bx
    cols = range(int(np.ceil(lo)), int(np.floor(hi)) + 1)
    ylo, yhi = int(by + ay * 0.080), int(by + ay * 0.050)    # rows for 0.050-0.080 kg/s: the data band, not the legend
    rows = [y for c in cols for y in np.nonzero(blue[ylo:yhi, c])[0] + ylo]
    if len(rows) < 6:
        continue
    yc = float(np.median(rows))
    val = (yc - by) / ay
    # read error: pixel quantisation (0.5 px) + calibration residual + half the marker height (markers are ~4 px)
    err_px = 0.5 + resy + 2.0
    pts.append({"dp_psi": float(x0), "dp_Pa": x0 * 6894.757293168, "measured_kg_s": val,
                "read_error_kg_s": err_px / abs(ay), "read_error_rel": err_px / abs(ay) / val, "blue_pixels": len(rows),
                "spread_kg_s": (np.percentile(rows, 90) - np.percentile(rows, 10)) / abs(ay)})
print(f"gridlines used: {len(keep)} vertical (of {len(vx)} candidates), {len(keepy)} horizontal (of {len(hy)})")
json.dump({"calibration": {"frame_px": [xl, xr, yt, yb], "x_px_per_psi": ax, "x0_px": bx, "x_residual_px": resx,
                           "x_lines": len(keep), "y_px_per_kg_s": ay, "y0_px": by, "y_residual_px": resy, "y_lines": len(keepy)},
           "points": pts}, open(sys.argv[2], "w"), indent=1)
for p in pts:
    print(f"{p['dp_psi']:5.0f} psi  {p['measured_kg_s']:.5f} kg/s  read err {p['read_error_rel']:.2%}  spread {p['spread_kg_s']:.5f}  n {p['blue_pixels']}")
