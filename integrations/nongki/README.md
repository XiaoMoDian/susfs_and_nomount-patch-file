# 与 NonGKI_Kernel_Build_2nd 集成

本文说明如何在 [NonGKI_Kernel_Build_2nd](https://github.com/JackA1ltman/NonGKI_Kernel_Build_2nd)
框架中使用本仓库的 SUSFS 补丁，并使每台设备仅需修改四项环境变量。

## 背景

该框架的 `patch-susfs/action.yml` 采用「基础补丁 + 修正补丁」两段式：

```yaml
cp /tmp/Patches/Patch/susfs_patch_to_${KERNEL_VERSION}.patch ./   # 基础补丁，路径固定
patch -p1 < susfs_patch_to_...
...
cp NonGKI_Kernel_Patches/$SUSFS_FOLDER_FIXED/$SUSFS_PATCH_FIXED.patch ./   # 修正补丁
```

其中 `PATCHES_SOURCE`、`PATCHES_BRANCH`、`SUSFS_FOLDER_FIXED`、`SUSFS_PATCH_FIXED` 仅作用于
修正补丁。因此，仅配置这四项无法替换框架自带的基础补丁；若将完整补丁填入修正通道，
基础补丁与完整补丁将被先后应用，产生冲突。

## 替换方式

构建仓库通常就是该框架的一份副本（工作流路径为 `./.github/workflows/...`），因此替换是**一个文件**的事：

```
<构建仓库>/.github/workflows/patch-susfs/action.yml   <- 用本目录的 patch-susfs.action.yml 覆盖
```

其余步骤（`patch-nomount`、`patch-rekernel`、`build-process`、`pack-process` 等）保持原样，
`SUSFS_ENABLE`、`SUSFS_FIXED` 等环境变量也仍然由框架读取，只是基础补丁的来源改成
`PATCHES_SOURCE`。

如果构建仓库通过 `uses: JackA1ltman/NonGKI_Kernel_Build_2nd/.github/workflows/...@ref` 远程引用
框架，则需要把框架 fork 到自己的账号、在 fork 中替换该文件，再把引用指向自己的 fork。

## 每台设备的配置

完成上述替换后，每台设备仅需修改以下四项：

```yaml
PATCHES_SOURCE: "<owner>/susfs-nomount-patches"
PATCHES_BRANCH: "main"
SUSFS_FOLDER_FIXED: "4.19"          # 本仓库中的目录
SUSFS_PATCH_FIXED: "kernel-4.19"    # 该目录中的文件名；以逗号分隔，后续项作为修正补丁
```

同一环境变量块中的以下开关为固定值，不随设备变化：

```yaml
SUSFS_ENABLE: "true"      # 启用补丁应用与 CONFIG_KSU_SUSFS* 追加
SUSFS_FIXED: "true"       # 允许克隆 PATCHES_SOURCE
```

## 版本对照

| 内核 | `SUSFS_FOLDER_FIXED` | `SUSFS_PATCH_FIXED` |
|---|---|---|
| 4.9 | `4.9` | `kernel-4.9` |
| 4.14 | `4.14` | `kernel-4.14` |
| 4.19 | `4.19` | `kernel-4.19` |
| 5.4 | `5.4` | `kernel-5.4` |
| 5.10 (android12) | `5.10` | `gki-android12-5.10` |
| 5.10 (android13) | `5.10` | `gki-android13-5.10` |
| 5.15 (android13) | `5.15` | `gki-android13-5.15` |
| 5.15 (android14) | `5.15` | `gki-android14-5.15` |
| 6.1 | `6.1` | `gki-android14-6.1` |
| 6.6 | `6.6` | `gki-android15-6.6` |
| 6.12 | `6.12` | `gki-android16-6.12` |

## 修改内容

修改后的 action 相对框架原版有三处差异：

1. **克隆条件**：由 `SUSFS_FIXED == true` 调整为 `SUSFS_FIXED == true || SUSFS_PATCH_FIXED 非空`，
   仅填写 `SUSFS_PATCH_FIXED` 时亦可获取来源仓库；
2. **基础补丁来源**：优先使用 `PATCHES_SOURCE/<SUSFS_FOLDER_FIXED>/<SUSFS_PATCH_FIXED 第一项>.patch`，
   文件不存在时回退至框架自带补丁；
3. **修正补丁循环**：第一项已作为基础补丁应用，循环中跳过该项；仅当确实取自来源仓库时跳过，
   通过 `.snp_base_from_source` 标记判定。

## NoMount 处理

框架的 `NOMOUNT_ENABLE: "true"` 已执行上游 `kernel/setup.sh` 并追加 `CONFIG_NOMOUNT=y`，
与 `apply.sh` 功能等价，但不锁定版本、不校验校验和。两种方式择一：

- 保持 `NOMOUNT_ENABLE: "true"`，本仓库仅提供 SUSFS；
- 设为 `"false"`，并在 Build Process 之前加入
  `uses: <owner>/susfs-nomount-patches@main`（`series: "auto"`），以获得锁定版本与校验。

## 构建验证记录

| 日期 | 集成方式 | 结果 |
|---|---|---|
| 2026-12-12 | 四行 env + 本目录的 `patch-susfs.action.yml` | 编译通过 |

本次仅确认**编译通过**，尚未取用内核内嵌配置、也未刷机验证。编译通过不等于功能生效：若补丁产生
`.rej` 而框架以 `|| true` 继续，或 defconfig 中的 `CONFIG_KSU_SUSFS*` 被 `olddefconfig` 丢弃，
产物仍会编译成功但不含 SUSFS。

打包前建议执行一次 `verify-config.sh`（见下），刷机后再取 `/proc/config.gz` 与 `kallsyms` 复核。

## 验证


修改后的步骤已在合成内核树上验证（直接从 action 中提取 shell 片段执行）：

```
ok: base patch (from source) applied
ok: fs/susfs.c created
ok: fixup 0001-extra applied
ok: base not applied twice
ok: bundled patch not used
```

结论：第一项作为基础补丁、其余项作为修正补丁、基础补丁不会重复应用、来源缺失时回退至原逻辑。

## 内嵌配置校验脚本

`verify-config.sh` 在构建结束后读取 `Image` / `Image.gz` 的内嵌配置，检查
`CONFIG_KSU`、`CONFIG_KSU_SUSFS`、`CONFIG_NOMOUNT` 是否真的为 `y`：

```yaml
      - name: Verify kernel switches
        run: bash verify-config.sh "$GITHUB_WORKSPACE/device_kernel"
```

刷机后：

```bash
adb shell "zcat /proc/config.gz | grep -E 'CONFIG_(KSU|NOMOUNT)'"
adb shell "cat /proc/kallsyms | grep -c susfs"     # 期望 > 0
adb shell "ls -l /proc/susfs* 2>/dev/null || true"
```
