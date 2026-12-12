# susfs-nomount-patches

[English](README.md) | [简体中文](README.zh-CN.md)

本仓库将 [SUSFS](https://gitlab.com/simonpunk/susfs4ksu) 与
[NoMount](https://github.com/maxsteeel/nomount) 整理为可在 GitHub Actions 中自动应用的
内核补丁。补丁随上游发布同步更新，与具体设备无关，按内核系列组织。

目录结构参考 [JackA1ltman/NonGKI_Kernel_Patches](https://github.com/JackA1ltman/NonGKI_Kernel_Patches)：
每个目标一个目录，由根目录下的单一脚本完成补丁应用、两处 `fs` 钩子与 defconfig 更新。
仓库内不含内核源码、构建树或内核文件的副本。

## 目录

- [概述](#概述)
- [目录结构](#目录结构)
- [环境要求](#环境要求)
- [使用方法](#使用方法)
- [行为说明](#行为说明)
- [上游同步](#上游同步)
- [支持的内核版本](#支持的内核版本)
- [移植与适配](#移植与适配)
- [与 NonGKI_Kernel_Build_2nd 集成](#与-nongki_kernel_build_2nd-集成)
- [已集成内核树的维护](#已集成内核树的维护)
- [校验](#校验)
- [新增内核版本](#新增内核版本)
- [与 KernelSU 的关系](#与-kernelsu-的关系)
- [许可证](#许可证)
- [致谢](#致谢)

## 概述

| 组件 | 来源 | 形式 |
|---|---|---|
| SUSFS | `gitlab.com/simonpunk/susfs4ksu` | 每个内核系列一份补丁，原样镜像 |
| NoMount | `github.com/maxsteeel/nomount` | `fs/nomount/*` 的新增文件补丁，与内核系列无关 |

两者由 `apply.sh` 应用到内核树，并同时执行上游 `kernel/setup.sh` 所承担的修改。所有操作均可重复执行。

## 目录结构

```
4.19/kernel-4.19.patch             镜像的上游 SUSFS 补丁，每个内核系列一个目录
5.15/gki-android14-5.15.patch      同一系列存在多条上游分支时，文件名即为分支名
<series>/fixups/*.patch            可选的树专用修正，在 SUSFS 之后按文件名顺序应用
nomount/nomount-v2.3.1.patch       NoMount 文件集（fs/nomount/*），与内核系列无关
stat/<series>/<branch>/            完整的内核侧 fs/stat.c 与对应差异，供该文件冲突时使用
apply.sh                           唯一入口：补丁、fs 钩子、defconfig 开关
scripts/sync.py                    上游镜像，重新生成补丁与 manifest.json
scripts/check_patches.py           所有补丁的结构校验
scripts/test-apply.sh              apply.sh 回归测试（合成内核树）
action.yml                         供其它仓库使用的 composite action
integrations/nongki/               为 NonGKI_Kernel_Build_2nd 准备的 patch-susfs action
manifest.json                      每份补丁的版本、提交、校验和与来源
targets.json                       需要镜像的上游分支；新增系列在此配置
```

## 环境要求

- Linux 主机或运行器，具备 `bash`、`git`（首选）或 GNU `patch`、以及 `findutils`；
- `python3`（仅标准库），用于同步与校验脚本；
- 一个包含 `fs/` 与 `arch/<arch>/configs/` 的内核树。

## 使用方法

### 命令行

```bash
git clone https://github.com/<owner>/susfs-nomount-patches
cd susfs-nomount-patches

bash apply.sh --root /path/to/kernel --check     # 试运行；内核系列从 Makefile 读取
bash apply.sh --root /path/to/kernel             # 实际应用

bash apply.sh --root /path/to/kernel --no-susfs  # 仅应用 NoMount，适用于任意内核系列
bash apply.sh --list                             # 列出可用系列与分支
```

### GitHub Actions

```yaml
- uses: actions/checkout@v4            # 内核树
- uses: <owner>/susfs-nomount-patches@main
  with:
    root: "."
    series: "auto"                     # 默认值
    # defconfig: arch/arm64/configs/vendor/sdm845-perf_defconfig   # 省略时自动探测
```

可用输入：`series`、`root`、`susfs`、`nomount`、`susfs-branch`、`defconfig`、
`upgrade-nomount`、`fuzz`、`three-way`、`check`、`extra-args`。

### 直接使用补丁地址

路径固定，因此上游更新后使用方无需修改工作流：

```yaml
CUSTOM_PATCH_URLS: >-
  https://raw.githubusercontent.com/<owner>/susfs-nomount-patches/main/4.19/kernel-4.19.patch,
  https://raw.githubusercontent.com/<owner>/susfs-nomount-patches/main/nomount/nomount-v2.3.1.patch
```

NoMount 补丁仅包含文件，两处 `fs` 钩子仍需安装，可通过后续步骤完成：

```yaml
- run: bash apply.sh --root . --hooks-only    # 自动识别系列；仅安装钩子与 defconfig
```

## 行为说明

`apply.sh` 执行以下步骤，与上游 `kernel/setup.sh` 等价：

1. 使用 `git apply` 应用 SUSFS 补丁；无 Git 工作区时使用 `patch -p1`；
2. 目录存在时应用 `<series>/fixups/*.patch`；
3. 加入 `fs/nomount/*`；
4. 在 `fs/Makefile` 追加 `obj-$(CONFIG_NOMOUNT) += nomount/`；
5. 在 `fs/Kconfig` 最后一个 `endmenu` 之前插入 `source "fs/nomount/Kconfig"`；
6. 在 defconfig 追加 `CONFIG_KSU_SUSFS*` 与 `CONFIG_NOMOUNT=y`。

上述步骤均可重复执行。若树中已存在 `fs/susfs.c` 或 `fs/nomount/`，对应组件将被识别并跳过，
不会重复打补丁。

常用选项：

| 选项 | 说明 |
|---|---|
| `--series <ver>` / `--series auto` | 选择内核系列；`auto` 从内核 `Makefile` 读取 `VERSION` 与 `PATCHLEVEL`（默认） |
| `--susfs-branch <name>` | 当系列对应多条上游分支时指定分支 |
| `--check` | 试运行，不修改任何文件 |
| `--no-susfs`、`--no-nomount` | 仅应用其中一个组件 |
| `--upgrade-nomount` | 将现有 `fs/nomount/` 整体替换为镜像版本 |
| `--hooks-only` | 仅安装钩子与 defconfig 开关 |
| `--3way`、`--fuzz N` | 更宽松的应用方式，参见[移植与适配](#移植与适配) |

### 完整的 fs/stat.c 参考文件

`fs/stat.c` 是最容易冲突的文件：SUSFS 需要在其中加入头文件引用、`extern` 声明，以及在
`generic_fillattr()` / `vfs_getattr()` / `vfs_statx()` 内部的钩子代码。

因此 `stat/<series>/<branch>/` 为每份补丁提供打补丁后的完整文件及对应差异。可将其与被修改的
内核树中同名文件比较：基准一致时可直接替换，不一致时按差异中标明的代码块移植。

所有镜像补丁统一为 SUSFS v2.x API：非 GKI 系列（4.9–5.4）固定取自
`NonGKI_Kernel_Build_2nd` 内置补丁（`SUSFS_VERSION "v2.4.0"`），GKI 系列取自 `susfs4ksu`。
参考文件因此对应同一代 API；其中 `4.9` 仅提供块参考，因为该补丁假设内核具备
`KSTAT_QUERY_FLAGS` 回移。详见 [`stat/README.md`](stat/README.md)。

## 上游同步

`.github/workflows/sync.yml` 每日 04:17 UTC 执行：

1. 按系列从对应来源获取 SUSFS 补丁：4.9/4.14/4.19/5.4 取自 `NonGKI_Kernel_Build_2nd` 的内置补丁，
   5.10 及以上取自 `simonpunk/susfs4ksu` 对应分支的 `kernel_patches/`；
2. 从 `maxsteeel/nomount` 最新 release tag 的 `kernel/src/` 获取 NoMount；
3. 仅在内容发生变化时：重新生成 `stat/`、执行校验、提交并打 `sync-YYYYMMDD` 标签，发布包含全部补丁与
   `manifest.json` 的 release；
4. 无变化时不执行任何写入。

| 上游限制 | 处理方式 |
|---|---|
| GitLab 对匿名客户端限流（`429`，`Retry-After` 以分钟计） | 短暂重试一次后改用 GitHub 镜像 `Zhanfg/susfs4ksu`，通过 codeload 获取 |
| GitHub 匿名 API 配额（每小时 60 次） | 补丁经 codeload 获取，release tag 经重定向解析；API 调用仅作补充 |
| 部分网络环境无法访问 `raw.githubusercontent.com` | 在 Actions 中不受影响；本地使用依赖仓库检出 |

两项运维建议：

- 配置 `GITLAB_TOKEN` secret（`read_api` 权限）以避免限流；
- GitHub 会在公开仓库 60 天无活动后暂停定时工作流，每月手动执行一次 `Run workflow` 即可避免。

## 支持的内核版本

| 内核 | 目录 / 文件 |
|---|---|
| 4.9 / 4.14 / 4.19 / 5.4 | `4.9/kernel-4.9`、`4.14/kernel-4.14`、`4.19/kernel-4.19`、`5.4/kernel-5.4` |
| 5.10 | `5.10/gki-android12-5.10`、`5.10/gki-android13-5.10` |
| 5.15 | `5.15/gki-android13-5.15`、`5.15/gki-android14-5.15` |
| 6.1 / 6.6 / 6.12 | `6.1/gki-android14-6.1`、`6.6/gki-android15-6.6`、`6.12/gki-android16-6.12` |

以上条目的扩展名均为 `.patch`。

## 移植与适配

内核系列从内核 `Makefile` 读取，更换设备或内核树时无需修改脚本：

```bash
bash apply.sh --root /path/to/kernel --check
```

若补丁无法应用，可按干预程度由低到高选择以下方式：

1. `--3way` —— 在 Git 工作区内执行三方合并，吸收行号偏移；
2. `--fuzz 1` 或 `--fuzz 2` —— 使用 GNU patch 并允许上下文模糊匹配；
3. 更换来源 —— 在 `targets.json` 中为该系列增加 `from` 对象（`repo`、`ref`、`path`）；
4. 固化修正 —— 放入 `<series>/fixups/`，此后每次重建均会自动应用。

以下两点需要说明：

- **SUSFS 补丁针对特定内核树生成。** 每份补丁由具体的厂商或 ROM 内核树（例如 CAF、LineageOS sdm845）
  差分得到。未做修改的上游主线内核不具备这些树所携带的回移（backport），上下文不一致，补丁块因此被拒绝。
  作为参考，两份已发布的 4.19 补丁均在未做修改的 4.19.325 上测试：上游补丁在 `fs/proc/task_mmu.c`
  与 `include/linux/mount.h` 冲突，社区 4.19 移植在 `fs/devpts/inode.c` 与 `fs/open.c` 冲突。
  任何与补丁基准树存在差异的内核树都会出现同类情况；与基准树一致的内核树则可正常应用。
- **NoMount 与内核系列无关。** `nomount/nomount-<tag>.patch` 适用于 4.4 至 6.18，因为
  `nomount.c` 内含 `LINUX_VERSION_CODE` 分支。对于未收录的系列，可使用 `--no-susfs` 仅应用 NoMount。

## 与 NonGKI_Kernel_Build_2nd 集成

该框架中的 `PATCHES_*` 构成**修正通道**：框架先应用其自带的基础补丁
（`/tmp/Patches/Patch/susfs_patch_to_<ver>.patch`），随后才应用
`PATCHES_SOURCE/<folder>/<name>.patch`。因此仅配置四项环境变量无法替换基础补丁。

`integrations/nongki/patch-susfs.action.yml` 为修改后的 action，将 `SUSFS_PATCH_FIXED` 的第一项
作为基础补丁；当来源仓库中不存在该文件时回退至框架自带补丁。在构建仓库中一次性替换
`.github/workflows/patch-susfs/action.yml` 之后，每台设备仅需修改以下四项：

```yaml
PATCHES_SOURCE: "<owner>/susfs-nomount-patches"
PATCHES_BRANCH: "main"
SUSFS_FOLDER_FIXED: "4.19"          # 目录
SUSFS_PATCH_FIXED: "kernel-4.19"    # 文件；以逗号分隔，后续项为修正补丁
```

固定开关为 `SUSFS_ENABLE: "true"` 与 `SUSFS_FIXED: "true"`。
详见 [`integrations/nongki/README.md`](integrations/nongki/README.md)。

NoMount 方面，框架的 `NOMOUNT_ENABLE: "true"` 已执行上游 `kernel/setup.sh` 并追加
`CONFIG_NOMOUNT=y`，与 `apply.sh` 功能等价，但不锁定版本。若需锁定并校验版本，应关闭该开关并
使用上述 action。

## 已集成内核树的维护

| 情形 | 是否自动跟随上游 |
|---|---|
| 尚未集成 SUSFS 或 NoMount 的内核树 | 是 —— 构建时引用固定地址或 action 即可 |
| 已集成 SUSFS 或 NoMount 的内核树 | 否 —— `apply.sh` 检测到 `fs/susfs.c` 与 `fs/nomount/` 后跳过；这是幂等保护，不是升级机制 |

跳过规则与补丁能否应用是两件事：跳过仅用于避免同一组件被重复应用；而 `git apply` 失败说明
内核树与补丁的基准树不一致。两者可由输出区分：`already in tree ... -> skipped` 表示组件已存在，
`git apply --check failed` 或上下文不匹配表示基准树不同。

- **NoMount** 可原地升级：`bash apply.sh --root <内核树> --no-susfs --upgrade-nomount`，
  将 `fs/nomount/` 整体替换，钩子不会重复插入。
- **SUSFS** 建议重建。将内核树维护为「基础树 + 补丁序列」，上游变更时整条序列重放，
  冲突解决记录在 `<series>/fixups/` 中。SUSFS 涉及二十余个核心文件，不存在可靠的版本间增量补丁。

## 校验

```bash
python3 scripts/check_patches.py     # hunk 计数、换行、校验和与 manifest.json 比对
bash scripts/test-apply.sh           # apply.sh 回归测试（合成内核树）
python3 scripts/sync.py --check      # 判断上游是否发生变化
```

同步工作流在内容变化时执行前两项检查及 `shellcheck`，通过后再提交并发布。

## 新增内核版本

```jsonc
// targets.json -> susfs.targets
{ "series": "6.18", "branch": "gki-android17-6.18" }
```

```bash
python3 scripts/sync.py --update
git add -A && git commit -m "add 6.18" && git push
```

## 与 KernelSU 的关系

本仓库仅涉及内核侧：`CONFIG_KSU_SUSFS*` 与 `CONFIG_NOMOUNT` 开关及其启用的代码。

- KernelSU 驱动（`drivers/kernelsu`）由所使用的 KernelSU 源码提供；
- 管理器应用签名须与内核中编译的证书一致；
- NoMount 集成仅提供内核支持，规则注入仍需其 metamodule。

## 许可证

- `<series>/*.patch` 与 `nomount/*.patch`：GPL-2.0，原样镜像，来源与校验和记录于 `manifest.json`；
- `apply.sh`、`scripts/**`、`action.yml` 与工作流：MIT。

参见 [NOTICE](NOTICE) 与 [LICENSE](LICENSE)。

## 致谢

simonpunk（SUSFS）、maxsteeel（NoMount）、JackA1ltman（非 GKI 补丁生态），以及上述补丁所针对
内核树的维护者。
