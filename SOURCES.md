# 来源锁与采用范围

## 功能基线

`GRSlot_Vincent_Work_ButtonMenuFix_20261115`，固件 SHA-256 `32b6c4ffe15acd69f9b69c090ebbf6e04bb6fabc31d46f1788daf91cfa578d0d`。

菜单与 Assignment 源码继承 2026-11-04 KeepImageControl，菜单绘制同步 2026-11-15 ButtonMenuFix 的活动面板检查。作者于 2026-11-15 确认按钮设定菜单修复成功。原始 `film_bank.h` 和 `library_data.h` 含排除条目，未收入本仓库。

## Native 编码器

Fraction CSP 变换与实际整数系数核验来自既有 `GRSlot_V3Native_P2_20261101-1601/PATCH_SOURCE/encode.py`。本次抽出纯编码逻辑，增加输入类型和溢出检查，去除历史 RTOS 路径依赖。对照现有 12 款编码文件逐字节检查。

## 原版 Darkslide GR

上游为 [LiorMoment/darkslide-gr](https://github.com/LiorMoment/darkslide-gr)，固定提交 `4d7ad1a40da10572aba48177c946785de3087dc4`。

- `scripts/cube_reader.py` 保留该源的 `darkslide/film_luts.py` 纯 CUBE 解析器与异常逻辑。
- 原厂项目及拟合来源检查依据 `darkslide/store.py` 的 `film_lut_profiles`。
- profile 矩阵、曲线、白保持和 ARM 累加边界依据 `darkslide/film_profiles.py`、`film_numeric.py`。
- GPL-2.0-only 原文随附。程序代码许可与胶片数据许可分别列明。

## 胶片数据

11 款已拟合数据来自 `GRSlot_V3_SPK11_Resource_Prep_20261103/parameters/`，与成功版实际使用的参数指纹一致。Vision3 5207 来自成功版对应的 Native P3 数据。每款的 profile、来源 SHA、文件 SHA 和历史 UID 在 `assets/library.json` 记录。

原始数据作者 Andrea Volpato，项目为 [Spektrafilm](https://github.com/andreavolpato/spektrafilm)。Darkslide 的导出、白点调整及拟合由 LiorMoment 进行。数据及其直接派生结果按 CC BY-SA 4.0，许可和原附加说明完整保留。

公开源码包包含 16 款 Spektrafilm 和 35 款 Spectral Film LUT 的相机拟合预设，以及维护者确认可公开分发的 8 款补充预设。Spektrafilm 的 4 款早期拟合以 `(Original Fit)` 区分同名版本。Spectral Film LUT 由 Jan Lohse 开发。35 款实际经 Alcedo 的 ACEScc CUBE 导出，再转换为显示参考 sRGB、由 Darkslide 拟合。Alcedo 的 `spectral_film_lut` 导出包版本为 `2026.10.01.1`。该包的 35 份原始 CUBE 均与 [派生记录](CHANGELOG.txt) 的 SHA-256 一致，包内 MIT 许可与 [仓库随附许可](licenses/SPECTRAL_FILM_LUT_LICENSE.txt) 逐字节一致。Alcedo 打包回执未记载 Spectral 生成器的提交。[Spectral Film LUT 上游仓库](https://github.com/JanLohse/spectral_film_lut)

## 图标

来源为 `GRSlot_V3_AllIcons_SourceHanSans_Bold_Fix1_20261103` 中本次准入胶片及 UI 图标。首批 12 款保留描边 SVG 和布局说明，随附的 59 款均有 40×40 RGBA，其中新增 8 款沿用 FilmInfo 对应图标。字体为 Adobe Source Han Sans，SIL OFL 1.1 许可随附。本次删除图标 SVG 标题中的显示后缀，保留原有像素。

## 容器工具

`scripts/container_codec.py` 采用成功构建链中已使用的 `GRSlot_V3_P4B_Fix2_20261102-0441/PATCH_SOURCE/support/firmware.py` 的解码、验证和压缩帧复用逻辑。RTOS 替换范围由用户原厂容器的区块表确定。

`scripts/arm_link.py` 沿用 P4B `support/link_c.py` 及 FilmInfo 构建使用的 ARM ELF 重定位子集。`scripts/native_registry.py` 使用本次输入的原厂 RTOS 提供的 basis、aux 和色调记录，搭配经校验的公开胶片参数生成色彩数据。两者均为构建组件。

## DNG 与回放

`source/p5/raw_hooks.s` 的 DNG 标记读写沿用项目已有的 `raw-path-a-identity-v1` 方案，扩展至六个槽位。`source/p5/playback_grain.s` 沿用 `playback-six-slot-grain-v1` 的 Grain 读取和显示路径。公开构建使用这两份源码和用户提供的原厂 GR III 2.10 固件，并核对待修改位置的原厂内容。

## 上游 MIT 来源

既有固件研究中的部分 ARM 模式源于 [idontknownihil/gr3-film-mods](https://github.com/idontknownihil/gr3-film-mods)，固定提交 `04d5d5dd6e85d80089c6200bd0f0de5fff2d658f`。沿用原有 MIT 版权许可记录。

## 公开运行时补丁与重建范围

- `source/filminfo/`：公开版菜单、分组与本地化 C 源码，在构建时按当前选片、默认六槽与图标覆盖重新编译并链接到原地址。
- `assets/runtime/filminfo-layout.json`、`filminfo-rtos.zlib`、`filminfo-icons.zlib`：保留的 FilmInfo 运行时补丁描述、清理后的 RTOS 增量补丁（仅含非原厂修改与已核验的 59 款公开色彩数据；其中需要的原厂固件表格片段已剥离，构建时直接从用户提供的原厂 GR III 2.10 复制重建）以及 13 张追加的 GRSlot 原生图标。
