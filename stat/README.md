# `fs/stat.c` reference files

SUSFS patches modify `fs/stat.c` (include, extern declarations and hook calls inside
`generic_fillattr()` / `vfs_getattr()` / `vfs_statx()`). When a kernel tree diverges from the base a
patch was generated against, that single file is usually the first to conflict.

This directory contains, for every mirrored patch, the **complete post-SUSFS `fs/stat.c`** together
with the diff that produced it:

```
stat/<series>/<branch>/fs-stat.c      complete file (stock base + SUSFS changes)
stat/<series>/<branch>/fs-stat.diff   stock -> complete, with full block context
stat/STATUS.md                        which base each file was generated from
```

Current coverage: 4.9, 4.14, 4.19, 5.4, 5.10 (android12/android13), 5.15 (android13/android14),
6.1, 6.6, 6.12 — one directory per patch.

## How they are generated

`scripts/gen_stat.py`:

1. downloads the stock `fs/stat.c` of the corresponding stable branch from `git.kernel.org`;
2. extracts the `fs/stat.c` section of the SUSFS patch;
3. applies it in a scratch Git tree (`git apply`, falling back to `patch -F3` for line offsets);
4. writes `fs-stat.c` and `fs-stat.diff`.

GKI series are generated against Android common trees rather than stable branches. To regenerate
them, provide pre-fetched copies and point the script at them:

```bash
STAT_BASE_DIR=/path/to/bases python3 scripts/gen_stat.py    # bases: <branch>.c, e.g. gki-android14-6.1.c
python3 scripts/gen_stat.py 4.19                            # single series
```

## How to use them

The files are a **reference**, not a blind replacement: a vendor or ROM tree may carry its own
changes to `fs/stat.c` that must be preserved.

```bash
# 1. compare with the tree you are patching
diff -u /path/to/kernel/fs/stat.c stat/4.19/kernel-4.19/fs-stat.c
```

- **Identical base** (only the SUSFS blocks differ): copy the file over, or apply
  `stat/<series>/<branch>/fs-stat.diff`.
- **Different base**: use `fs-stat.diff` as the authoritative description of what SUSFS adds — the
  guards (`#ifdef CONFIG_KSU_SUSFS*`), the `#include <linux/susfs_def.h>`, the `extern` declarations
  and the hook bodies — and port those blocks into your file at the same functions.

When only `fs/stat.c` conflicts while the rest of the patch applies, the two can be combined:

```bash
git apply --exclude=fs/stat.c 4.19/kernel-4.19.patch
cp stat/4.19/kernel-4.19/fs-stat.c fs/stat.c      # only when the base matches
```

## Notes

- The generated files are complete: every macro guard and `#include` required by the SUSFS code is
  present, so the file compiles standalone once the other SUSFS files (`fs/susfs.c`,
  `include/linux/susfs*.h`) are in the tree.
- `if`/`endif` counts are balanced in every generated file; `STATUS.md` records whether the patch
  applied exactly (`git apply`) or with context fuzz (`patch -F3`).
- Regenerate after `scripts/sync.py` updates a patch: the reference must match the mirrored revision.
