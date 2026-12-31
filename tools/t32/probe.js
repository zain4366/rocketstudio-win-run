// probe.js - what the T32 page run asks a page (read by e2e_T32.cjs and before_T32.cjs, evaluated in the window). Each function looks at what is visible now and changes nothing.
(() => {
  const shown = (e) => { if (!e || !e.isConnected || !e.getClientRects().length) return false; const s = getComputedStyle(e); return s.visibility !== "hidden" && s.display !== "none" && +s.opacity > 0.01; };
  /** Only for a screen reader: a box of one pixel. */
  const hidden = (e) => { for (let p = e, i = 0; p && i < 3; p = p.parentElement, i++) { const b = p.getBoundingClientRect(); if (b.width <= 2 && b.height <= 2) return true; } return false; };
  const name = (e) => e ? `${e.tagName.toLowerCase()}${e.id ? `#${e.id}` : ""}${typeof e.className === "string" && e.className ? `.${e.className.trim().split(/\s+/).slice(0, 2).join(".")}` : ""}` : "";
  const root = () => document.querySelector("#page-host > :not([hidden])") || document.getElementById("main") || document.body;
  const rgba = (c) => { const m = /rgba?\(([^)]+)\)/.exec(c); if (!m) return null; const p = m[1].split(/[\s,/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  const probe2d = (() => { const c = document.createElement("canvas"); c.width = c.height = 1; return c.getContext("2d", { willReadFrequently: true }); })();
  /** Any CSS colour (also color-mix) as [r, g, b, a]. */
  const colour = (c) => { const q = rgba(c); if (q) return q; probe2d.clearRect(0, 0, 1, 1); probe2d.fillStyle = "#000"; probe2d.fillStyle = c; probe2d.fillRect(0, 0, 1, 1); const d = probe2d.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (a, b) => { const k = a[3]; return [0, 1, 2].map((i) => a[i] * k + b[i] * (1 - k)).concat(1); };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const behind = (e) => { const stack = []; for (let p = e; p; p = p.parentElement) { const c = colour(getComputedStyle(p).backgroundColor); if (c[3] > 0) { stack.push(c); if (c[3] >= 0.999) break; } } let base = [255, 255, 255, 1]; if (stack.length && stack[stack.length - 1][3] >= 0.999) base = stack.pop(); while (stack.length) base = over(stack.pop(), base); return base; };
  const token = (n, on = document.documentElement) => { const d = document.createElement("i"); d.style.cssText = `position:absolute;visibility:hidden;color:var(${n})`; on.append(d); const c = colour(getComputedStyle(d).color); d.remove(); return c; };

  /** Every input of the page with its name and what F1 can say about it. */
  function fields() {
    const out = [];
    for (const e of root().querySelectorAll("input, select, textarea, [role=combobox], [role=radiogroup], [role=slider]")) {
      if (!shown(e) || e.type === "file" || e.closest("table .filter-row") || e.matches(".unit-select") || (e.matches("input") && e.closest("[role=radiogroup]")) || e.closest("[data-no-help]")) continue;
      const f = window.__rs.fieldOf ? window.__rs.fieldOf(e) : (() => { const box = e.closest(".field, .set-row"), l = box && box.querySelector(".field-label, label"); return { label: l ? l.textContent.trim() : e.getAttribute("aria-label") || "", text: l && l._tip ? (typeof l._tip === "function" ? l._tip() : l._tip).textContent || String(l._tip) : "" }; })();
      out.push({ el: name(e), label: f ? f.label : "", text: f ? f.text : "" });
    }
    return out;
  }

  /** The app's own numbers for features, tasks and decisions, printed where a user reads. */
  function numbers(allow = "") {
    const rx = /(^|[^A-Za-z0-9-])((?:UX-[A-Z]{1,2}\d{1,2}|(?:SH|UI|PRP|LIQ|SOL|HYB|NOZ|TST|MOT|DES|AER|STR|FLT|MC|OPT|CFD|RPT|EXP|API|HLP|CERT|QA|SET)-\d{2}|ADR-\d{3}|PLAN \d+(?:\.\d+)?|verify_T\d+|T\d{1,2}a?)(?![A-Za-z0-9-]))/g, out = [];
    const w = document.createTreeWalker(root(), NodeFilter.SHOW_TEXT);
    while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (!n.nodeValue.trim() || !shown(e) || (allow && e.closest(allow))) continue; for (const m of n.nodeValue.matchAll(rx)) out.push(`${m[2]} in "${n.nodeValue.trim().slice(0, 80)}"`); }
    return out;
  }

  /** Words cut off by their own box, things that stick out of their card, a page that scrolls sideways. */
  function cut() {
    const out = [], r = root();
    if (document.documentElement.scrollWidth > innerWidth + 1) out.push(`window ${document.documentElement.scrollWidth} > ${innerWidth}`);
    for (const e of r.querySelectorAll(".input-col, .results-body, .settings-body, .home-body")) if (shown(e) && e.scrollWidth > e.clientWidth + 1) out.push(`${name(e)} scrolls sideways by ${e.scrollWidth - e.clientWidth}`);
    for (const e of r.querySelectorAll(".card, .kpi, .mini-card, .sheet-figure, .plot, .banner, .menu, .modal")) {
      if (!shown(e)) continue; const b = e.getBoundingClientRect(); if (b.width < 8) continue;
      const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
      while (w.nextNode()) { const n = w.currentNode, p = n.parentElement; if (!n.nodeValue.trim() || !shown(p) || p.closest(".sr-only, svg, [data-clip]") || hidden(p)) continue; let sc = false; for (let q = p; q && q !== e.parentElement; q = q.parentElement) { const o = getComputedStyle(q).overflowX; if (o === "auto" || o === "scroll" || o === "hidden") { sc = true; break; } } if (sc) continue;
        const g = document.createRange(); g.selectNodeContents(n); for (const t of g.getClientRects()) if (t.right > b.right + 1.5 || t.left < b.left - 1.5) { out.push(`"${n.nodeValue.trim().slice(0, 40)}" sticks ${Math.round(Math.max(t.right - b.right, b.left - t.left))} px out of ${name(e)}`); break; } }
    }
    for (const e of r.querySelectorAll("button, .btn, .badge, th, .kpi-label, .kpi-value, .page-title, .field-label")) if (shown(e) && !hidden(e) && e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflowX === "hidden" && !e.title && !e.closest("[data-clip]")) out.push(`${name(e)} "${e.textContent.trim().slice(0, 40)}" is cut`);
    return out;
  }

  /** The strongest line that runs behind words on the page's own ground: its contrast to that ground. */
  function lines() {
    const g = root().querySelector(".results-body"); if (!g || !shown(g)) return null;
    const ground = behind(g), out = {};
    for (const t of ["--grid-minor", "--grid-major"]) out[t] = ratio(over(token(t, g), ground), ground);
    return out;
  }

  /** Every control's edge: a border, a line under it or a fill of its own that stands out from what is behind it. The unit beside a number shares the box of its number. */
  function edges() {
    const out = [];
    for (const e of root().querySelectorAll("input:not([type=range]):not([type=file]):not([type=checkbox]):not([type=radio]), select, textarea, button.btn, .segmented, .swatch")) {
      if (!shown(e) || e.disabled || e.closest("[disabled]") || e.matches(".icon-btn, .ghost, .link-btn")) continue;
      const box = e.closest(".num-input, .combo-wrap") || e, s = getComputedStyle(box), b = behind(box.parentElement || box);
      let best = 0;
      for (const side of ["Top", "Bottom"]) if (parseFloat(s[`border${side}Width`]) > 0 && s[`border${side}Style`] !== "none") best = Math.max(best, ratio(over(colour(s[`border${side}Color`]), b), b));
      const fill = colour(s.backgroundColor); if (fill[3] > 0) best = Math.max(best, ratio(over(fill, b), b));
      out.push({ el: name(e), ratio: best });
    }
    return out;
  }
  window.__probe = { shown, name, root, colour, over, ratio, behind, token, fields, numbers, cut, lines, edges };
})();
