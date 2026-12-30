# GRSlot 使用说明

简体中文 · [English](guide.en.md)

GRSlot Studio Lite 在本机浏览器里管理胶片库、Golden 六槽与自定义 LUT 拟合。你可以选用随附的 56 款预设（含新增 `LinksLumi 400`），或直接拖入 sRGB `.cube` 自动拟合（同项目总计最多 101 款），修改名称、分类、图标和备注，然后直接在本机生成固件或把项目 JSON 交给 Agent 校验。

**先用随附开源预设生成一次固件，再尝试在 Studio Lite 中调整选片、六槽、图标或导入自己的 sRGB `.cube`。** 首次构建请参见[仓库首页](../README.md#第一次使用)。当前阶段已支持随附 56 款选片、六槽默认分配、自定义名称/分类/图标、sRGB `.cube` 自动拟合（含单画幅滑动/同画对比预览）以及本地项目隔离；标准 GR III 2.10 构建还内置五档画幅框/纯 JPG 裁切（ADJ 裁切入口：`3:2` / `40mm` / `4:3` / `65:24` / `1:1`）、`GRSlot+ → 胶片参数` 快捷查看（自动停在当前拍摄槽位并支持多页全宽备注翻页）、白色 HDF / 红色 800T 与黑柔风格（`1/8`·`1/4`·`1/2`，与 HDF 自动互斥，仅作用于 JPG，不影响 RAW）、机内 RAW 处理 `Fn` 左侧面板（画幅+滤镜叠加实时预览与导出 JPG）、回放 DISP 第一页画幅/滤镜状态显示与手机/电脑可读 EXIF 照片说明（含胶片名、画幅、滤镜）以及自动一键安检门（`preflight_gate.py`，含 RAW 后期与回放/EXIF 回归校验）。接口细节见 [Studio Lite 本机 API](../studio-lite/API.md)。[当前构建状态](../references/build-status.md)

## 1. 看相机菜单和胶片图标

![六槽菜单](images/six-slots.png)

[简体中文菜单总览 · 6 屏](images/menu-overview-zh-cn.png) · [旧版英文总览 · 12 页](images/menu-overview-en.png)

![六款胶片图标](images/film-icon-gallery.png)

简体中文菜单预览来自当前公开 **59 款**版本的真实 ARM 离线渲染（注：现行 GRSlot+ 主菜单已升级为五项，新增黑柔风格入口；机内 RAW 处理按 `Fn` 可呼出左侧居中后期面板）。菜单里的六槽名称和图标会随槽位分配变化。

## 2. 在 Studio Lite 选片、配置六槽

在 macOS 上准备 Python 3.9 或以上。双击 `studio-lite/启动 Studio.command`，或在仓库根目录运行：

```bash
python3 -B studio-lite/app.py
```

页左选分类，中间勾选要用的胶片，右侧按顺序给 Golden 槽位 1 到 6 分配胶片。每个槽位须指向已勾选的胶片。同一款可以分给多个槽位。

![Studio Lite 里选了六款胶片，并设置了 Golden 六槽](images/studio-lite/six-slots.png)

点击胶片卡片打开「胶片资料」。用「更换图标」导入图片，或点「自定义图标」编辑文字与配色。备注例如「5500K，适合晴天街拍」，会完整保存在本地项目。机内自由文本显示仍待验证。

![Studio Lite 自定义图标编辑器](images/studio-lite/icon-editor.png)

六槽设置定义的是**默认胶片**。已有 GRSlot 机身可能继续沿用之前保存的分配，只有执行对应的「恢复默认」才会采用新默认。

## 3. 保存项目，本地生成或交给 Agent

点击右上角「保存项目」。若本机已安装 Xcode Command Line Tools 与 Unicorn 2.1.4，也可以直接点击右上角「**生成固件**」，把自己的官方原厂固件（**标准 GR III 原厂 2.10** `fwdc239b.bin` 或实验性支持的 **GR IIIx 原厂 1.60** `fwdc243b.bin`）拖入页面，在本机一键生成并下载固件。

如果改用 Agent 校验，点击「复制路径」取得 `project.json` 路径，并准备好对应机型的官方原厂固件文件（或所在文件夹）。涉及机身时还要在相机上确认机型和当前版本，版本高于 GR III 2.10 或 GR IIIx 1.60 时停止。[使用前提与风险](../references/usage-and-risk.md)

可以把下面这段交给 Agent：

> 请按 GRSlot 的 SKILL.md 校验我的 Studio Lite 项目。项目 JSON 在「本机路径」，标准 GR III 原厂 2.10 文件在「本机路径」。请列出勾选胶片、Golden 六槽、图标和备注，告诉我校验结果。

Agent 可以在仓库根目录运行：

```bash
python3 -B studio-lite/check_project.py \
  --project /absolute/project.json \
  --firmware /absolute/official-folder
```

结果里的 `slots` 按槽位 1 到 6 排列，`selected` 包含胶片 UID、显示名、分类、备注和图标摘要。比对 `project_sha256` 可确认这次检查的是哪一份 JSON。`PASS_STUDIO_PROJECT_ONLY` 代表配置、资产与原厂输入检查通过。

## 4. 可选：使用自己拟合的 LUT

第一次请先用随仓库附带的开源胶片预设跑通选片、六槽分配和保存。需要完整桌面校验时，也先用这份项目校验，再回来导入自己的预设。

在 Studio Lite 直接导入有权使用的 sRGB .cube，比较 OwnFit 预览后保存项目。仅需离线配置随附库的选片和六槽时，可运行以下命令。

```bash
python3 scripts/prepare_library.py --select 5 8 9 --slots 5 8 9 5 8 9 --output /absolute/prepared-library
python3 -B studio-lite/app.py --library /absolute/prepared-library/library.json
```

保存后，除了 JSON 和原厂文件路径，还要让 Agent 使用同一份本地胶片库，校验命令加 `--library /absolute/prepared-library/library.json`。Studio 项目会校验库指纹，UID 本身无法还原自定义 LUT 的拟合参数。
