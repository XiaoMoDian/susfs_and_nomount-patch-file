#!/usr/bin/env python3
"""Mirror upstream SUSFS / NoMount into ready-to-apply kernel patches.

This repo holds *patches only* - no kernel sources, no anchor files, no build tree.

Sources (see targets.json):
  * SUSFS   -> gitlab.com/simonpunk/susfs4ksu, one branch per kernel series.
               The branch's kernel_patches/*_add_susfs_in_*.patch is mirrored as-is.
               GitLab throttles anonymous IPs (HTTP 429 with Retry-After in minutes)
               and is often unreachable from CN, so on failure we fall back to a
               GitHub mirror repo (plain codeload tarball, no API quota involved).
  * NoMount -> github.com/maxsteeel/nomount, latest release tag.
               kernel/src/* becomes a "new files" patch (fs/nomount/*). The two
               fs/Makefile + fs/Kconfig hooks are done by apply.sh, exactly like
               upstream's kernel/setup.sh does - so no kernel file has to be
               vendored here.

Outputs (flat layout, same idea as JackA1ltman/NonGKI_Kernel_Patches):
  <series>/<branch>.patch              e.g. 4.19/kernel-4.19.patch
  <series>/fixups/*.patch              optional per-tree fixes (never touched by sync)
  nomount/nomount-<tag>.patch
  manifest.json                          (provenance + sha256 for everything)

Usage:
  python3 scripts/sync.py --update     # refresh <series>/ + manifest.json
  python3 scripts/sync.py --check      # exit 1 if upstream moved

Standard library only; no API token required (one is still honoured if present).
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import hashlib
import http.client
import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHES_DIR = ROOT
MANIFEST = ROOT / "manifest.json"
CONFIG = ROOT / "targets.json"
UA = "susfs-nomount-patches/2.0"

DELAY = 1.5          # seconds between GitLab requests
RETRIES = 3
DRY_RUN = False      # --check: compute everything, write nothing


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def _headers(url: str) -> dict:
    h = {"User-Agent": UA, "Accept": "*/*"}
    gh = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if gh and "api.github.com" in url:
        h["Authorization"] = f"Bearer {gh}"
    gl = os.environ.get("GITLAB_TOKEN")
    if gl and "gitlab.com" in url:
        h["PRIVATE-TOKEN"] = gl
    return h


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def http_get(url: str, timeout: int = 180) -> bytes:
    """GET with bounded retry/backoff (429 -> one short retry, then give up)."""
    delay = 10.0
    last: Exception | None = None
    for attempt in range(RETRIES):
        req = urllib.request.Request(url, headers=_headers(url))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code == 429:
                if attempt >= 1:
                    raise
                wait = min(float(exc.headers.get("Retry-After") or 5), 10.0)
                print(f"  .. HTTP 429, one more try in {wait:.0f}s", file=sys.stderr)
                time.sleep(wait)
                continue
            if exc.code not in (500, 502, 503, 504) or attempt == RETRIES - 1:
                raise
            print(f"  .. HTTP {exc.code}, retrying in {delay:.0f}s", file=sys.stderr)
            time.sleep(delay)
            delay = min(delay * 2, 30)
        except urllib.error.URLError as exc:
            last = exc
            if attempt == RETRIES - 1:
                raise
            print(f"  .. network error ({exc.reason}), retrying in {delay:.0f}s", file=sys.stderr)
            time.sleep(delay)
            delay = min(delay * 2, 30)
    raise RuntimeError(f"giving up on {url}: {last}")


def http_json(url: str, timeout: int = 180):
    return json.loads(http_get(url, timeout).decode("utf-8"))


def gh_json(path: str):
    return http_json("https://api.github.com" + path)


# ---- gitlab -----------------------------------------------------------------
def gitlab_tree(api: str, project: str, path: str, ref: str):
    q = urllib.parse.urlencode({"ref": ref, "path": path, "per_page": 100})
    data = http_json(f"{api}/projects/{project}/repository/tree?{q}")
    time.sleep(DELAY)
    return data


def gitlab_raw(api: str, project: str, path: str, ref: str) -> bytes:
    q = urllib.parse.quote(path, safe="")
    r = urllib.parse.quote(ref, safe="")
    data = http_get(f"{api}/projects/{project}/repository/files/{q}/raw?ref={r}")
    time.sleep(DELAY)
    return data


def gitlab_branch(api: str, project: str, branch: str):
    r = urllib.parse.quote(branch, safe="")
    data = http_json(f"{api}/projects/{project}/repository/branches/{r}")
    time.sleep(DELAY)
    return data


# ---- github (no API quota needed) -------------------------------------------
def github_latest_tag(repo: str) -> str:
    """Resolve /releases/latest via the redirect, keeping API calls out of the way."""
    opener = urllib.request.build_opener(_NoRedirect)
    location = ""
    last: Exception | None = None
    for attempt in range(3):
        req = urllib.request.Request(f"https://github.com/{repo}/releases/latest", headers=_headers("https://github.com"))
        try:
            resp = opener.open(req, timeout=60)
            location = resp.headers.get("Location") or ""
            break
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location") or ""
            break
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            last = exc
            time.sleep(5 * (attempt + 1))
    if "/releases/tag/" in location:
        return urllib.parse.unquote(location.rsplit("/releases/tag/", 1)[1])
    if last is not None:
        raise last
    return gh_json(f"/repos/{repo}/releases/latest")["tag_name"]


def github_tag_commit(repo: str, tag: str) -> str | None:
    try:
        ref = gh_json(f"/repos/{repo}/git/ref/tags/{urllib.parse.quote(tag, safe='')}")
        sha = ref["object"]["sha"]
        if ref["object"]["type"] == "tag":
            sha = gh_json(f"/repos/{repo}/git/tags/{sha}")["object"]["sha"]
        return sha
    except Exception:  # noqa: BLE001 - quota/offline: provenance is nice-to-have
        return None


def codeload_tarball(repo: str, kind: str, ref: str) -> bytes:
    """kind: heads|tags. Only for small repos (read in memory)."""
    url = f"https://codeload.github.com/{repo}/tar.gz/refs/{kind}/{urllib.parse.quote(ref, safe='')}"
    return http_get(url, timeout=300)


def tar_files(data: bytes) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for member in tf.getmembers():
            if member.isfile():
                fh = tf.extractfile(member)
                if fh is not None:
                    out[member.name] = fh.read()
    return out


# --------------------------------------------------------------------------- #
# Patch helpers
# --------------------------------------------------------------------------- #
def _text(data: bytes) -> str:
    t = data.decode("utf-8", "replace")
    return t if t.endswith("\n") else t + "\n"


def new_file_diff(relpath: str, text: str) -> str:
    out = [f"diff --git a/{relpath} b/{relpath}\n", "new file mode 100644\n"]
    out.extend(
        difflib.unified_diff(
            [], text.splitlines(keepends=True), fromfile="/dev/null", tofile=f"b/{relpath}", n=3
        )
    )
    return "".join(out)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def patch_meta(text: str) -> dict:
    raw = text.encode()
    return {
        "sha256": sha256(raw),
        "bytes": len(raw),
        "files": sorted(set(re.findall(r"^diff --git a/(\S+) b/", text, re.M))),
    }


def write(path: Path, text: str) -> dict:
    data = text.encode()
    if not DRY_RUN:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return {"path": str(path.relative_to(ROOT)).replace("\\", "/"), "sha256": sha256(data), "bytes": len(data)}


# --------------------------------------------------------------------------- #
# SUSFS
# --------------------------------------------------------------------------- #
def sync_susfs(cfg: dict, previous: dict | None = None) -> dict:
    s = cfg["susfs"]
    api, project, pattern = s["api"], s["project"], re.compile(s["patch_pattern"])
    mirror = s.get("mirror") or {}
    prev = {(p["series"], p["branch"]): p for p in (previous or {}).get("patches", [])}
    result = {
        "project": s["project_path"],
        "source": f"https://gitlab.com/{s['project_path']}",
        "mirror": mirror.get("repo"),
        "patches": [],
        "errors": [],
    }
    state = {"gitlab": True}

    def from_gitlab(branch: str):
        listing = gitlab_tree(api, project, "kernel_patches", branch)
        names = sorted(e["name"] for e in listing if e["type"] == "blob" and pattern.match(e["name"]))
        if not names:
            raise RuntimeError("no *_add_susfs_in_*.patch in kernel_patches/")
        name = names[-1]
        raw = gitlab_raw(api, project, f"kernel_patches/{name}", branch)
        info = gitlab_branch(api, project, branch)
        return name, raw, info["commit"]["id"], info["commit"]["committed_date"], "gitlab"

    def from_mirror(branch: str):
        files = tar_files(codeload_tarball(mirror["repo"], "heads", branch))
        cands = sorted(k for k in files if "/kernel_patches/" in k and pattern.match(k.rsplit("/", 1)[1]))
        if not cands:
            raise RuntimeError(f"mirror {mirror['repo']} has no susfs patch on {branch}")
        key = cands[-1]
        return key.rsplit("/", 1)[1], files[key], None, None, f"github-mirror:{mirror['repo']}"

    def from_pinned(spec: dict):
        """Take the patch from an explicit repo@ref (e.g. a maintained 4.19 port)."""
        repo, ref, path = spec["repo"], spec["ref"], spec["path"]
        files: dict[str, bytes] = {}
        last: Exception | None = None
        for kind in ("heads", "tags"):
            try:
                files = tar_files(codeload_tarball(repo, kind, ref))
                break
            except Exception as exc:  # noqa: BLE001
                last = exc
        if not files:
            raise RuntimeError(f"pinned source {repo}@{ref} unreachable: {last}")
        hit = [k for k in files if k == path or k.endswith("/" + path)]
        if not hit:
            raise RuntimeError(f"{path} not found in {repo}@{ref}")
        return path.rsplit("/", 1)[-1], files[hit[0]], None, None, f"pinned:{repo}@{ref}"

    for target in s["targets"]:
        series, branch = target["series"], target["branch"]
        try:
            if target.get("from"):
                name, raw, commit, cdate, via = from_pinned(target["from"])
            elif state["gitlab"]:
                try:
                    name, raw, commit, cdate, via = from_gitlab(branch)
                except (urllib.error.URLError, urllib.error.HTTPError, RuntimeError) as exc:
                    if not mirror:
                        raise
                    print(f"[susfs] gitlab unavailable ({exc}) -> mirror {mirror['repo']}", file=sys.stderr)
                    state["gitlab"] = False
                    name, raw, commit, cdate, via = from_mirror(branch)
            else:
                name, raw, commit, cdate, via = from_mirror(branch)
        except (urllib.error.URLError, urllib.error.HTTPError, RuntimeError) as exc:
            kept = prev.get((series, branch))
            if kept and (ROOT / kept["path"]).exists():
                print(f"[susfs] {series:<5} {branch:<24} unavailable ({exc}), keeping mirrored copy")
                result["patches"].append(kept)
                result["errors"].append(f"{series}/{branch}: {exc}")
                continue
            raise SystemExit(f"[susfs] {series} ({branch}) failed: {exc}") from exc

        text = _text(raw)
        meta = write(PATCHES_DIR / series / f"{branch}.patch", text)
        ver = re.search(r'#define\s+SUSFS_VERSION\s+"([^"]+)"', text)
        meta.update(
            {
                "series": series,
                "branch": branch,
                "upstream_patch": f"kernel_patches/{name}",
                "via": via,
                "upstream_commit": commit,
                "upstream_commit_date": cdate,
                "susfs_version": ver.group(1) if ver else None,
                **patch_meta(text),
            }
        )
        # keep provenance stable while the patch bytes are unchanged, so a GitLab
        # flake (429 -> mirror) does not churn manifest.json every day
        kept = prev.get((series, branch))
        if kept and kept.get("sha256") == meta["sha256"]:
            for key in ("via", "upstream_commit", "upstream_commit_date"):
                if key in kept:
                    meta[key] = kept[key]
            via = meta.get("via", via)

        result["patches"].append(meta)
        print(f"[susfs] {series:<5} {branch:<24} {name:<45} {meta['bytes']:>7} B  ({via})")
    return result


# --------------------------------------------------------------------------- #
# NoMount
# --------------------------------------------------------------------------- #
def sync_nomount(cfg: dict, prev_tag: str | None = None) -> dict:
    n = cfg["nomount"]
    repo = n["repo"]
    try:
        tag = github_latest_tag(repo)
    except Exception as exc:  # noqa: BLE001 - flaky github.com HTML
        if not prev_tag:
            raise
        print(f"[nomount] cannot resolve latest tag ({exc}); reusing {prev_tag}", file=sys.stderr)
        tag = prev_tag

    files = tar_files(codeload_tarball(repo, "tags", tag))
    marker = f"/{n['src_dir']}/"
    src = {
        key.rsplit("/", 1)[1]: blob
        for key, blob in files.items()
        if marker in key and key.split(marker)[1].count("/") == 0
    }
    if not src:
        raise SystemExit(f"[nomount] no {n['src_dir']} files in {repo}@{tag}")

    patch = "".join(new_file_diff(f"fs/nomount/{name}", _text(blob)) for name, blob in sorted(src.items()))
    meta = write(PATCHES_DIR / "nomount" / f"nomount-{tag}.patch", patch)
    meta.update({"tag": tag, **patch_meta(patch)})
    print(f"[nomount] {tag}: {meta['bytes']} B, {len(src)} files -> {meta['path']}")

    return {
        "repo": repo,
        "source": f"https://github.com/{repo}",
        "tag": tag,
        "commit": github_tag_commit(repo, tag),
        "patch": meta,
        "hooks": "apply.sh installs fs/Makefile + fs/Kconfig hooks (same edits as upstream kernel/setup.sh)",
    }


# --------------------------------------------------------------------------- #
# Manifest
# --------------------------------------------------------------------------- #
def check_upstream_changed(cfg: dict, previous: dict) -> bool:
    """快速探测上游是否有变化（不下载补丁文件）"""
    # 1. 检查 NoMount 最新 Tag
    prev_nomount = previous.get("nomount", {})
    if prev_nomount.get("tag"):
        try:
            latest_tag = github_latest_tag(cfg["nomount"]["repo"])
            if latest_tag != prev_nomount["tag"]:
                print(f"[check] NoMount updated: {prev_nomount['tag']} -> {latest_tag}")
                return True
        except Exception as e:
            print(f"[check] NoMount check failed: {e}", file=sys.stderr)

    # 2. 检查 SUSFS 各分支最新 Commit
    prev_susfs = previous.get("susfs", {})
    prev_patches = {(p["series"], p["branch"]): p for p in prev_susfs.get("patches", [])}
    s_cfg = cfg["susfs"]
    api, project = s_cfg["api"], s_cfg["project"]

    for target in s_cfg["targets"]:
        series, branch = target["series"], target["branch"]
        prev = prev_patches.get((series, branch))
        if not prev or not prev.get("upstream_commit"):
            continue
        try:
            info = gitlab_branch(api, project, branch)
            latest_commit = info["commit"]["id"]
            if latest_commit != prev["upstream_commit"]:
                print(f"[check] SUSFS {series}/{branch} updated: {prev['upstream_commit']} -> {latest_commit}")
                return True
        except Exception as e:
            print(f"[check] SUSFS {series}/{branch} check failed: {e}", file=sys.stderr)
            # 检查失败时，为了保证不遗漏更新，默认返回 True 去执行真实拉取
            return True

    return False


def build_manifest(cfg: dict, only: str) -> dict:
    previous = {}
    if MANIFEST.exists():
        previous = json.loads(MANIFEST.read_text(encoding="utf-8"))

    # --- 新增：前置检测 ---
    if previous and not check_upstream_changed(cfg, previous):
        print("No updates found upstream. Exiting early.")
        sys.exit(0)
    # ----------------------

    man = {"generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if only in ("all", "susfs"):
        man["susfs"] = sync_susfs(cfg, previous.get("susfs"))
    elif "susfs" in previous:
        man["susfs"] = previous["susfs"]
    if only in ("all", "nomount"):
        prev_tag = (previous.get("nomount") or {}).get("tag")
        man["nomount"] = sync_nomount(cfg, prev_tag)
    elif "nomount" in previous:
        man["nomount"] = previous["nomount"]
    return man


VOLATILE = {"generated_at", "via", "upstream_commit", "upstream_commit_date", "commit"}


def comparable(man: dict) -> dict:
    """Strip provenance/timestamp fields: only real content changes count.

    Without this, a GitLab->mirror switch (same bytes, different `via`) would make
    --check report a change on every run.
    """
    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k not in VOLATILE}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value

    return clean(man)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--update", action="store_true", help="write <series>/ and manifest.json")
    ap.add_argument("--check", action="store_true", help="exit 1 when upstream output changed")
    ap.add_argument("--only", choices=["all", "susfs", "nomount"], default="all")
    args = ap.parse_args()
    if not (args.update or args.check):
        ap.print_help()
        return 2

    global DRY_RUN
    DRY_RUN = not args.update

    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    fresh = build_manifest(cfg, args.only)
    errors = fresh.get("susfs", {}).get("errors") or []

    if args.check and MANIFEST.exists():
        old = json.loads(MANIFEST.read_text(encoding="utf-8"))
        if comparable(old) == comparable(fresh):
            print("up to date")
            return 0
        print("upstream changed -> run scripts/sync.py --update")
        return 1

    if args.update:
        MANIFEST.write_text(json.dumps(fresh, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {MANIFEST.relative_to(ROOT)}")
    if errors:
        for err in errors:
            print(f"[warn] kept previous mirror: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
