#!/usr/bin/env python3
"""Structural validation for every *.patch in the repo - no kernel tree needed.

Checks per patch:
  * starts with `diff --git a/... b/...`
  * every `@@ -a,b +c,d @@` hunk declares the same number of lines it contains
  * new-file hunks start at -0,0 and only add lines
  * LF line endings, trailing newline
  * manifest.json sha256/size still match the file on disk

Usage:
  python3 scripts/check_patches.py            # human output, exit 1 on problems
  python3 scripts/check_patches.py --quiet    # only problems
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "manifest.json"

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
TRAILER = re.compile(r"^(-- |[0-9]+\.[0-9]+\.[0-9]+.*|)$")


def check_patch(path: Path) -> list[str]:
    errors: list[str] = []
    raw = path.read_bytes()
    if b"\r" in raw:
        errors.append("contains CR (CRLF line endings)")
    if raw and not raw.endswith(b"\n"):
        errors.append("does not end with a newline")

    text = raw.decode("utf-8", "replace")
    lines = text.splitlines()
    while lines and lines[0] == "":       # some upstream patches start with a blank line
        lines.pop(0)

    if not lines or not lines[0].startswith("diff --git "):
        return errors + ["does not start with a 'diff --git' header"]

    i = 0
    file_count = 0
    hunk_count = 0
    while i < len(lines):
        line = lines[i]
        if line == "":
            i += 1
            continue
        if not line.startswith("diff --git "):
            # e.g. a mail signature after the last hunk: tolerate and stop
            if not TRAILER.match(line):
                errors.append(f"line {i + 1}: unexpected content outside a file diff: {line[:60]!r}")
            break
        if not re.match(r"^diff --git a/\S+ b/\S+$", line):
            errors.append(f"line {i + 1}: malformed diff header: {line[:80]!r}")
        file_count += 1
        i += 1

        is_new = False
        has_old = has_new = False
        while i < len(lines) and not lines[i].startswith("diff --git ") and not lines[i].startswith("@@"):
            if lines[i].startswith("new file mode"):
                is_new = True
            if lines[i].startswith("--- "):
                has_old = True
            if lines[i].startswith("+++ "):
                has_new = True
            i += 1
        if not (has_old and has_new):
            errors.append(f"{path.name}: file diff without ---/+++ pair")

        while i < len(lines) and lines[i].startswith("@@"):
            m = HUNK.match(lines[i])
            if not m:
                errors.append(f"line {i + 1}: malformed hunk header: {lines[i][:60]!r}")
                return errors
            old_start = int(m.group(1))
            old_count = int(m.group(2)) if m.group(2) is not None else 1
            new_count = int(m.group(4)) if m.group(4) is not None else 1
            hunk_count += 1
            i += 1
            got_old = got_new = 0
            while i < len(lines) and not lines[i].startswith("@@") and not lines[i].startswith("diff --git "):
                body = lines[i]
                if body.startswith("\\"):
                    i += 1
                    continue
                tag = body[:1]
                if tag == " ":
                    got_old += 1
                    got_new += 1
                elif tag == "-":
                    got_old += 1
                elif tag == "+":
                    got_new += 1
                else:
                    errors.append(f"line {i + 1}: hunk body line without +/-/space prefix: {body[:60]!r}")
                    return errors
                i += 1

            if got_old != old_count or got_new != new_count:
                errors.append(
                    f"hunk @@ -{old_start},{old_count} +{new_count} @@ "
                    f"declares {old_count}/{new_count} lines but has {got_old}/{got_new}"
                )
            if is_new and old_start != 0:
                errors.append(f"new-file hunk starts at {old_start},-1 instead of 0,0")
            if is_new and got_old:
                errors.append("new-file hunk removes context lines")

    if file_count == 0:
        errors.append("no file diffs found")
    if hunk_count == 0:
        errors.append("no hunks found")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    patches = sorted(p for p in ROOT.rglob("*.patch") if ".git" not in p.parts)
    if not patches:
        print("error: no patches found", file=sys.stderr)
        return 1

    failures = 0
    total_files = 0
    total_hunks = 0
    for p in patches:
        errors = check_patch(p)
        text = p.read_text(encoding="utf-8", errors="replace")
        n_files = len(re.findall(r"^diff --git ", text, re.M))
        n_hunks = len(re.findall(r"^@@ ", text, re.M))
        total_files += n_files
        total_hunks += n_hunks
        rel = p.relative_to(ROOT).as_posix()
        if errors:
            failures += 1
            print(f"FAIL {rel}")
            for e in errors:
                print(f"     - {e}")
        elif not args.quiet:
            print(f"ok   {rel}  ({n_files} files, {n_hunks} hunks, {p.stat().st_size} B)")

    if MANIFEST.exists():
        man = json.loads(MANIFEST.read_text(encoding="utf-8"))
        expected = {p["path"]: p for p in man["susfs"]["patches"]}
        expected[man["nomount"]["patch"]["path"]] = man["nomount"]["patch"]
        for rel, meta in sorted(expected.items()):
            path = ROOT / rel
            if not path.exists():
                print(f"FAIL manifest lists missing file: {rel}")
                failures += 1
                continue
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
                print(f"FAIL sha256 mismatch vs manifest: {rel}")
                failures += 1
            if len(data) != meta.get("bytes"):
                print(f"FAIL size mismatch vs manifest: {rel}")
                failures += 1

    print(f"\n{len(patches)} patch(es), {total_files} file diffs, {total_hunks} hunks, {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
