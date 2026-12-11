#!/usr/bin/env bash
# Apply the mirrored SUSFS / NoMount patches to a kernel tree.
#
# Patch-only by design: nothing here needs a kernel source tree in this repo.
# Layout (same idea as JackA1ltman/NonGKI_Kernel_Patches):
#   <series>/<branch>.patch     e.g. 4.19/kernel-4.19.patch, 5.15/gki-android14-5.15.patch
#   <series>/fixups/*.patch     optional per-tree fixes, applied after the main patch
#   nomount/nomount-<tag>.patch NoMount (any kernel version)
# The two NoMount hooks (fs/Makefile, fs/Kconfig) are done with the same edits
# upstream's kernel/setup.sh performs, so no kernel file is vendored.
#
# Usage:
#   ./apply.sh --root ../kernel                      # series auto-detected from Makefile
#   ./apply.sh --series 4.19 --root ../kernel        # or say it explicitly
#   ./apply.sh --root ../kernel --check              # dry run
#   ./apply.sh --root ../kernel --no-susfs           # NoMount only (works on any kernel)
#   ./apply.sh --list                                # which series are available
#
# Options:
#   --root DIR            kernel tree (default: current directory)
#   --series VER|auto     kernel series, e.g. 4.19 / 5.15 (default: auto = read Makefile)
#   --susfs-branch NAME   pick one upstream branch when a series has several
#   --list                print available series / branches and exit
#   --no-susfs            skip SUSFS
#   --no-nomount          skip NoMount
#   --no-fixups           skip <series>/fixups/*.patch
#   --defconfig PATH      defconfig to edit (repeatable, default auto-detect)
#   --no-defconfig        do not touch any defconfig
#   --check               dry run, change nothing
#   --force               apply even if the component already looks integrated
#   --upgrade-nomount     replace an existing fs/nomount/ with the mirrored version
#                         (for trees that already have NoMount built in)
#   --hooks-only          do not apply any patch; only install the fs hooks and
#                         defconfig switches (use after applying the patch yourself)
#   --fuzz N              allow N lines of fuzz (forces GNU patch instead of git apply)
#   --3way                git apply -3 (three-way merge against blob ids; git trees only)

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PATCH_DIR="$HERE"
ROOT="$(pwd)"
SERIES=""
SERIES_SOURCE=""
SUSFS_BRANCH=""
DO_SUSFS=1
DO_NOMOUNT=1
DO_FIXUPS=1
DO_DEFCONFIG=1
CHECK=0
FORCE=0
HOOKS_ONLY=0
UPGRADE_NOMOUNT=0
FUZZ=""
THREE_WAY=0
LIST=0
DEFCONFIGS=()

SUSFS_OPTS=(
  "CONFIG_KSU_SUSFS=y"
  "CONFIG_KSU_SUSFS_SUS_PATH=y"
  "CONFIG_KSU_SUSFS_SUS_MOUNT=y"
  "CONFIG_KSU_SUSFS_SUS_KSTAT=y"
  "CONFIG_KSU_SUSFS_SPOOF_UNAME=y"
  "CONFIG_KSU_SUSFS_OPEN_REDIRECT=y"
  "CONFIG_KSU_SUSFS_SUS_MAP=y"
)
NOMOUNT_OPTS=("CONFIG_NOMOUNT=y")

die()  { echo "error: $*" >&2; exit 1; }
info() { echo "  $*"; }

usage() {
  awk 'NR > 1 && /^set -euo/ { exit } NR > 1 { sub(/^# ?/, ""); print }' "${BASH_SOURCE[0]}"
  exit 0
}


while [ $# -gt 0 ]; do
  case "$1" in
    --root)          ROOT="${2:?--root needs a value}"; shift 2 ;;
    --series)        SERIES="${2:?--series needs a value}"; shift 2 ;;
    --susfs-branch)  SUSFS_BRANCH="${2:?--susfs-branch needs a value}"; shift 2 ;;
    --no-susfs)      DO_SUSFS=0; shift ;;
    --no-nomount)    DO_NOMOUNT=0; shift ;;
    --no-fixups)     DO_FIXUPS=0; shift ;;
    --defconfig)     DEFCONFIGS+=("${2:?--defconfig needs a value}"); shift 2 ;;
    --no-defconfig)  DO_DEFCONFIG=0; shift ;;
    --check)         CHECK=1; shift ;;
    --force)         FORCE=1; shift ;;
    --hooks-only)    HOOKS_ONLY=1; shift ;;
    --upgrade-nomount) UPGRADE_NOMOUNT=1; shift ;;
    --fuzz)          FUZZ="${2:?--fuzz needs a value}"; shift 2 ;;
    --3way)          THREE_WAY=1; shift ;;
    --list)          LIST=1; shift ;;
    -h|--help)       usage ;;
    *)               die "unknown option: $1 (see --help)" ;;
  esac
done

vsort() { sort -V 2>/dev/null || sort; }

available_series() {
  for d in "$PATCH_DIR"/[0-9]*/; do
    [ -d "$d" ] && basename "$d"
  done | vsort
}

available_branches() {
  for f in "$PATCH_DIR/$1"/*.patch; do
    [ -f "$f" ] && basename "$f" .patch
  done | sort
}

latest_nomount() {
  for f in "$PATCH_DIR"/nomount/nomount-*.patch; do
    [ -f "$f" ] && basename "$f"
  done | vsort | tail -1
}

if [ "$LIST" = 1 ]; then
  echo "series   branches"
  for s in $(available_series); do
    echo "$s       $(available_branches "$s" | tr '\n' ' ')"
  done
  echo
  echo "NoMount (any series): $(latest_nomount)"
  exit 0
fi

ROOT="$(cd "$ROOT" && pwd)"
[ -d "$ROOT/fs" ] || die "$ROOT does not look like a kernel tree (no fs/)"

# series: explicit value or auto-detect from the kernel Makefile
if [ -z "$SERIES" ] || [ "$SERIES" = "auto" ]; then
  kmake="$ROOT/Makefile"
  [ -f "$kmake" ] || die "no $kmake; pass --series explicitly"
  kv="$(awk -F= '/^VERSION[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); print $2; exit}' "$kmake")"
  kp="$(awk -F= '/^PATCHLEVEL[[:space:]]*=/{gsub(/[[:space:]]/,"",$2); print $2; exit}' "$kmake")"
  if [ -z "$kv" ] || [ -z "$kp" ]; then
    die "cannot read VERSION/PATCHLEVEL from $kmake; pass --series"
  fi
  SERIES="$kv.$kp"
  SERIES_SOURCE="auto-detected from Makefile"
fi

has_git=0
if [ -d "$ROOT/.git" ] && command -v git >/dev/null 2>&1; then has_git=1; fi
command -v patch >/dev/null 2>&1 || [ "$has_git" = 1 ] || die "need either git (in a checkout) or patch"

apply_one() {
  local patch_file="$1"
  local fuzz_args=()
  [ -n "$FUZZ" ] && fuzz_args=(-F "$FUZZ")
  [ -f "$patch_file" ] || die "patch not found: $patch_file"

  # --fuzz needs GNU patch; git apply has no fuzz knob
  if [ "$has_git" = 1 ] && [ -z "$FUZZ" ]; then
    local git_args=(apply --whitespace=nowarn)
    [ "$THREE_WAY" = 1 ] && git_args+=(-3)
    if [ "$CHECK" = 1 ]; then
      git -C "$ROOT" "${git_args[@]}" --check "$patch_file" || die "git apply --check failed: $(basename "$patch_file")"
      info "ok (dry run) $(basename "$patch_file")"
    else
      git -C "$ROOT" "${git_args[@]}" "$patch_file" || die "git apply failed: $(basename "$patch_file")"
      info "ok $(basename "$patch_file")"
    fi
  else
    if [ "$CHECK" = 1 ]; then
      patch -d "$ROOT" -p1 --forward --batch --dry-run "${fuzz_args[@]}" -i "$patch_file" >/dev/null \
        || die "patch --dry-run failed: $(basename "$patch_file")"
      info "ok (dry run) $(basename "$patch_file")"
    else
      patch -d "$ROOT" -p1 --forward --batch "${fuzz_args[@]}" -i "$patch_file" >/dev/null \
        || die "patch failed: $(basename "$patch_file")"
      info "ok $(basename "$patch_file")"
    fi
  fi
}

echo "kernel tree : $ROOT"
echo "series      : $SERIES${SERIES_SOURCE:+ ($SERIES_SOURCE)}"

# ------------------------------------------------------------------ SUSFS ----
if [ "$DO_SUSFS" = 1 ] && [ "$HOOKS_ONLY" != 1 ]; then
  series_dir="$PATCH_DIR/$SERIES"
  if [ ! -d "$series_dir" ]; then
    die "no SUSFS patches for series '$SERIES'; available: $(available_series | tr '\n' ' ')(use --no-susfs for a NoMount-only run)"
  fi
  mapfile -t susfs_hits < <(find "$series_dir" -maxdepth 1 -name '*.patch' -type f | sort)
  [ "${#susfs_hits[@]}" -gt 0 ] || die "no *.patch in $series_dir"

  if [ "${#susfs_hits[@]}" -gt 1 ]; then
    if [ -z "$SUSFS_BRANCH" ]; then
      echo "available branches for $SERIES:" >&2
      for f in "${susfs_hits[@]}"; do echo "  $(basename "$f" .patch)" >&2; done
      die "series $SERIES has several branches; pass --susfs-branch"
    fi
    chosen="$series_dir/$SUSFS_BRANCH.patch"
    [ -f "$chosen" ] || die "no such branch: $SUSFS_BRANCH"
    susfs_hits=("$chosen")
  fi

  if [ "$FORCE" != 1 ] && { [ -f "$ROOT/fs/susfs.c" ] || [ -f "$ROOT/include/linux/susfs.h" ]; }; then
    echo
    echo "[SUSFS] already in tree (fs/susfs.c present) -> skipped"
  else
    echo
    echo "[SUSFS] $(basename "${susfs_hits[0]}")"
    apply_one "${susfs_hits[0]}"
  fi
fi

# ---------------------------------------------------------------- fixups -----
if [ "$DO_FIXUPS" = 1 ] && [ "$HOOKS_ONLY" != 1 ]; then
  fixup_dir="$PATCH_DIR/$SERIES/fixups"
  if [ -d "$fixup_dir" ]; then
    mapfile -t fixups < <(find "$fixup_dir" -maxdepth 1 -name '*.patch' -type f | sort)
    if [ "${#fixups[@]}" -gt 0 ]; then
      echo
      echo "[fixups] $SERIES (${#fixups[@]} patch(es))"
      for f in "${fixups[@]}"; do apply_one "$f"; done
    fi
  fi
fi

# --------------------------------------------------------------- NoMount -----
if [ "$DO_NOMOUNT" = 1 ]; then
  if [ "$HOOKS_ONLY" = 1 ]; then
    echo
    echo "[NoMount] hooks only (no patch applied)"
  else
    mapfile -t nm_hits < <(find "$PATCH_DIR/nomount" -maxdepth 1 -name 'nomount-*.patch' -type f 2>/dev/null | sort -V || true)
    [ "${#nm_hits[@]}" -gt 0 ] || die "no nomount/nomount-*.patch"
    nm_patch="${nm_hits[${#nm_hits[@]}-1]}"

    skip_patch=0
    if [ "$UPGRADE_NOMOUNT" = 1 ] && [ -d "$ROOT/fs/nomount" ]; then
      if [ "$CHECK" = 1 ]; then
        echo
        echo "[NoMount] would replace fs/nomount/ with $(basename "$nm_patch") (--check)"
        skip_patch=1
      else
        echo
        echo "[NoMount] upgrading: replacing fs/nomount/ with $(basename "$nm_patch" .patch)"
        rm -rf "$ROOT/fs/nomount"
      fi
    elif [ "$FORCE" != 1 ] && [ -f "$ROOT/fs/nomount/nomount.c" ]; then
      echo
      echo "[NoMount] already in tree (fs/nomount/) -> patch skipped (use --upgrade-nomount to replace)"
      skip_patch=1
    fi

    if [ "$skip_patch" != 1 ]; then
      echo
      echo "[NoMount] $(basename "$nm_patch")"
      apply_one "$nm_patch"
    fi
  fi

  [ -d "$ROOT/fs/nomount" ] || echo "  warn: fs/nomount/ is missing - install the patch first"

  if [ "$CHECK" = 1 ]; then
    echo "  skip fs hooks (--check)"
  else
    makefile="$ROOT/fs/Makefile"
    kconfig="$ROOT/fs/Kconfig"
    if [ ! -f "$makefile" ] || [ ! -f "$kconfig" ]; then
      die "$ROOT/fs lacks Makefile/Kconfig"
    fi

    if grep -q nomount "$makefile"; then
      info "skip fs/Makefile already hooks nomount"
    else
      # quoted heredoc: $() below is literal kernel Makefile syntax, not shell
      cat >> "$makefile" <<'EOF'

obj-$(CONFIG_NOMOUNT) += nomount/
EOF
      info "ok fs/Makefile: added the nomount/ hook"
    fi

    if grep -q 'source "fs/nomount/Kconfig"' "$kconfig"; then
      info "skip fs/Kconfig already sources nomount"
    else
      last_endmenu="$(grep -n '^endmenu' "$kconfig" | tail -n 1 | cut -d: -f1)"
      [ -n "$last_endmenu" ] || die "fs/Kconfig has no endmenu line"
      awk -v ln="$last_endmenu" 'NR==ln { print "source \"fs/nomount/Kconfig\"" } { print }' \
        "$kconfig" > "$kconfig.tmp" && mv "$kconfig.tmp" "$kconfig"
      info 'ok fs/Kconfig += source "fs/nomount/Kconfig"'
    fi
  fi

  # ------------------------------------------------------------ defconfig ---
  if [ "$DO_DEFCONFIG" = 1 ]; then
    if [ "${#DEFCONFIGS[@]}" -eq 0 ]; then
      for cand in \
        "$ROOT/arch/arm64/configs/polaris_defconfig" \
        "$ROOT/arch/arm64/configs/vendor/sdm845-perf_defconfig" \
        "$ROOT/arch/arm64/configs/vendor/xiaomi/polaris_defconfig"; do
        if [ -f "$cand" ]; then
          DEFCONFIGS+=("$cand")
          break
        fi
      done
      if [ "${#DEFCONFIGS[@]}" -eq 0 ]; then
        while IFS= read -r f; do DEFCONFIGS+=("$f"); break; done \
          < <(find "$ROOT/arch/arm64/configs" -maxdepth 1 -name '*defconfig' 2>/dev/null | sort)
      fi
    fi

    if [ "${#DEFCONFIGS[@]}" -eq 0 ]; then
      echo "  warn: no defconfig found; add the Kconfig switches yourself"
    fi

    opts=()
    if [ "$DO_SUSFS" = 1 ]; then
      opts+=("${SUSFS_OPTS[@]}")
    fi
    opts+=("${NOMOUNT_OPTS[@]}")

    for dc in "${DEFCONFIGS[@]}"; do
      [ -f "$dc" ] || die "defconfig not found: $dc"
      if [ "$CHECK" = 1 ]; then
        echo "  skip $(basename "$dc") (--check)"
        continue
      fi
      added=0
      for opt in "${opts[@]}"; do
        key="${opt%%=*}"
        if ! grep -q "^${key}=" "$dc"; then
          printf '%s\n' "$opt" >> "$dc"
          added=$((added + 1))
        fi
      done
      if [ "$added" -gt 0 ]; then
        info "ok $(basename "$dc"): +$added option(s)"
      else
        info "skip $(basename "$dc"): already configured"
      fi
    done
  fi
fi

echo
echo "done$([ "$CHECK" = 1 ] && echo ' (dry run)')"
