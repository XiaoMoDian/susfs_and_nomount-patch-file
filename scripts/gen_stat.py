#!/usr/bin/env python3
"""Generate a complete post-SUSFS fs/stat.c for every mirrored patch.

For each ``<series>/<branch>.patch`` this script:

  1. downloads the stock ``fs/stat.c`` of that kernel series from git.kernel.org;
  2. extracts the ``fs/stat.c`` section of the SUSFS patch;
  3. applies it to the stock file in a scratch Git tree (strict ``git apply``,
     falling back to ``patch -F3`` so line offsets in stable branches do not
     matter);
  4. writes ``stat/<series>/<branch>/fs-stat.c`` (the complete modified file) and
     ``stat/<series>/<branch>/fs-stat.diff`` (stock -> modified).

The result is a reference for trees whose own ``fs/stat.c`` no longer matches the
patch context: compare your file with the generated one and port the marked
blocks, or copy it when your base is identical.

GKI series are generated against Android common trees, not stable branches. Provide
pre-fetched bases and point the script at them:

  STAT_BASE_DIR=/path/to/bases python3 scripts/gen_stat.py

where the directory contains ``<branch>.c`` (for example ``gki-android14-6.1.c``).

Usage:
  python3 scripts/gen_stat.py            # regenerate everything
  python3 scripts/gen_stat.py 4.19       # only one series
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "stat"
BASE_URL = "https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/plain/fs/stat.c?h={branch}"

# GKI series are generated against Android common trees rather than stable branches.
# Put a pre-fetched copy at $STAT_BASE_DIR/<branch>.c to use it instead of the URL.
BASE_DIR = os.environ.get("STAT_BASE_DIR", "")

BRANCHES = {
    "4.9": "linux-4.9.y",
    "4.14": "linux-4.14.y",
    "4.19": "linux-4.19.y",
    "5.4": "linux-5.4.y",
    "5.10": "linux-5.10.y",
    "5.15": "linux-5.15.y",
    "6.1": "linux-6.1.y",
    "6.6": "linux-6.6.y",
    "6.12": "linux-6.12.y",
}


def run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), text=True, capture_output=True)


def fetch_stock(branch_key: str, stable_branch: str) -> bytes:
    """branch_key selects a cached base (e.g. a GKI branch); stable_branch is the URL fallback."""
    if BASE_DIR:
        local = Path(BASE_DIR) / f"{branch_key}.c"
        if local.is_file():
            return local.read_bytes()
    url = BASE_URL.format(branch=stable_branch)
    req = urllib.request.Request(url, headers={"User-Agent": "gen-stat/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        return resp.read()


def stat_section(patch_text: str) -> str | None:
    m = re.search(r"^diff --git a/fs/stat\.c b/fs/stat\.c$.*?(?=^diff --git |\Z)",
                  patch_text, re.M | re.S)
    return m.group(0) if m else None


def main() -> int:
    only = sys.argv[1] if len(sys.argv) > 1 else None
    if shutil.which("git") is None:
        print("error: git is required", file=sys.stderr)
        return 1

    patches = sorted(p for p in ROOT.glob("[0-9]*/*.patch"))
    results: list[tuple[str, str, str]] = []

    for patch in patches:
        series = patch.parent.name
        branch = patch.stem
        if only and series != only:
            continue
        if series not in BRANCHES:
            print(f"skip {patch}: no stable branch mapping for {series}")
            continue

        section = stat_section(patch.read_text(encoding="utf-8", errors="replace"))
        if section is None:
            print(f"skip {patch}: no fs/stat.c changes")
            continue

        stock = fetch_stock(branch, BRANCHES[series])
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "tree"
            (tree / "fs").mkdir(parents=True)
            (tree / "fs" / "stat.c").write_bytes(stock)
            patch_file = Path(tmp) / "stat.patch"
            patch_file.write_text(section, encoding="utf-8")

            run(["git", "init", "-q", "."], tree)
            run(["git", "add", "-A"], tree)
            run(["git", "-c", "user.email=g@e", "-c", "user.name=g", "commit", "-qm", "base"], tree)

            check = run(["git", "apply", "--check", str(patch_file)], tree)
            mode = "git apply"
            if check.returncode != 0:
                dry = run(["patch", "-p1", "--forward", "--batch", "--dry-run", "-F3", "-i", str(patch_file)], tree)
                if dry.returncode != 0:
                    print(f"FAIL {series}/{branch}: hunks do not fit the stable base")
                    print((check.stderr or dry.stdout).strip()[:300])
                    results.append((series, branch, "failed"))
                    continue
                run(["patch", "-p1", "--forward", "--batch", "-F3", "-i", str(patch_file)], tree)
                mode = "patch -F3"
            else:
                run(["git", "apply", str(patch_file)], tree)

            modified = (tree / "fs" / "stat.c").read_bytes()
            dest = OUT / series / branch
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "fs-stat.c").write_bytes(modified)

            diff = run(["diff", "-u", "--label", "a/fs/stat.c", "--label", "b/fs/stat.c", "-", "-"], tree)
            # diff needs two files; use the scratch copies instead
            stock_file = Path(tmp) / "stock.c"
            stock_file.write_bytes(stock)
            diff = run(["diff", "-u", "--label", "a/fs/stat.c", "--label", "b/fs/stat.c",
                        str(stock_file), str(tree / "fs" / "stat.c")], tree)
            (dest / "fs-stat.diff").write_text(diff.stdout, encoding="utf-8")

            added = raw = len([l for l in section.splitlines() if l.startswith("+") and not l.startswith("+++")])
            print(f"ok   {series}/{branch}: {added} added lines, applied via {mode}")
            results.append((series, branch, f"ok ({mode})"))

    OUT.mkdir(exist_ok=True)
    lines = ["# Generation status", ""]
    lines.append("Generated by `scripts/gen_stat.py` from each mirrored SUSFS patch and the stock")
    lines.append("`fs/stat.c` of the matching stable branch (`git.kernel.org`).")
    lines.append("")
    lines.append("| Series | Branch | Result |")
    lines.append("|---|---|---|")
    for series, branch, status in results:
        lines.append(f"| {series} | `{branch}` | {status} |")
    (OUT / "STATUS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwrote {OUT.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
