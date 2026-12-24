"""public_clean_install.py - T18's clean-install test in a public run repository, without the source code (ADR-019 decision 16).

  export <folder>             write the files the test needs to a new folder: the installer, the test scripts, the goldens and the
                              workflow, each byte for byte as in this repository. Nothing else is copied.
  import <folder> <commit> <repository>
                              check the results of a run and copy them to results/T18/owner. The run has no source code, so it writes
                              no code hash. It is computed here and written into the records, only if: the installer that ran is the
                              one in results/T18/installer.json (SHA-256), that installer was built from the present code (its
                              code_hash), and every test file of the commit that ran is the present one (git blob ids).
                              <repository> is owner/name as GitHub writes it, without the product name (verify_T0 C4).
No measured value is changed."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
FILES = [".github/workflows/t18-clean-install.yml", "tools/ci/t18_clean_install.ps1", "tools/ci/keyboard_driver.ps1", "tools/ci/label_t18.py",
         "tools/t18/owner_clean_install.ps1", "tools/t18/clean_check.cjs", "tools/t18/bundled_check.cjs", "tools/t18/park_cursor.ps1",
         "tools/packaging/launch_T2.ps1", "shared/constants.json", "results/T18/installer.json"]
FILES += sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "examples" / "goldens").glob("*.json"))


def installer():
    rec = json.loads((ROOT / "results/T18/installer.json").read_text(encoding="utf-8-sig"))
    name = json.loads((ROOT / "shared/constants.json").read_text(encoding="utf-8"))["APP_NAME"]
    return rec, rec["installer"].replace("<APP_NAME>", name)


def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def export(dest: Path):
    dest.mkdir(parents=True)
    for rel in [*FILES, installer()[1]]:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dest / rel)
    (dest / ".gitattributes").write_text("* -text\n", encoding="utf-8", newline="\n")
    print(f"export: {len(FILES) + 1} files")


def bring_back(src: Path, commit: str, repository: str):
    from run_T18 import code_hash
    rec, _ = installer()
    now, bad = code_hash(), []
    if json.loads((ROOT / "shared/constants.json").read_text(encoding="utf-8"))["APP_NAME"] in repository:
        bad.append(f"{repository} has the product name written out (verify_T0 C4): use the spelling in the run's address")
    if rec["code_hash"] != now:
        bad.append(f"the installer was built from code {rec['code_hash'][:12]}, the present code is {now[:12]}")
    for rel in FILES:
        if git("rev-parse", f"{commit}:{rel}") != git("hash-object", "--no-filters", rel):
            bad.append(f"{rel} is not the file that ran")
    recs = {n: json.loads((src / n).read_text(encoding="utf-8-sig")) for n in ("clean_install.json", "keyboard_walkthrough.json")}
    if recs["clean_install.json"].get("installer_sha256") != rec["sha256"]:
        bad.append("another installer ran (SHA-256)")
    for n, j in recs.items():
        if (j.get("ci") or {}).get("commit") != commit:
            bad.append(f"{n}: made by commit {(j.get('ci') or {}).get('commit')}, not {commit}")
        if j.get("code_hash"):
            bad.append(f"{n}: has a code hash already")
    if bad:
        sys.exit("import: refused\n  " + "\n  ".join(bad))
    out = ROOT / "results/T18/owner"
    shutil.rmtree(out)
    shutil.copytree(src, out)
    for n, j in recs.items():
        j["code_hash"] = now
        j["ci"]["repository"] = repository
        j["ci"]["code_hash_written"] = "on the laptop after the run (tools/ci/public_clean_install.py): the run repository has no source code"
        (out / n).write_text(json.dumps(j, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"import: {sum(p.is_file() for p in out.rglob('*'))} files, code hash {now[:12]}, installer {rec['sha256'][:12]}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["export"] and len(sys.argv) == 3:
        export(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["import"] and len(sys.argv) == 5:
        bring_back(Path(sys.argv[2]), sys.argv[3], sys.argv[4])
    else:
        sys.exit(__doc__)
