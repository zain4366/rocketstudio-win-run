# Report fonts (T17, ADR-017)

The PDFs embed subsets of the UI's own faces (UX-T6), so a report reads like the app. TrueType files taken unchanged from the
upstream release archives (the woff2 files in app/ui/shell/vendor are for the browser; reportlab needs TTF):

| File | From | Archive SHA-256 (downloaded 2026-11-19) | File SHA-256 |
|---|---|---|---|
| Inter-Regular.ttf, Inter-SemiBold.ttf | github.com/rsms/inter releases v4.1, `Inter-4.1.zip`, `extras/ttf/` (tag v4.1, commit e3a3d4c) | 9883fdd4a49d4fb66bd8177ba6625ef9a64aa45899767dde3d36aa425756b11e | 40d692fc…0c82, 78a843fa…cde3 |
| JetBrainsMono-Regular.ttf, JetBrainsMono-Medium.ttf | github.com/JetBrains/JetBrainsMono releases v2.304, `JetBrainsMono-2.304.zip`, `fonts/ttf/` (tag v2.304, commit cd5227b) | 6f6376c6ed2960ea8a963cd7387ec9d76e3f629125bc33d1fdcd7eb7012f7bbf | a0bf60ef…138f, 31c92d01…4d3d |

Licences: SIL Open Font License 1.1, texts beside the fonts (`OFL-Inter.txt` is the archive's LICENSE.txt, `OFL-JetBrainsMono.txt`
its OFL.txt). Embedding subsets in documents is allowed by the OFL; the fonts are not sold on their own (docs/licences.md rows
Inter and JetBrains Mono).
