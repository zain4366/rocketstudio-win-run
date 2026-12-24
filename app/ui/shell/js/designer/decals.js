// Decals of the 3-D view (T24, DES-08): words as a picture, and the part of a fin's outline a picture covers.

/** A canvas with `text` in `color`, drawn 128 px high with room for descenders; the caller scales it. */
export function textDecal(text, color) {
  const c = document.createElement("canvas"), g = c.getContext("2d"), font = `700 104px ${getComputedStyle(document.documentElement).getPropertyValue("--font-ui") || "sans-serif"}`;
  g.font = font;
  c.width = Math.min(4096, Math.max(16, Math.ceil(g.measureText(text).width) + 24));
  c.height = 128;
  g.font = font;
  g.fillStyle = color;
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText(text, c.width / 2, 68, c.width - 8);
  return c;
}

/** The outline cut to a convex polygon given counterclockwise or clockwise (Sutherland-Hodgman). */
export function cutOutline(outline, window4) {
  let area = 0;
  window4.forEach((p, i) => { const q = window4[(i + 1) % window4.length]; area += p[0] * q[1] - q[0] * p[1]; });
  const w = area > 0 ? window4 : [...window4].reverse();
  let out = outline.slice();
  for (let e = 0; e < w.length && out.length; e++) {
    const a = w[e], b = w[(e + 1) % w.length], inside = (p) => (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]);
    const next = [];
    out.forEach((p, i) => {
      const q = out[(i + 1) % out.length], s = inside(p), t = inside(q);
      if (s >= 0) next.push(p);
      if ((s > 0 && t < 0) || (s < 0 && t > 0)) { const k = s / (s - t); next.push([p[0] + k * (q[0] - p[0]), p[1] + k * (q[1] - p[1])]); }
    });
    out = next;
  }
  return out.filter((p, i) => { const q = out[(i + 1) % out.length]; return Math.hypot(p[0] - q[0], p[1] - q[1]) > 1e-9; });
}

/** Triangles (index triples, counterclockwise) of a simple polygon, by cutting ears. */
export function triangulate(poly) {
  const n = poly.length;
  if (n < 3) return [];
  let area = 0;
  poly.forEach((p, i) => { const q = poly[(i + 1) % n]; area += p[0] * q[1] - q[0] * p[1]; });
  const left = poly.map((_, i) => i);
  if (area < 0) left.reverse();
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const out = [];
  let guard = n * n;
  while (left.length > 3 && guard-- > 0) {
    let cut = false;
    for (let i = 0; i < left.length; i++) {
      const [a, b, c] = [left[(i + left.length - 1) % left.length], left[i], left[(i + 1) % left.length]], A = poly[a], B = poly[b], C = poly[c];
      if (cross(A, B, C) <= 0) { if (cross(A, B, C) === 0) { left.splice(i, 1); cut = true; break; } continue; }
      if (left.some((k) => k !== a && k !== b && k !== c && cross(A, B, poly[k]) >= 0 && cross(B, C, poly[k]) >= 0 && cross(C, A, poly[k]) >= 0)) continue;
      out.push([a, b, c]);
      left.splice(i, 1);
      cut = true;
      break;
    }
    if (!cut) break;                                             // a polygon that touches itself: what was cut so far
  }
  if (left.length === 3) out.push([...left]);
  return out;
}
