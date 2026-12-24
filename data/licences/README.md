# data/licences

Full texts of standard licences that other licences refer to or that a shipped component declares without shipping a text
(T18, HLP-04). The installer ships them under `licenses/standard/` (tools/packaging/collect_licences.py) and About shows them.

- `GPL-3.0.txt`, `LGPL-3.0.txt`, `Apache-2.0.txt`, `MPL-2.0.txt`, `CC0-1.0.txt`: the licence documents as published by their
  stewards (FSF, Apache Software Foundation, Mozilla, Creative Commons), copied verbatim from Debian's `/usr/share/common-licenses`
  (the documents allow verbatim copies). simplekml's LGPL-3.0 refers to the GPL-3.0, so both ship with it.
- `MIT.txt`, `ISC.txt`, `BSD-2-Clause.txt`, `BSD-3-Clause.txt`, `Zlib.txt`: the SPDX template texts, used only for a component that
  declares the licence and ships no text of its own (each such case is listed in results/T2/logs/crates.json, `standard_only`).
