# susfs-nomount-patches

[English](README.md) | [简体中文](README.zh-CN.md)

A patch mirror that packages [SUSFS](https://gitlab.com/simonpunk/susfs4ksu) and
[NoMount](https://github.com/maxsteeel/nomount) as kernel patches suitable for automated
application in GitHub Actions. The repository tracks upstream releases, is independent of any
specific device, and organises patches by kernel series.

The layout follows [JackA1ltman/NonGKI_Kernel_Patches](https://github.com/JackA1ltman/NonGKI_Kernel_Patches):
one directory per target, with a single root-level script that applies the patches, performs the
two required `fs` hooks and updates the defconfig. The repository contains no kernel sources,
no build tree and no vendored kernel files.

## Contents

- [Overview](#overview)
- [Repository layout](#repository-layout)
- [Requirements](#requirements)
- [Usage](#usage)
- [Behaviour](#behaviour)
- [Upstream synchronisation](#upstream-synchronisation)
- [Supported kernel series](#supported-kernel-series)
- [Portability](#portability)
- [NonGKI_Kernel_Build_2nd integration](#nongki_kernel_build_2nd-integration)
- [Trees with existing integration](#trees-with-existing-integration)
- [Verification](#verification)
- [Adding a kernel series](#adding-a-kernel-series)
- [Relationship to KernelSU](#relationship-to-kernelsu)
- [License](#license)
- [Acknowledgements](#acknowledgements)

## Overview

| Component | Source | Form |
|---|---|---|
| SUSFS | `gitlab.com/simonpunk/susfs4ksu` | one patch per kernel series, mirrored unchanged |
| NoMount | `github.com/maxsteeel/nomount` | `fs/nomount/*` as an additive patch, independent of kernel series |

Both are applied to a kernel tree by `apply.sh`, which also performs the edits normally made by
upstream's `kernel/setup.sh`. Every operation is idempotent.

## Repository layout

```
4.19/kernel-4.19.patch             mirrored SUSFS patch; one directory per kernel series
5.15/gki-android14-5.15.patch      when a series has multiple upstream branches, the file name is the branch
<series>/fixups/*.patch            optional tree-specific corrections, applied after SUSFS in file-name order
nomount/nomount-v2.3.1.patch       NoMount file set (fs/nomount/*), independent of kernel series
stat/<series>/<branch>/            complete post-SUSFS fs/stat.c + diff, for trees that conflict there
apply.sh                           single entry point: patches, fs hooks, defconfig switches
scripts/sync.py                    upstream mirror, regenerates patches and manifest.json
scripts/check_patches.py           structural validation of all patches
scripts/test-apply.sh              regression suite for apply.sh (synthetic kernel trees)
action.yml                         composite action for use from other repositories
integrations/nongki/               prepared patch-susfs action for NonGKI_Kernel_Build_2nd
manifest.json                      version, commit, checksum and provenance of every patch
targets.json                       upstream branches to mirror; the place to add a series
```

## Requirements

- Linux host or runner with `bash`, `git` (preferred) or GNU `patch`, and `findutils`;
- `python3` (standard library only) for the synchronisation and validation scripts;
- a kernel tree containing `fs/` and `arch/<arch>/configs/`.

## Usage

### Command line

```bash
git clone https://github.com/<owner>/susfs-nomount-patches
cd susfs-nomount-patches

bash apply.sh --root /path/to/kernel --check     # dry run; the series is detected from the Makefile
bash apply.sh --root /path/to/kernel             # apply

bash apply.sh --root /path/to/kernel --no-susfs  # NoMount only; valid for any kernel series
bash apply.sh --list                             # list available series and branches
```

### GitHub Actions

```yaml
- uses: actions/checkout@v4            # kernel tree
- uses: <owner>/susfs-nomount-patches@main
  with:
    root: "."
    series: "auto"                     # default
    # defconfig: arch/arm64/configs/vendor/sdm845-perf_defconfig   # auto-detected when omitted
```

Available inputs: `series`, `root`, `susfs`, `nomount`, `susfs-branch`, `defconfig`,
`upgrade-nomount`, `fuzz`, `three-way`, `check`, `extra-args`.

### Raw patch URLs

Paths are stable, so consumers receive new versions without workflow changes:

```yaml
CUSTOM_PATCH_URLS: >-
  https://raw.githubusercontent.com/<owner>/susfs-nomount-patches/main/4.19/kernel-4.19.patch,
  https://raw.githubusercontent.com/<owner>/susfs-nomount-patches/main/nomount/nomount-v2.3.1.patch
```

The NoMount patch contains files only; the two `fs` hooks must also be installed. This is
provided by a subsequent step:

```yaml
- run: bash apply.sh --root . --hooks-only    # series auto-detected; hooks and defconfig only
```

## Behaviour

`apply.sh` performs the following steps, equivalent to upstream `kernel/setup.sh`:

1. apply the SUSFS patch with `git apply`, or `patch -p1` when no Git checkout is present;
2. apply `<series>/fixups/*.patch` when the directory exists;
3. add `fs/nomount/*`;
4. append `obj-$(CONFIG_NOMOUNT) += nomount/` to `fs/Makefile`;
5. insert `source "fs/nomount/Kconfig"` before the final `endmenu` in `fs/Kconfig`;
6. append the `CONFIG_KSU_SUSFS*` and `CONFIG_NOMOUNT=y` switches to the defconfig.

All steps are idempotent. A tree that already contains `fs/susfs.c` or `fs/nomount/` is detected
and skipped rather than patched twice.

Frequently used options:

| Option | Description |
|---|---|
| `--series <ver>` / `--series auto` | select the kernel series; `auto` reads `VERSION` and `PATCHLEVEL` from the kernel `Makefile` (default) |
| `--susfs-branch <name>` | select the upstream branch when a series provides more than one |
| `--check` | dry run; no files are modified |
| `--no-susfs`, `--no-nomount` | apply only one component |
| `--upgrade-nomount` | replace an existing `fs/nomount/` with the mirrored revision |
| `--hooks-only` | install hooks and defconfig switches only |
| `--3way`, `--fuzz N` | more permissive application modes; see [Portability](#portability) |

### Complete fs/stat.c reference

`fs/stat.c` is the file that most often conflicts, because SUSFS adds an include, extern
declarations and hook bodies inside `generic_fillattr()` / `vfs_getattr()` / `vfs_statx()`.

`stat/<series>/<branch>/` therefore ships the complete post-SUSFS file and the diff that produced it
for every mirrored patch. Compare it with the file in the tree being patched; copy it when the base
matches, or port the marked blocks when it does not.

All mirrored patches use the SUSFS v2.x API: the non-GKI series (4.9–5.4) are pinned to the
`NonGKI_Kernel_Build_2nd` bundle (`SUSFS_VERSION "v2.4.0"`), the GKI series come from
`susfs4ksu`. The references therefore match one API generation; `4.9` ships a block reference only,
because that patch assumes a tree with the `KSTAT_QUERY_FLAGS` backport.
See [`stat/README.md`](stat/README.md).

## Upstream synchronisation

`.github/workflows/sync.yml` runs daily at 04:17 UTC:

1. SUSFS patches are retrieved from the configured source of each series: the
   `NonGKI_Kernel_Build_2nd` bundle for 4.9/4.14/4.19/5.4, and the `kernel_patches/` files of the
   matching branches of `simonpunk/susfs4ksu` for 5.10 and newer;
2. NoMount is retrieved from the latest release tag of `maxsteeel/nomount` (`kernel/src/`);
3. if and only if the content changed, `stat/` is regenerated, the validators run, the result is
   committed and tagged `sync-YYYYMMDD`, and published as a release with every patch and `manifest.json`;
4. otherwise the run performs no write operations.

| Upstream constraint | Handling |
|---|---|
| GitLab rate-limits anonymous clients (`429`, `Retry-After` in minutes) | one short retry, then the GitHub mirror `Zhanfg/susfs4ksu` is used through codeload |
| GitHub anonymous API quota (60 requests per hour) | patches are fetched through codeload and the release tag through a redirect; API calls are best-effort |
| `raw.githubusercontent.com` is unavailable in some networks | irrelevant inside Actions; local use relies on the checkout |

Two operational recommendations:

- configure a `GITLAB_TOKEN` secret with `read_api` scope to avoid rate limiting;
- GitHub suspends scheduled workflows on public repositories after 60 days without activity;
  a manual `Run workflow` once a month prevents this.

## Supported kernel series

| Kernel | Directory / file |
|---|---|
| 4.9 / 4.14 / 4.19 / 5.4 | `4.9/kernel-4.9`, `4.14/kernel-4.14`, `4.19/kernel-4.19`, `5.4/kernel-5.4` |
| 5.10 | `5.10/gki-android12-5.10`, `5.10/gki-android13-5.10` |
| 5.15 | `5.15/gki-android13-5.15`, `5.15/gki-android14-5.15` |
| 6.1 / 6.6 / 6.12 | `6.1/gki-android14-6.1`, `6.6/gki-android15-6.6`, `6.12/gki-android16-6.12` |

All entries use the `.patch` extension.

## Portability

The kernel series is read from the kernel `Makefile`, so no change is required for a different
device or tree:

```bash
bash apply.sh --root /path/to/kernel --check
```

If a patch does not apply, four strategies are available, in ascending order of intervention:

1. `--3way` — three-way merge inside a Git checkout, absorbing line offsets;
2. `--fuzz 1` or `--fuzz 2` — apply with GNU patch and context fuzz;
3. change the source — add a `from` object (`repo`, `ref`, `path`) to the series in `targets.json`;
4. persist a correction — place it in `<series>/fixups/` so that every rebuild includes it.

Two properties should be noted:

- **SUSFS patches are generated against specific kernel trees.** Each patch is produced by diffing a
  particular vendor or ROM tree (for example a CAF or LineageOS sdm845 tree). A vanilla mainline tree
  does not contain the backports those trees carry, so the contexts differ and the hunks are rejected.
  As a reference point, both published 4.19 patches were tested against an unmodified 4.19.325 tree:
  the upstream patch conflicts in `fs/proc/task_mmu.c` and `include/linux/mount.h`, the community
  4.19 port conflicts in `fs/devpts/inode.c` and `fs/open.c`. Any tree that diverges from the patch's
  base behaves the same way; a tree matching the base accepts it.
- **NoMount is independent of the kernel series.** `nomount/nomount-<tag>.patch` applies from 4.4 to
  6.18 because `nomount.c` contains `LINUX_VERSION_CODE` branches. For an unsupported series, use
  `--no-susfs` and apply NoMount only.

## NonGKI_Kernel_Build_2nd integration

In that framework `PATCHES_*` constitutes a **fixup channel**: the framework first applies its own
bundled base patch (`/tmp/Patches/Patch/susfs_patch_to_<ver>.patch`) and only then applies
`PATCHES_SOURCE/<folder>/<name>.patch`. Configuring the four environment variables alone therefore
cannot replace the base patch.

`integrations/nongki/patch-susfs.action.yml` is a modified action that treats the first entry of
`SUSFS_PATCH_FIXED` as the base patch, falling back to the bundled patch when the file is absent
from the source repository. After replacing `.github/workflows/patch-susfs/action.yml` in the build
repository once, each device only requires:

```yaml
PATCHES_SOURCE: "<owner>/susfs-nomount-patches"
PATCHES_BRANCH: "main"
SUSFS_FOLDER_FIXED: "4.19"          # directory
SUSFS_PATCH_FIXED: "kernel-4.19"    # file; comma-separated, additional entries are fixups
```

Constant switches: `SUSFS_ENABLE: "true"` and `SUSFS_FIXED: "true"`.
See [`integrations/nongki/README.md`](integrations/nongki/README.md).

For NoMount, the framework's `NOMOUNT_ENABLE: "true"` already executes upstream `kernel/setup.sh`
and appends `CONFIG_NOMOUNT=y`. This is functionally equivalent to `apply.sh` but does not pin a
revision; disable it and use the action above when a pinned and verified revision is required.

## Trees with existing integration

| Situation | Follows upstream automatically |
|---|---|
| Kernel tree without SUSFS or NoMount | Yes — build against the stable URL or the action |
| Kernel tree that already contains SUSFS or NoMount | No — `apply.sh` detects `fs/susfs.c` and `fs/nomount/` and skips them; this is an idempotency guard, not an upgrade mechanism |

The skip rule and patch applicability are independent: the skip only prevents a second application
of the same component, whereas a failed `git apply` indicates that the tree does not match the base
the patch was generated from. The two cases are distinguishable from the output: `already in tree ...
-> skipped` means the component is present, while `git apply --check failed` or a context mismatch
means the base differs.

- **NoMount** can be upgraded in place:
  `bash apply.sh --root <tree> --no-susfs --upgrade-nomount` replaces `fs/nomount/` as a whole;
  the hooks are not duplicated.
- **SUSFS** should be rebuilt instead. Maintain the tree as a base plus a patch series and replay
  it when upstream changes, recording conflict resolutions under `<series>/fixups/`. SUSFS modifies
  more than twenty core files, and no reliable version-to-version delta exists.

## Verification

```bash
python3 scripts/check_patches.py     # hunk counts, line endings, checksums against manifest.json
bash scripts/test-apply.sh           # apply.sh regression suite on synthetic kernel trees
python3 scripts/sync.py --check      # reports whether upstream has changed
```

The synchronisation workflow runs the first two checks together with `shellcheck` whenever the
content changes, before committing and publishing.

## Adding a kernel series

```jsonc
// targets.json -> susfs.targets
{ "series": "6.18", "branch": "gki-android17-6.18" }
```

```bash
python3 scripts/sync.py --update
git add -A && git commit -m "add 6.18" && git push
```

## Relationship to KernelSU

This repository covers the kernel side only: the `CONFIG_KSU_SUSFS*` and `CONFIG_NOMOUNT` switches
and the code they enable.

- the KernelSU driver (`drivers/kernelsu`) is supplied by the KernelSU sources in use;
- the manager application signature must match the certificate compiled into the kernel;
- NoMount integration adds kernel support only; injecting rules still requires its metamodule.

## License

- `<series>/*.patch` and `nomount/*.patch`: GPL-2.0, mirrored unchanged; provenance and checksums
  are recorded in `manifest.json`;
- `apply.sh`, `scripts/**`, `action.yml` and the workflows: MIT.

See [NOTICE](NOTICE) and [LICENSE](LICENSE).

## Acknowledgements

simonpunk (SUSFS), maxsteeel (NoMount), JackA1ltman (non-GKI patch ecosystem), and the maintainers
of the kernel trees targeted by these patches.
