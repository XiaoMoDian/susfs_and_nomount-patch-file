#!/usr/bin/env bash
# Regression test for apply.sh - builds throw-away fake kernel trees, no kernel
# source needed. Run it after changing apply.sh or regenerating patches:
#
#   bash scripts/test-apply.sh
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

mk_tree() {
  local dir="$1" gitmode="${2:-}"
  mkdir -p "$dir/fs" "$dir/arch/arm64/configs"
  # quoted heredoc: $() below is literal kernel Makefile syntax, not shell
  cat > "$dir/fs/Makefile" <<'EOF'
obj-y += foo/
obj-$(CONFIG_EFIVAR_FS) += efivarfs/
EOF
  printf 'menu "File systems"\n\nsource "fs/nls/Kconfig"\n\nendmenu\n' > "$dir/fs/Kconfig"
  printf 'CONFIG_ARM64=y\n' > "$dir/arch/arm64/configs/polaris_defconfig"
  if [ "$gitmode" = git ]; then
    ( cd "$dir" && git init -q . && git add -A \
      && git -c user.email=t@t -c user.name=t commit -qm base )
  fi
}

echo "== 0. --help"
bash "$REPO/apply.sh" --help | head -8

echo
echo "== 1. git tree, NoMount only, real run"
T1="$WORK/t1"; mk_tree "$T1" git
bash "$REPO/apply.sh" --series 4.19 --root "$T1" --no-susfs 2>&1 | grep -v '^warning' || true
[ "$(find "$T1/fs/nomount" -maxdepth 1 -type f | wc -l)" -eq 4 ] || { echo "FAIL: fs/nomount files"; exit 1; }
[ "$(grep -c nomount "$T1/fs/Makefile")" -eq 1 ] || { echo "FAIL: Makefile hook"; exit 1; }
[ "$(grep -c 'fs/nomount/Kconfig' "$T1/fs/Kconfig")" -eq 1 ] || { echo "FAIL: Kconfig hook"; exit 1; }
[ "$(grep -c NOMOUNT "$T1/arch/arm64/configs/polaris_defconfig")" -eq 1 ] || { echo "FAIL: defconfig"; exit 1; }
echo "ok: files + 2 hooks + defconfig"

echo
echo "== 2. second run must not duplicate anything"
bash "$REPO/apply.sh" --series 4.19 --root "$T1" --no-susfs >/dev/null
[ "$(grep -c nomount "$T1/fs/Makefile")" -eq 1 ] || { echo "FAIL: duplicated Makefile hook"; exit 1; }
[ "$(grep -c 'fs/nomount/Kconfig' "$T1/fs/Kconfig")" -eq 1 ] || { echo "FAIL: duplicated Kconfig hook"; exit 1; }
[ "$(grep -c NOMOUNT "$T1/arch/arm64/configs/polaris_defconfig")" -eq 1 ] || { echo "FAIL: duplicated defconfig"; exit 1; }
echo "ok: idempotent"

echo
echo "== 3. non-git tree + --check must change nothing"
T2="$WORK/t2"; mk_tree "$T2"
bash "$REPO/apply.sh" --series 4.19 --root "$T2" --no-susfs --check >/dev/null
[ ! -d "$T2/fs/nomount" ] || { echo "FAIL: dry run wrote files"; exit 1; }
[ "$(grep -c NOMOUNT "$T2/arch/arm64/configs/polaris_defconfig" || true)" -eq 0 ] || { echo "FAIL: dry run edited defconfig"; exit 1; }
echo "ok: dry run is read-only"

echo
echo "== 4. non-git tree, real run (patch -p1 path)"
bash "$REPO/apply.sh" --series 4.19 --root "$T2" --no-susfs >/dev/null
[ "$(find "$T2/fs/nomount" -maxdepth 1 -type f | wc -l)" -eq 4 ] || { echo "FAIL: patch -p1 path"; exit 1; }
echo "ok: gnu patch path"

echo
echo "== 5. ambiguous series must ask for --susfs-branch"
T3="$WORK/t3"; mk_tree "$T3" git
if bash "$REPO/apply.sh" --series 5.10 --root "$T3" --no-nomount >/dev/null 2>&1; then
  echo "FAIL: should have refused"; exit 1
fi
echo "ok: refuses and lists branches"

echo
echo "== 6. explicit --susfs-branch picks that file"
if bash "$REPO/apply.sh" --series 5.10 --susfs-branch gki-android13-5.10 \
      --root "$T3" --no-nomount --check >"$WORK/out6" 2>&1; then
  echo "FAIL: patch should not apply to a fake tree"; exit 1
fi
grep -q '\[SUSFS\] gki-android13-5.10.patch' "$WORK/out6" || { echo "FAIL: wrong patch picked"; exit 1; }
echo "ok: picked gki-android13-5.10.patch"

echo
echo "== 7. per-series fixups are applied in order"
T4="$WORK/t4"; mk_tree "$T4" git
mkdir -p "$REPO/4.19/fixups"
cat > "$REPO/4.19/fixups/0001-test.patch" <<'EOF'
diff --git a/fs/Makefile b/fs/Makefile
--- a/fs/Makefile
+++ b/fs/Makefile
@@ -1,2 +1,3 @@
 obj-y += foo/
 obj-$(CONFIG_EFIVAR_FS) += efivarfs/
+obj-y += fixup/
EOF
bash "$REPO/apply.sh" --series 4.19 --root "$T4" --no-susfs --no-nomount --no-defconfig >/dev/null
rm -rf "$REPO/4.19/fixups"
[ "$(grep -c 'obj-y += fixup/' "$T4/fs/Makefile")" -eq 1 ] || { echo "FAIL: fixup not applied"; exit 1; }
echo "ok: fixups applied"

echo
echo "== 8. --hooks-only after a manual patch application"
T5="$WORK/t5"; mk_tree "$T5" git
( cd "$T5" && git apply --whitespace=nowarn "$REPO/nomount/nomount-v2.3.1.patch" )
bash "$REPO/apply.sh" --series 4.19 --root "$T5" --hooks-only >/dev/null
[ "$(grep -c nomount "$T5/fs/Makefile")" -eq 1 ] || { echo "FAIL: hooks-only Makefile"; exit 1; }
[ "$(grep -c NOMOUNT "$T5/arch/arm64/configs/polaris_defconfig")" -eq 1 ] || { echo "FAIL: hooks-only defconfig"; exit 1; }
echo "ok: hooks-only"

echo
echo "== 9. bad series must fail clearly"
if bash "$REPO/apply.sh" --series 3.10 --root "$T1" >/dev/null 2>&1; then
  echo "FAIL: should have failed"; exit 1
fi
echo "ok: clear error for unknown series"

echo
echo "== 10. --upgrade-nomount replaces an already integrated fs/nomount/"
T6="$WORK/t6"; mk_tree "$T6" git
bash "$REPO/apply.sh" --series 4.19 --root "$T6" --no-susfs >/dev/null
echo "/* local hack */" >> "$T6/fs/nomount/nomount.c"
bash "$REPO/apply.sh" --series 4.19 --root "$T6" --no-susfs >/dev/null
grep -q 'local hack' "$T6/fs/nomount/nomount.c" || { echo "FAIL: plain run should skip"; exit 1; }
bash "$REPO/apply.sh" --series 4.19 --root "$T6" --no-susfs --upgrade-nomount >/dev/null
if grep -q 'local hack' "$T6/fs/nomount/nomount.c"; then echo "FAIL: upgrade did not replace files"; exit 1; fi
[ "$(find "$T6/fs/nomount" -maxdepth 1 -type f | wc -l)" -eq 4 ] || { echo "FAIL: file count after upgrade"; exit 1; }
[ "$(grep -c nomount "$T6/fs/Makefile")" -eq 1 ] || { echo "FAIL: hook duplicated by upgrade"; exit 1; }
echo "ok: replaced files, hooks still single"

echo
echo "== 11. --upgrade-nomount --check is read-only"
echo "/* marker */" >> "$T6/fs/nomount/nomount.h"
bash "$REPO/apply.sh" --series 4.19 --root "$T6" --no-susfs --upgrade-nomount --check >/dev/null
grep -q 'marker' "$T6/fs/nomount/nomount.h" || { echo "FAIL: --check modified the tree"; exit 1; }
echo "ok: dry run kept local edits"

echo
echo "== 12. --series auto reads VERSION/PATCHLEVEL from the kernel Makefile"
T7="$WORK/t7"; mk_tree "$T7" git
cat > "$T7/Makefile" <<'EOF'
VERSION = 4
PATCHLEVEL = 19
SUBLEVEL = 325
EOF
bash "$REPO/apply.sh" --root "$T7" --no-susfs >"$WORK/out12" 2>&1
grep -q 'series      : 4.19 (auto-detected from Makefile)' "$WORK/out12" \
  || { echo "FAIL: auto-detect"; cat "$WORK/out12"; exit 1; }
echo "ok: detected 4.19"

echo
echo "== 13. --list prints available series and branches"
bash "$REPO/apply.sh" --list >"$WORK/out13"
grep -q '^4.19 ' "$WORK/out13" || { echo "FAIL: 4.19 missing from --list"; exit 1; }
grep -q 'kernel-4.19' "$WORK/out13" || { echo "FAIL: branch missing from --list"; exit 1; }
echo "ok: $(grep -c . "$WORK/out13") lines"

echo
echo "== 14. unsupported series fails and names what is available"
T8="$WORK/t8"; mk_tree "$T8" git
printf 'VERSION = 3\nPATCHLEVEL = 10\n' > "$T8/Makefile"
if bash "$REPO/apply.sh" --root "$T8" >"$WORK/out14" 2>&1; then
  echo "FAIL: should have failed"; exit 1
fi
grep -q 'available: 4.9' "$WORK/out14" || { echo "FAIL: no hint in error"; cat "$WORK/out14"; exit 1; }
echo "ok: refused 3.10 and listed alternatives"

echo
echo "== 15. --fuzz lets a slightly-off patch through (git apply would refuse)"
T9="$WORK/t9"; mk_tree "$T9" git
mkdir -p "$REPO/4.19/fixups"
cat > "$REPO/4.19/fixups/0002-offset.patch" <<'EOF'
diff --git a/fs/Makefile b/fs/Makefile
--- a/fs/Makefile
+++ b/fs/Makefile
@@ -1,2 +1,3 @@
 obj-y += bar/
 obj-$(CONFIG_EFIVAR_FS) += efivarfs/
+obj-y += fuzzfix/
EOF
if bash "$REPO/apply.sh" --series 4.19 --root "$T9" --no-susfs --no-nomount --no-defconfig >/dev/null 2>&1; then
  echo "FAIL: git apply should have refused the bad context"; rm -rf "$REPO/4.19/fixups"; exit 1
fi
bash "$REPO/apply.sh" --series 4.19 --root "$T9" --no-susfs --no-nomount --no-defconfig --fuzz 2 >/dev/null
rm -rf "$REPO/4.19/fixups"
grep -q 'obj-y += fuzzfix/' "$T9/fs/Makefile" || { echo "FAIL: fuzz apply"; exit 1; }
echo "ok: refused without fuzz, applied with --fuzz 2"

echo
echo "ALL TESTS PASSED"
