"""label_t18.py - say in T18's clean-install records that a GitHub Actions machine made them (ADR-018 decision 24).

owner_clean_install.ps1 writes source "owner" because it was written for the owner's own hands. On GitHub Actions that would be
untrue, so the records are relabelled "github-actions" and the run that made them is named. No measured value is changed."""
import json
import os
import platform
import sys
from pathlib import Path

d = Path(sys.argv[1])
ci = {"run_id": os.environ.get("GITHUB_RUN_ID"), "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"), "commit": os.environ.get("GITHUB_SHA"),
      "image": os.environ.get("ImageOS"), "image_version": os.environ.get("ImageVersion"), "os": platform.platform(),
      "processor": os.environ.get("T18_CPU"),
      "maths_code_path": "the laptop's (OPENBLAS_CORETYPE=Haswell, NumPy AVX-512 off); raw/native_cpu_check.json has the examples without these",
      "keyboard": "operating-system keystrokes sent by tools/ci/keyboard_driver.ps1"}
if not ci["run_id"]:
    sys.exit("label_t18: not a GitHub Actions run")
n = 0
for rel in ("clean_install.json", "keyboard_walkthrough.json", "raw/clean_check.json", "raw/native_cpu_check.json"):
    p = d / rel
    if not p.is_file():
        print(f"label_t18: no {rel}")
        continue
    j = json.loads(p.read_text(encoding="utf-8-sig"))
    if j.get("source") != "owner":
        sys.exit(f"label_t18: {rel} has source {j.get('source')!r}")
    j["source"], j["ci"] = "github-actions", ci
    p.write_text(json.dumps(j, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    n += 1
print(f"label_t18: {n} records labelled github-actions, run {ci['run_id']}")
