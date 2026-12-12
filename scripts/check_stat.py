#!/usr/bin/env python3
"""Sanity checks for the generated stat/<series>/<branch>/ reference files."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAT = ROOT / "stat"
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def check_diff(path: Path) -> list[str]:
    errors: list[str] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not any(l.startswith("--- ") for l in lines) or not any(l.startswith("+++ ") for l in lines):
        return [f"{path.name}: missing ---/+++ header"]
    i = 0
    hunks = 0
    while i < len(lines):
        m = HUNK.match(lines[i])
        if not m:
            i += 1
            continue
        hunks += 1
        old_count = int(m.group(2)) if m.group(2) is not None else 1
        new_count = int(m.group(4)) if m.group(4) is not None else 1
        i += 1
        got_old = got_new = 0
        while i < len(lines) and not lines[i].startswith("@@"):
            tag = lines[i][:1]
            if tag == " ":
                got_old += 1
                got_new += 1
            elif tag == "-":
                got_old += 1
            elif tag == "+":
                got_new += 1
            i += 1
        if (got_old, got_new) != (old_count, new_count):
            errors.append(f"{path.name}: hunk {hunks} declares {old_count}/{new_count}, has {got_old}/{got_new}")
    if hunks == 0:
        errors.append(f"{path.name}: no hunks")
    return errors


def main() -> int:
    if not STAT.is_dir():
        print("error: stat/ not found", file=sys.stderr)
        return 1

    failures = 0

    # dirs that only ship a block reference (patch assumes backports the stable base lacks)
    for ref in sorted(STAT.glob("*/*/stat-patch.diff")):
        if ref.with_name("fs-stat.c").exists():
            continue
        errs = check_diff(ref)
        failures += len(errs)
        for e in errs:
            print("FAIL", e)
        print(f"ok   {ref.relative_to(ROOT).as_posix()} (block reference)")

    files = sorted(STAT.glob("*/*/fs-stat.c"))
    for cfile in files:
        dfile = cfile.with_name("fs-stat.diff")
        text = cfile.read_text(encoding="utf-8", errors="replace")
        rel = cfile.relative_to(ROOT).as_posix()

        if '#include <linux/susfs_def.h>' not in text:
            print(f"FAIL {rel}: missing <linux/susfs_def.h>")
            failures += 1
        ifs = len(re.findall(r"(?m)^#\s*if", text))
        ends = len(re.findall(r"(?m)^#\s*endif", text))
        if ifs != ends:
            print(f"FAIL {rel}: #if/#endif unbalanced ({ifs}/{ends})")
            failures += 1
        if not dfile.exists():
            print(f"FAIL {rel}: missing {dfile.name}")
            failures += 1
        else:
            errs = check_diff(dfile)
            failures += len(errs)
            for e in errs:
                print("FAIL", e)
        if not any(ch in text for ch in ("susfs_sus_ino_for_generic_fillattr",
                                          "susfs_sus_kstat_spoof_generic_fillattr",
                                          "susfs_is_inode_sus_kstat")):
            print(f"FAIL {rel}: no SUSFS hook body found")
            failures += 1

    print(f"\n{len(files)} reference file(s), {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
