name: Sync upstream patches

# Keeps patches/ in lock-step with upstream - patches only, no kernel sources:
#   * gitlab.com/simonpunk/susfs4ksu  (one branch per kernel series)
#   * github.com/maxsteeel/nomount    (latest release tag -> fs/nomount/* files)
# Runs daily; commits + tags + publishes a release only when something moved.

on:
  schedule:
    - cron: "0 16 * * *"        # 16:00 UTC = 00:00 Asia/Shanghai (每晚0点)
  workflow_dispatch:
    inputs:
      only:
        description: "What to refresh"
        type: choice
        options: [all, susfs, nomount]
        default: all

permissions:
  contents: write

concurrency:
  group: sync-upstream
  cancel-in-progress: true

jobs:
  sync:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Fetch upstream patches
        id: fetch
        env:
          GITLAB_TOKEN: ${{ secrets.GITLAB_TOKEN }}
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          set -euo pipefail
          python3 scripts/sync.py --update --only "${{ inputs.only || 'all' }}"
          if [ -n "$(git status --porcelain)" ]; then
            echo "changed=true" >> "$GITHUB_OUTPUT"
          else
            echo "changed=false" >> "$GITHUB_OUTPUT"
          fi

      - name: Regenerate fs/stat.c references
        if: steps.fetch.outputs.changed == 'true'
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: python3 scripts/gen_stat.py

      - name: Validate stat references
        if: steps.fetch.outputs.changed == 'true'
        run: python3 scripts/check_stat.py

      - name: Validate patch structure + manifest hashes
        if: steps.fetch.outputs.changed == 'true'
        run: python3 scripts/check_patches.py

      - name: Shellcheck the scripts
        if: steps.fetch.outputs.changed == 'true'
        run: |
          sudo apt-get update -qq && sudo apt-get install -y -qq shellcheck
          shellcheck apply.sh scripts/test-apply.sh

      - name: Summary
        if: steps.fetch.outputs.changed == 'true'
        run: python3 scripts/summary.py | tee "$RUNNER_TEMP/notes.md"

      - name: Commit, tag, release
        if: steps.fetch.outputs.changed == 'true'
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          set -euo pipefail
          git config user.name  "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add -A
          git commit -m "chore(sync): upstream refresh $(date -u +%Y-%m-%d)"
          tag="sync-$(date -u +%Y%m%d)"
          git tag -f "$tag"
          git push origin "HEAD:${{ github.ref_name }}"
          git push -f origin "$tag"

          # 1. 创建或获取 Release（如果存在则直接跳过创建，不再使用有 bug 的 delete）
          if ! gh release view "$tag" >/dev/null 2>&1; then
            gh release create "$tag" \
              --title "SUSFS + NoMount mirror $tag" \
              --notes-file "$RUNNER_TEMP/notes.md" \
              --latest
          fi

          # 2. 使用 GitHub API 强制上传并覆盖附件
          mapfile -t assets < <(find . -name '*.patch' -not -path './.git/*' | sed 's|^\./||' | sort)
          assets+=("manifest.json")

          for file in "${assets[@]}"; do
            echo "Uploading $file (overwrite mode)..."
            gh api \
              --method POST \
              -H "Accept: application/vnd.github+json" \
              -H "X-GitHub-Api-Version: 2022-11-28" \
              "/repos/${{ github.repository }}/releases/tags/$tag/assets?name=$(basename "$file")" \
              -F "file=@$file" > /dev/null 2>&1 || {
                echo "Asset $file exists, deleting and re-uploading..."
                # 如果上传失败（说明文件已存在），先通过 API 精准删掉它
                ASSET_ID=$(gh api "/repos/${{ github.repository }}/releases/tags/$tag/assets" --jq ".[] | select(.name==\"$(basename "$file")\") | .id")
                if [ -n "$ASSET_ID" ]; then
                  gh api --method DELETE "/repos/${{ github.repository }}/releases/assets/$ASSET_ID"
                fi
                # 重新上传
                gh api \
                  --method POST \
                  -H "Accept: application/vnd.github+json" \
                  -H "X-GitHub-Api-Version: 2022-11-28" \
                  "/repos/${{ github.repository }}/releases/tags/$tag/assets?name=$(basename "$file")" \
                  -F "file=@$file" > /dev/null
              }
          done

      # Optional: kick the kernel build repo so a new SUSFS/NoMount version gets
      # rebuilt immediately instead of waiting for that repo's own schedule.
      - name: Trigger kernel rebuild (optional)
        if: steps.fetch.outputs.changed == 'true' && vars.BUILD_REPO != ''
        env:
          GH_TOKEN: ${{ secrets.DISPATCH_TOKEN }}
          BUILD_REPO: ${{ vars.BUILD_REPO }}
        run: |
          set -euo pipefail
          tag="sync-$(date -u +%Y%m%d)"
          echo "dispatching susfs-nomount-updated to $BUILD_REPO (tag $tag)"
          gh api -X POST "repos/$BUILD_REPO/dispatches" \
            -f event_type=susfs-nomount-updated \
            -f "client_payload[tag]=$tag" >/dev/null
          echo "done"
