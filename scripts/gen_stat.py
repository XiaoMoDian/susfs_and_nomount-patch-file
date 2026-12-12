#!/usr/bin/env python3
"""Generate a complete post-SUSFS fs/stat.c for every mirrored patch.

For each ``<series>/<branch>.patch`` this script:

  1. downloads the stock ``fs/stat.c`` of that kernel series from git.kernel.org;
  2. extracts the ``fs/stat.c`` section of the SUSFS patch;
  3. applies it to the stock file in a scratch Git tree (strict ``git apply``,
     falling back to ``patch -F3`` so line offsets in stable branches do not
     matter);
  4. writes ``stat/<series>/<branch>/fs-stat.c`` (the complete modified file) and
     ``stat/<series>/<branch>/fs-stat.diff`` (stock -> modified); when the hunks do not fit
     the stable base, ``stat-patch.diff`` is written as a block reference instead.

The result is a reference for trees whose own ``fs/stat.c`` no longer matches the
patch context: compare your file with the generated one and port the marked
blocks, or copy it when your base is identical.

GKI series are generated against Android common trees (aosp-mirror/kernel_common),
fetched through the GitHub contents API; the stable branch is used as a fallback.
A local cache can be provided instead:

  STAT_BASE_DIR=/path/to/bases python3 scripts/gen_stat.py

where the directory contains ``<branch>.c`` (for example ``gki-android14-6.1.c``).

Usage:
  python3 scripts/gen_stat.py            # regenerate everything
  python3 scripts/gen_stat.py 4.19       # only one series
"""

from __future__ import annotations

import base64
import json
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

# GKI branches: the patches are generated against Android common trees, so pull the
# stock stat.c from there instead of the stable branch. Falls back to the stable
# branch (with a warning) when the API is unavailable.
GKI_BASES = {
    "gki-android12-5.10": ("aosp-mirror/kernel_common", "android12-5.10"),
    "gki-android13-5.10": ("aosp-mirror/kernel_common", "android13-5.10"),
    "gki-android13-5.15": ("aosp-mirror/kernel_common", "android13-5.15"),
    "gki-android14-5.15": ("aosp-mirror/kernel_common", "android14-5.15"),
    "gki-android14-6.1": ("aosp-mirror/kernel_common", "android14-6.1"),
    "gki-android15-6.6": ("aosp-mirror/kernel_common", "android15-6.6"),
    "gki-android16-6.12": ("aosp-mirror/kernel_common", "android16-6.12"),
}


def github_file(repo: str, path: str, ref: str) -> bytes:
    """Fetch one file through the GitHub contents API (works inside Actions)."""
    url = f"https://api.github.com/repos/{repo}/contents/{path}?ref={ref}"
    headers = {"User-Agent": "gen-stat/1.0", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.load(resp)
    return base64.b64decode(data["content"])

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
    """BASE_DIR cache -> Android common (GKI) -> stable branch."""
    if BASE_DIR:
        local = Path(BASE_DIR) / f"{branch_key}.c"
        if local.is_file():
            return local.read_bytes()

    if branch_key in GKI_BASES:
        repo, ref = GKI_BASES[branch_key]
        try:
            return github_file(repo, "fs/stat.c", ref)
        except Exception as exc:  # noqa: BLE001 - offline / quota: fall back to stable
            print(f"  .. {branch_key}: {repo}@{ref} unavailable ({exc}), using {stable_branch}")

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

        dest = OUT / series / branch
        for stale in ("fs-stat.c", "fs-stat.diff", "stat-patch.diff"):
            (dest / stale).unlink(missing_ok=True)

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
                    # Keep the hunks as a block reference: some patches assume trees with
                    # backports the stable branch does not carry (e.g. 4.9 + KSTAT_QUERY_FLAGS).
                    dest = OUT / series / branch
                    dest.mkdir(parents=True, exist_ok=True)
                    (dest / "stat-patch.diff").write_text(section, encoding="utf-8")
                    print(f"warn {series}/{branch}: stable base does not match, block reference only")
                    results.append((series, branch, "block reference only (stable base does not match)"))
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

    # accumulate results so partial runs (gen_stat.py 4.19) do not drop other rows
    status_file = OUT / ".status.json"
    state: dict[str, str] = {}
    if status_file.is_file():
        state = json.loads(status_file.read_text(encoding="utf-8"))
    for series, branch, status in results:
        state[f"{series}/{branch}"] = status
    status_file.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    lines = ["# Generation status", ""]
    lines.append("Generated by `scripts/gen_stat.py` from each mirrored SUSFS patch and the stock")
    lines.append("`fs/stat.c` of the matching base (stable branch, or Android common for GKI).")
    lines.append("")
    lines.append("| Series | Branch | Result |")
    lines.append("|---|---|---|")
    for key in sorted(state, key=lambda k: (k.split("/")[0].split("."), k)):
        series, branch = key.split("/", 1)
        lines.append(f"| {series} | `{branch}` | {state[key]} |")
    (OUT / "STATUS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwrote {OUT.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
