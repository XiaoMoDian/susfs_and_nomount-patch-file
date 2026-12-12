#!/usr/bin/env bash
# Verify that a built kernel really contains SUSFS / NoMount.
#
# Usage:
#   bash verify-config.sh <kernel-tree> [Image path]
#
# Reads the embedded config with the kernel's own scripts/extract-ikconfig and
# fails when the expected switches are absent. Intended to run after the build
# step, before packaging or flashing.

set -euo pipefail

TREE="${1:?usage: verify-config.sh <kernel-tree> [Image path]}"
IMG="${2:-}"

if [ -z "$IMG" ]; then
  for cand in arch/arm64/boot/Image arch/arm64/boot/Image.gz arch/arm64/boot/Image.gz-dtb; do
    [ -f "$TREE/$cand" ] || continue
    case "$cand" in
      *.gz) gunzip -c "$TREE/$cand" > /tmp/Image.verify && IMG=/tmp/Image.verify ;;
      *)    IMG="$TREE/$cand" ;;
    esac
    break
  done
fi
if [ -z "$IMG" ] || [ ! -f "$IMG" ]; then
  echo "error: no Image found under $TREE"
  exit 1
fi

CFG="$(bash "$TREE/scripts/extract-ikconfig" "$IMG" 2>/dev/null || true)"
if [ -z "$CFG" ]; then
  echo "error: extract-ikconfig produced no output (IKCONFIG missing?)"
  exit 1
fi

echo "---- KSU / NoMount related switches ----"
printf '%s\n' "$CFG" | grep -E 'CONFIG_(KSU|NOMOUNT)' || echo "(none)"
echo "-----------------------------------------"

fail=0
printf '%s\n' "$CFG" | grep -q '^CONFIG_NOMOUNT=y' || { echo "error: CONFIG_NOMOUNT is not enabled"; fail=1; }
printf '%s\n' "$CFG" | grep -q '^CONFIG_KSU_SUSFS=y' || { echo "error: CONFIG_KSU_SUSFS is not enabled"; fail=1; }
printf '%s\n' "$CFG" | grep -q '^CONFIG_KSU=' || { echo "error: CONFIG_KSU is not enabled"; fail=1; }

if [ "$fail" -ne 0 ]; then
  echo
  echo "The kernel compiled, but the switches above are missing. Common causes:"
  echo "  - the SUSFS patch did not apply (check 'patch' output for *.rej)"
  echo "  - the defconfig lines were dropped by 'make olddefconfig'"
  echo "  - SUSFS_ENABLE / apply.sh did not run for this kernel version"
  exit 1
fi

echo "ok: CONFIG_KSU, CONFIG_KSU_SUSFS and CONFIG_NOMOUNT are enabled"
