#!/usr/bin/env python3
"""Print a markdown summary of manifest.json (release notes / status table)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
man = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))

print("## Mirrored patches")
print()
print(f"* upstream SUSFS: {man['susfs']['source']}")
if man["susfs"].get("mirror"):
    print(f"* fallback mirror: `{man['susfs']['mirror']}` (used only when GitLab is unreachable)")
print(f"* upstream NoMount: {man['nomount']['source']} @ `{man['nomount']['tag']}`")
print(f"* generated: {man['generated_at']}")
print()
print("| SUSFS series | branch | commit | via | patch | bytes |")
print("|---|---|---|---|---|---|")
for p in man["susfs"]["patches"]:
    commit = p.get("upstream_commit")
    commit = f"`{commit[:10]}`" if commit else "-"
    print(f"| {p['series']} | `{p['branch']}` | {commit} | {p.get('via', 'gitlab')} | `{p['path']}` | {p['bytes']} |")
print()
n = man["nomount"]
commit = f"`{n['commit'][:10]}`" if n.get("commit") else "-"
print(f"### NoMount `{n['tag']}` (commit {commit})")
print()
print("| patch | bytes | sha256 |")
print("|---|---|---|")
p = n["patch"]
print(f"| `{p['path']}` | {p['bytes']} | `{p['sha256'][:16]}...` |")
print()
print("The two `fs/Makefile` / `fs/Kconfig` hooks are applied by `apply.sh`, exactly like")
print("upstream `kernel/setup.sh`, so no kernel file is vendored in this repo.")
