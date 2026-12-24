# Real altimeter logs (FLT-22, RQ16)

`sources.json` lists every file: maker, model, address, SHA-256, licence. Two kinds:

- **in this folder** (`in_repository: true`): from RocketPy's repository at commit 9bd6ad3, MIT licence (`LICENSE-RocketPy.txt`),
  unchanged; the large ones are gzip-compressed, and the SHA-256 is that of the uncompressed file.
- **not in this folder** (`in_repository: false`): published by their owners under GPL-3.0 or with no licence stated, so they are not
  copied here and never shipped. `tools/t23/fetch_logs.py` downloads them for the checks and refuses a file whose SHA-256 differs.

No public file of a Blue Raven (phone app CSV) or of the Raven's binary `.FIPa` in a readable form was found. The importer's column
mapping covers a Blue Raven file; it is not claimed as a tested format.
