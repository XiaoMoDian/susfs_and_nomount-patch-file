# 怎么把这个目录变成 GitHub 仓库

你本地没有装 git，所以最省事的是「网页上传」。

## 1. 建仓库

<https://github.com/new> → 名字建议 `susfs-nomount-patches` → **Public** → 不要勾 README/gitignore
→ Create。

## 2. 上传文件

仓库页 → **Add file → Upload files** → 把本目录（`D:\MT_Ma\Desktop\finasu\susfs-nomount-patches`）
里的**所有内容**拖进去。

- 浏览器拖拽对隐藏目录（`.github`）支持不好。如果 `.github` 没传上去，用
  **Add file → Create new file**，文件名直接输入 `.github/workflows/sync.yml` 再粘内容；
- 一共 25 个左右文件，一次传不完就分两次补。

最终应该长这样（`patches/` 下 12 个补丁 + `apply.sh` + `scripts/` + `action.yml` +
`.github/workflows/sync.yml` + `manifest.json` + `targets.json` + 三份 md + LICENSE/NOTICE）：

```
.github/workflows/sync.yml
action.yml
apply.sh
examples/nongki-custom-patches.yml
LICENSE  NOTICE  README.md  PUBLISH.md
manifest.json  targets.json
patches/nomount/nomount-v2.3.1.patch
patches/susfs/{4.9,4.14,4.19,5.4,5.10,5.15,6.1,6.6,6.12}/*.patch
scripts/{sync,check_patches,summary}.py  scripts/test-apply.sh
```

## 3. 打开写权限

**Settings → Actions → General → Workflow permissions** → **Read and write permissions** → Save。
`sync.yml` 要 commit / push tag / 发 Release，没这个权限会失败。

## 4. 加一个 GitLab token（强烈建议）

GitLab 对匿名 IP 的限流很凶（就是这次本地遇到的那个 `429`，`Retry-After` 直接给 2343 秒）。
**Settings → Secrets and variables → Actions → New repository secret**：

- Name：`GITLAB_TOKEN`
- Value：GitLab → Preferences → Access Tokens → 新建一个只有 `read_api` 权限的 token

有它就不会被限流；没有也能跑，会走 GitHub 镜像兜底（manifest 的 `via` 会写
`github-mirror:Zhanfg/susfs4ksu`）。

## 5. 手动跑一次

**Actions → Sync upstream patches → Run workflow → only = all**。

如果上游和当前快照一样，可能什么都不提交（正常）；上游动了就会出现一个新 commit +
`sync-YYYYMMDD` tag + 同名 Release（附全部 `.patch` 和 `manifest.json`）。

## 6. 之后

- 每天 04:17 UTC 自动同步；
- 换 4.19 的 SUSFS 源：改 `targets.json` 里的 `from:`（见 README「4.19 的现实」），再点一次 Run；
- 本地想验证：`python3 scripts/check_patches.py`、`bash scripts/test-apply.sh`。

## 如果以后想用命令行

```bash
git clone https://github.com/<你的用户名>/susfs-nomount-patches.git
cd susfs-nomount-patches
python3 scripts/sync.py --update      # 本地刷新补丁
python3 scripts/check_patches.py      # 结构校验
bash scripts/test-apply.sh            # apply.sh 回归测试
git add -A && git commit -m "sync" && git push
```
