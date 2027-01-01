// KaTeX, offline (HLP-01, HLP-02, UX-HE1; T17): the vendored 0.19.1 files (vendor/katex, SHA-256 pinned in vendor/manifest.json)
// are loaded from the app's own origin the first time an equation is drawn. No network: script, style and fonts are local.
let loading = null;

export function loadKatex() {
  if (window.katex) return Promise.resolve(window.katex);
  if (loading) return loading;
  loading = new Promise((resolve, reject) => {
    if (!document.querySelector("link[data-katex]")) {
      const css = document.createElement("link");
      css.rel = "stylesheet";
      css.href = "/static/vendor/katex/katex.min.css";
      css.dataset.katex = "1";
      document.head.append(css);
    }
    const s = document.createElement("script");
    s.src = "/static/vendor/katex/katex.min.js";
    s.onload = () => (window.katex ? resolve(window.katex) : reject(new Error("KaTeX did not load")));
    s.onerror = () => { loading = null; reject(new Error("KaTeX could not be loaded from the app")); };
    document.head.append(s);
  });
  return loading;
}

/** Load KaTeX and its main fonts while the app is idle (main.js, after start-up), so the first page that draws an equation
 *  (a methods page, Show calculation) does not load and decode fonts on the user's click or page switch. Local files only. */
export async function warm() {
  try {
    await loadKatex();
    const faces = ["16px KaTeX_Main", "italic 16px KaTeX_Main", "bold 16px KaTeX_Main", "italic 16px KaTeX_Math",
      "16px KaTeX_Size1", "16px KaTeX_Size2", "16px KaTeX_Size3", "16px KaTeX_Size4", "16px KaTeX_AMS"];
    // one font at a time, each in an idle moment: all nine at once held up a page switch on Windows (T32: 246 ms on a first visit)
    const idle = () => new Promise((r) => (window.requestIdleCallback ? window.requestIdleCallback(r, { timeout: 2000 }) : setTimeout(r, 50)));
    if (document.fonts && document.fonts.load) for (const f of faces) { await idle(); await document.fonts.load(f).catch(() => null); }
    return true;
  } catch (_) { return false; }
}

/** Draw TeX into el (display mode by default). Errors show the TeX source in a marked span, never throw. */
export async function renderTex(el, tex, display = true) {
  el.classList.add("tex");
  el.dataset.tex = tex || "";
  try {
    const k = await loadKatex();
    k.render(tex || "", el, { displayMode: display, throwOnError: false, strict: "ignore", output: "htmlAndMathml" });
  } catch (e) {
    el.textContent = tex || "";
    el.classList.add("tex-failed");
  }
  return el;
}
