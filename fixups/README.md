# 4.9 fixups

Small patches applied after the main SUSFS patch (`4.9/kernel-4.9.patch`). `apply.sh` picks every
`*.patch` in this directory up automatically, in file-name order.

| File | Purpose |
|---|---|
| `0001-avc-label-guard.patch` | keeps `bypass_orig_flow:` referenced when the `goto` hunk of `security/selinux/avc.c` did not apply (framework uses `patch -p1 ... || true`, so a failed hunk leaves the label orphaned and clang fails with `-Werror,-Wunused-label`) |

Framework (`NonGKI_Kernel_Build_2nd`) fixup channel — the base patch comes from
`Patches/Patch/susfs_patch_to_4.9.patch`, these files are the fixups:

```yaml
SUSFS_ENABLE: "true"
SUSFS_FIXED: "true"
PATCHES_SOURCE: "<owner>/<patch-repo>"   # must contain 4.9/fixups/0001-avc-label-guard.patch
PATCHES_BRANCH: "main"
SUSFS_FOLDER_FIXED: "4.9/fixups"
SUSFS_PATCH_FIXED: "0001-avc-label-guard"
```

Do **not** put the complete SUSFS patch (`4.9/kernel-4.9.patch`) into `SUSFS_PATCH_FIXED`: the base
patch is already applied, and a second application produces rejects (and, for `avc.c`, an orphan
label).

Note: this fixup only restores compilation. The hunk it guards (`AVC log spoofing`) is still missing
on trees whose `avc.c` differs from the patch base; port the block from `stat/`-style references or a
rebased patch if that feature is required.
