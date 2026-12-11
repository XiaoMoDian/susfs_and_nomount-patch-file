# susfs-nomount-patches

**纯补丁仓库**：把 [SUSFS](https://gitlab.com/simonpunk/susfs4ksu) 和 [NoMount](https://github.com/maxsteeel/nomount)
整理成「拿来就在 GitHub Actions 里打」的 `.patch`，并且跟着上游自动更新。
参考了 [JackA1ltman/NonGKI_Kernel_Patches](https://github.com/JackA1ltman/NonGKI_Kernel_Patches) 的组织方式：
**仓库里只有补丁和脚本，没有内核源码、没有 anchor 文件、没有构建树**。

```
patches/susfs/<series>/*.patch     上游 SUSFS 补丁，按内核分支镜像
patches/nomount/nomount-<tag>.patch  NoMount 的 fs/nomount/*（只加文件）
patches/fixups/<series>/*.patch     你那棵树专用的修正补丁（可选，按文件名排序打）
apply.sh                            唯一的执行入口：打补丁 + 两行 fs hook + defconfig
scripts/sync.py                     每天从上游拉最新、生成补丁、写 manifest
scripts/check_patches.py            补丁结构校验（不需要内核）
scripts/test-apply.sh               apply.sh 的回归测试（用假内核树）
action.yml                          别的仓库一行 uses 就能用
manifest.json                       每条补丁的版本/commit/sha256/来源
targets.json                        要镜像哪些分支，改这里就能加版本/换源
```

## 快速开始

```bash
git clone https://github.com/<you>/susfs-nomount-patches
cd susfs-nomount-patches

# 打进内核树（先干跑确认，再真打）
bash apply.sh --series 4.19 --root /path/to/kernel --check
bash apply.sh --series 4.19 --root /path/to/kernel

# 只要 NoMount，或者只要 SUSFS
bash apply.sh --series 4.19 --root /path/to/kernel --no-susfs
bash apply.sh --series 4.19 --root /path/to/kernel --no-nomount

# 5.10 / 5.15 有多条上游分支，需要点名
bash apply.sh --series 5.15 --susfs-branch gki-android14-5.15 --root /path/to/kernel
```

脚本做的事，和上游 `kernel/setup.sh` 完全一样：

1. `git apply`（没有 git 就 `patch -p1`）SUSFS 补丁；
2. 打 `patches/fixups/<series>/*.patch`（有就按顺序打）；
3. `git apply` NoMount 的 `fs/nomount/*`；
4. `fs/Makefile` 追加 `obj-$(CONFIG_NOMOUNT) += nomount/`；
5. `fs/Kconfig` 在最后一个 `endmenu` 前插入 `source "fs/nomount/Kconfig"`；
6. defconfig 追加 `CONFIG_KSU_SUSFS*` 和 `CONFIG_NOMOUNT=y`。

全部**幂等**：重复跑不会插两遍；已经有 `fs/susfs.c` / `fs/nomount/` 就自动跳过（`--force` 可强制）。
`--hooks-only` 只做第 4~6 步——适合「补丁你自己用 raw URL 打了」的场景。

### 在 GitHub Actions 里用

```yaml
- uses: actions/checkout@v4            # 你的内核树
- uses: <you>/susfs-nomount-patches@main
  with:
    series: "4.19"
    root: "."
    defconfig: arch/arm64/configs/vendor/sdm845-perf_defconfig   # 不填则自动找
```

### 只用裸 patch URL

固定路径，上游更新后内容自动变：

```yaml
CUSTOM_PATCH_ENABLE: "true"
CUSTOM_PATCH_URLS: >-
  https://raw.githubusercontent.com/<you>/susfs-nomount-patches/main/patches/susfs/4.19/kernel-4.19.patch,
  https://raw.githubusercontent.com/<you>/susfs-nomount-patches/main/patches/nomount/nomount-v2.3.1.patch
```

**注意**：NoMount 光打文件不够，还要那两行 fs hook。所以用裸 URL 时，后面再接一步：

```yaml
- run: bash apply.sh --series 4.19 --root . --hooks-only
```

（`apply.sh` 会跳过已存在的 `fs/nomount/`，只补 hook 和 defconfig。）

## 自动更新

`.github/workflows/sync.yml` 每天 04:17 UTC（北京 12:17）跑一次：

1. `sync.py` 拉上游：
   - SUSFS：GitLab API 列 `kernel_patches/` → 取 `*_add_susfs_in_*.patch` 原样写成
     `patches/susfs/<series>/<branch>.patch`；
   - NoMount：解析 `releases/latest` 的 302 拿 tag → 下 tag 的 tarball → `kernel/src/*`
     变成新增文件补丁。
2. 有变化才继续：`check_patches.py` 结构校验 → `shellcheck apply.sh` → commit → 打 tag
   `sync-YYYYMMDD` → Release 附全部补丁 + manifest。
3. 没变化什么都不做。

两个上游的坑都处理了：

| 坑 | 处理 |
|---|---|
| GitLab 匿名 IP 常吃 `429`，`Retry-After` 是分钟级（实测 2343s） | 只重试一次（≤10s），失败立刻切 GitHub 镜像 `Zhanfg/susfs4ksu`，走 codeload，不占 API 配额 |
| GitHub 匿名 API 60 次/小时 | 补丁走 codeload、tag 走 302 解析；API 只做锦上添花的 commit 记录，失败就降级 |
| 国内 `raw.githubusercontent.com` 常被墙 | 补丁在 Actions 里下载没问题；本地用 `apply.sh`（它读本地 `patches/`） |

> 建议加一个 `GITLAB_TOKEN` secret（read_api 即可），这样永远不会吃 429，镜像只是兜底。

## 覆盖的版本

| 内核 | SUSFS 分支 |
|---|---|
| 4.9 / 4.14 / 4.19 / 5.4 | `kernel-4.9` / `kernel-4.14` / `kernel-4.19` / `kernel-5.4` |
| 5.10 | `gki-android12-5.10`、`gki-android13-5.10` |
| 5.15 | `gki-android13-5.15`、`gki-android14-5.15` |
| 6.1 / 6.6 / 6.12 | `gki-android14-6.1` / `gki-android15-6.6` / `gki-android16-6.12` |

NoMount 是 `v2.3.1` 的 `fs/nomount/*`，与 kernel 版本无关（`< 5.10` 编译进内核，`5.10+` 也可以走 LKM）。

### 4.19 的现实（实测过）

上游 `kernel-4.19` 分支 2025-02 就停更了。实测（2026-12-11）：这条补丁 **打不上**
stock 4.19.325 和 LineageOS sdm845 树，第一个冲突在 `fs/dcache.c`
（`bit_spinlock.h` vs `rculist_bl.h`）——它是对着某个特定 4.19 树生成的。

所以你手上那棵 `mix2s-k4.19-bakasu-susfs-nomount` 用的是社区移植的 v2.4.0，不是这个镜像。
`apply.sh` 检测到 `fs/susfs.c` 会自动跳过，不会二次打。

要 4.19 也能用，改 `targets.json` 换源（`from:`），下次 sync 就会镜像那个文件：

```jsonc
{ "series": "4.19", "branch": "kernel-4.19",
  "from": { "repo": "JackA1ltman/susfs_4.19_lastest_sussu", "ref": "main",
            "path": "kernel_patches/50_add_susfs_in_kernel-4.19.patch" } }
```

manifest 里 `via` 会写成 `pinned:<repo>@<ref>`，来源一目了然。设备专用的小修正放
`patches/fixups/4.19/`（就是参考项目里 `mix2s_aosp_a15_419/susfs_fixed.patch` 那种定位），
`apply.sh` 会在 SUSFS 之后按文件名顺序打。

## 和 KernelSU / BakaSU 的关系

- SUSFS 的开关是 `CONFIG_KSU_SUSFS` 系列，**KernelSU 驱动本身不在这里**，由你的 KSU 源码提供；
- 管理器 APK 的签名要和内核里写死的一致，那是 KSU 那边的事，和这些补丁无关；
- NoMount 打完只是「内核支持」，注入规则还要装 NoMount 的 metamodule。

## 校验

```bash
python3 scripts/check_patches.py     # 每个 patch 的 hunk 计数、换行、sha256 与 manifest 是否对得上
bash scripts/test-apply.sh           # apply.sh 回归测试（假内核树，9 组用例）
python3 scripts/sync.py --check      # 上游有没有动
```

## 加版本 / 加设备

```jsonc
// targets.json -> susfs.targets 加一行
{ "series": "5.4", "branch": "kernel-5.4" }
```

设备专用补丁直接丢进 `patches/fixups/<series>/`，命名用 `0001-xxx.patch` 控制顺序。

## 许可

- `patches/susfs/**`、`patches/nomount/**`：上游 GPL-2.0，原样保留
- `apply.sh`、`scripts/**`、`action.yml`、workflow：MIT

详见 [NOTICE](NOTICE)。

## 致谢

simonpunk（SUSFS）、maxsteeel（NoMount）、JackA1ltman（非 GKI 补丁生态）。
