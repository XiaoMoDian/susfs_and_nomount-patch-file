# `fs/stat.c` reference files

SUSFS modifies `fs/stat.c`: it adds an include, extern declarations and hook bodies inside
`vfs_getattr()` / `vfs_fstat()` / `vfs_statx()` / `generic_fillattr()`. When a kernel tree diverges
from the base a patch was generated against, this file is usually the first to conflict.

This directory provides, for every mirrored patch, the post-SUSFS file together with the diff that
produced it:

```
stat/<series>/<branch>/fs-stat.c       complete file (stock base + SUSFS changes)
stat/<series>/<branch>/fs-stat.diff    stock -> complete, with full block context
stat/<series>/<branch>/stat-patch.diff block reference only, when the hunks do not fit the stock base
stat/STATUS.md                         base and application mode for every entry
```

Coverage: 4.9, 4.14, 4.19, 5.4, 5.10 (android12/android13), 5.15 (android13/android14), 6.1, 6.6, 6.12.

## SUSFS version

All mirrored patches use the **v2.x API**:

| Patch source | SUSFS |
|---|---|
| 4.9 / 4.14 / 4.19 / 5.4 | `JackA1ltman/NonGKI_Kernel_Build_2nd` bundle, `Patches/Patch/susfs_patch_to_<ver>.patch` (`SUSFS_VERSION "v2.4.0"`) |
| 5.10 / 5.15 / 6.1 / 6.6 / 6.12 | `gitlab.com/simonpunk/susfs4ksu`, GKI branches |

4.4 is not mirrored (the bundle ships it, this repository does not).

`4.9` ships only `stat-patch.diff`: that patch assumes a tree carrying the `KSTAT_QUERY_FLAGS`
backport, so a complete file cannot be produced from the stock 4.9.y source. Use it as a block
reference.

## How they are generated

`scripts/gen_stat.py`:

1. downloads the stock `fs/stat.c` of the matching stable branch from `git.kernel.org`;
2. extracts the `fs/stat.c` section of the mirrored patch;
3. applies it in a scratch Git tree (`git apply`, falling back to `patch -F3` for line offsets);
4. writes `fs-stat.c` + `fs-stat.diff`, or `stat-patch.diff` when the base does not match.

GKI series are generated against Android common trees. Provide pre-fetched copies and point the
script at them:

```bash
STAT_BASE_DIR=/path/to/bases python3 scripts/gen_stat.py    # bases: <branch>.c, e.g. gki-android14-6.1.c
python3 scripts/gen_stat.py 4.19                            # single series
python3 scripts/check_stat.py                               # structural checks
```

## How to use a reference

```bash
diff -u /path/to/kernel/fs/stat.c stat/4.19/kernel-4.19/fs-stat.c
```

- **Identical base** (only the SUSFS blocks differ): copy the file, or apply `fs-stat.diff`.
- **Different base**: use the diff as the authoritative description of the blocks to port — the
  `CONFIG_KSU_SUSFS*` guards, `#include <linux/susfs_def.h>`, the extern declarations and the hook
  bodies.
- **Only `fs/stat.c` conflicts**: apply the patch with `--exclude=fs/stat.c`, then handle that file
  with the reference.

## Notes

- The generated files are complete: every guard and include required by the SUSFS code is present,
  so they compile standalone once `fs/susfs.c` and `include/linux/susfs*.h` are in the tree.
- `#if` / `#endif` counts are balanced in every generated file; `STATUS.md` records whether the
  patch applied exactly or with context fuzz.
- The reference is regenerated automatically by `.github/workflows/sync.yml` whenever a mirrored
  patch changes (GKI bases are fetched through the GitHub API); run `scripts/gen_stat.py` manually
  only when working offline, using `STAT_BASE_DIR` for the GKI bases.
