# KaTeX 0.19.1 (vendored, T17)

- Release asset: https://github.com/KaTeX/KaTeX/releases/download/v0.19.1/katex.tar.gz
  (SHA-256 of the archive as downloaded 2026-11-19: `751e29ffb0c5bc184f08692a0aa905ff86a59ced07f635a27e72a7b7bc53036c`)
- Files taken unchanged: `katex.min.js`, `katex.min.css`, the 20 `fonts/*.woff2` (the CSS names woff2 first; the woff and
  ttf fallbacks are not shipped and are never requested by WebView2).
- `LICENSE` (MIT, covers the fonts) from the tag's tree, commit `8000fbd4e29cca2c0cb1e88b745af3ed2f436b66`.
- Every file's SHA-256 is pinned in `../manifest.json` (tools/t6/vendor_manifest.py; verify_T6 V1, verify_T17 K3).
