# GRSlot

GRSlot 为理光 GR III / GR IIIx 新增六个独立影像控制槽位。本仓库不分发任何固件文件，而是在你的 Mac 上用你自己的原厂固件（**GR III 原厂 2.10** `fwdc239b.bin` 或实验性支持 **GR IIIx 原厂 1.60** `fwdc243b.bin`）和随附开源预设直接生成对应固件。

当前版本支持随附 56 款预设选片（含新增 `LinksLumi 400`，已清理冗余的 Original Fit 重复项）、调整 Golden 六槽默认分配，以及自定义名称、分类、备注和图标。Studio Lite 可批量拟合 sRGB .cube、并排比较预览，并在本机切换独立的胶片项目。标准 GR III（原厂 2.10）现已同步升级 **五档画幅框与纯 JPG 裁切**（`3:2` / `40mm` / `4:3` / `65:24` / `1:1`，不影响 RAW）、**白色 HDF / 红色 800T 与黑柔风格（1/8·1/4·1/2）高光模拟**（仅作用于 JPG，不影响 RAW），以及 **机内 RAW 处理实时预览与出片**（进入 RAW 处理按 `Fn` 呼出左侧居中面板，支持画幅与滤镜同时叠加）和 **回放 DISP 第一页画幅/滤镜显示与手机可读 EXIF 照片说明**（含胶片名、画幅、滤镜）；同源运行时已由作者实机验收通过，公开 56 款打包固件已通过本机容器与 ARM 模拟校验（待实机确认）；GR IIIx（原厂 1.60）仍为实验性六槽构建，尚未包含画幅、滤镜与 RAW 后期功能，且待真机实测。

本次更新保留 59 款胶片的 UID、名称和默认槽位。42 款改用重新拟合的 M1 和原厂曲线、原厂 M2，其余 17 款保留历史拟合。旧版 59 款项目会沿用原选片和自定义设置，重新构建后这 42 款的外观会变化。

## 第一次使用

方式 A（网页点选，推荐）和方式 B（命令行 / Agent）均已支持，均只在本机处理原厂固件：

### 方式 A：在 Studio Lite 页面里选片并直接生成（推荐）

1. 准备好 Python 3.9+ 和 Unicorn 2.1.4（若未安装，在仓库根目录执行 `python3 -m venv .venv && .venv/bin/python -m pip install unicorn==2.1.4`）。
2. 双击 `studio-lite/启动 Studio.command`（会自动优先使用 `.venv`，端口被占用时也会自动切换空闲端口），或在仓库根目录运行 `.venv/bin/python -B studio-lite/app.py --port 0`。
3. 公开库默认已全选随附 56 款胶片（含新增 `LinksLumi 400`，最多可装 101 款，可导入 `.cube` 扩充）。你可以直接按默认生成，或点「**仅保留六槽胶片**」快速精简、再挑选喜欢的胶片并调整 Golden 六槽。
4. 点击页面右上角「**生成固件**」，核对一眼打包配置后拖入或选择你自己的 **GR III 原厂 2.10**（`fwdc239b.bin`）或 **GR IIIx 原厂 1.60**（`fwdc243b.bin`），点击「**开始生成固件**」。
5. 生成并通过离线校验后，点击「**在访达中显示固件**」即可直接拿到标准原名文件（拷入 SD 卡根目录时文件名必须保持 `fwdc239b.bin` 或 `fwdc243b.bin`，不能带 `(1)` 或日期后缀）。

### 方式 B：用 WorkBuddy / Agent 帮你操作

把 GitHub 下载的 GRSlot 文件夹在 WorkBuddy 或其他能操作本机文件和终端的 Agent 里打开，按你的需要复制下面两段口令之一：

- **① 自己进网页选片（推荐给想亲手挑胶片的用户）**：
> 请帮我启动 GRSlot Studio Lite，并在我能看到和操作的浏览器窗口中打开页面。先检查本机运行环境，使用随仓库附带的公开胶片库。我要自己选片和设置六槽，请保留服务运行并告诉我实际访问地址。不要用无头浏览器代替我操作，也不要提前生成固件。

- **② 一键按默认预设直接生成**：
> 请帮我把 GRSlot 装到固件里。请读取仓库的 README.md 和 AGENTS.md。我第一次用，请直接用仓库随附的公开预设。我的官方原厂固件（GR III 2.10 或 GR IIIx 1.60）在［把文件路径贴在这里］。请在本机生成固件并完成离线安检，完成后把生成的固件文件路径、检查回执路径、SHA-256、适用机型和实机验证状态发给我，不要操作 SD 卡。

离线构建依赖 macOS、Python 3.9+、Apple Command Line Tools，以及当前 Python 环境里的 Unicorn 2.1.4。Agent 可以先查有没有装好。如果只有 Unicorn 缺失，可以在仓库目录建立一个单独的 Python 环境：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install unicorn==2.1.4
```

如果 WorkBuddy 提示默认 Python 找不到 Unicorn，把已安装 Unicorn 的 Python 路径发给它，让它用该解释器继续运行。WorkBuddy 实跑使用的是 Python 3.12.13 和 Unicorn 2.1.4。

也可以在仓库目录手动构建。用刚创建的环境时，把下面的 `python3` 换成 `.venv/bin/python`：

```bash
python3 -B studio-lite/build_firmware.py --bundled \
  --firmware "/你的路径/fwdc239b.bin" --output "$HOME/Desktop/GRSlot-首次构建"
```

首次成功后，双击 `studio-lite/启动 Studio.command`，在 Studio Lite 里用随附 56 款胶片调整选片、六槽默认或自定义图标并保存项目。构建时把 `--bundled` 换成 `--project "已保存项目的路径"`。含自定义拟合胶片的 Studio Lite 项目使用同一条 `--project` 命令，拟合参数随项目 JSON 保存。拟合与多项目 API 见 [Studio Lite API](studio-lite/API.md)。

每次构建在仓库外选一个新输出目录（Studio Lite 页面生成的结果保存在各项目的本地 `builds/` 下）。里面有生成的固件（`fwdc239b.bin` 或 `fwdc243b.bin`）、SHA-256 校验值、Studio 项目和检查回执。`PASS_OFFLINE_ARM_CONTAINER` 表示构建通过电脑上的容器与 ARM 检查；`camera_status` 记录实机状态（集成画幅、滤镜与 RAW 后期后的公开 56 款新构建、自定义项目及 GR IIIx 1.60 实验构建均为 `NOT_TESTED`）。

FilmInfo 的回放沿用 Golden 槽位的显示规则。重新给槽位分配胶片后，旧照片的槽位图标会按当前分配显示。[构建来源和验证状态](references/build-status.md)

## 实机版的功能

这六个 **Golden 槽位**独立于机内原生槽位，每槽都能自定义胶片，使用原生影像控制的九项参数，并添加原厂颗粒（Grain）。

导入的胶片预设可用于拍摄时的实时成像，也能在机内处理 RAW 时重新选用。Golden 槽位里的彩色预设也能使用原机黑白滤镜的「颗粒感」（Grain）。回放照片时，按 DISP 切到详细信息页，可以查看拍摄或机内 RAW 处理所用的胶片预设，以及影像控制参数和颗粒设置。

在标准 GR III（原厂 2.10）上，本次升级还内置了以下纯 JPG 独立功能（均不改动 RAW/DNG）：

- **五档画幅框与中心裁切**：挂载到原生 ADJ 裁切快捷键，提供 `3:2`（原机 28mm）、`40mm`（3:2 等效 40mm 裁切）、`4:3`、`65:24`（XPan）、`1:1` 五档。取景界面保留完整 3:2 画面并叠加半透明遮罩与白色画框，拍摄后同步裁切 JPG 主图与回放预览，开关机自动记忆。
- **胶片参数快捷入口**：位于 `GRSlot+ → 胶片参数`（`Film Recipes`），点入后自动聚焦相机当前正在拍摄的胶片槽位，按 OK 直达该胶片的参数备注页（支持多页备注全宽翻页），方便对照写入 ADJ。
- **软件高光模拟（白色 HDF / 红色 800T / 黑柔风格）**：位于 `GRSlot+ → HDF` 与 `GRSlot+ → 黑柔风格` 菜单，提供关闭、白色 HDF（弱/中/强）、红色 800T 光晕（弱/中/强）及黑柔风格（`1/8` / `1/4` / `1/2`，双层柔光保黑位、零去饱和，与 HDF 自动互斥防误叠加），仅在 JPG 编码前生效，开关机自动记忆。
- **机内 RAW 处理实时预览与出片**：在照片回放进入机内「RAW 处理」后，按机身闲置的 `Fn` 键可在左侧居中呼出「GRSlot 后期」小面板（避开原生顶部/底部/右侧菜单），支持同时叠加 5 档画幅与 10 档滤镜、实时预览背景变化并按原厂 `OK 执行` 导出成片 JPG（不破坏原 RAW）。
- **回放参数页显示与手机可读 EXIF 说明**：新拍 JPG 与机内 RAW 后期导出的 JPG 会自动将本次实际使用的胶片名、画幅比例与滤镜状态写入标准 EXIF 照片说明（例如 `GRSlot: LinksLumi 400 | 65:24 | BlackMist 1/4`），导进手机相册、电脑预览或 Lightroom 均直接可见；在相机回放按 `DISP` 进入详细信息第一页时，底部空白行同步显示本张照片的画幅与滤镜（如 `65:24 | BM 1/4`、`4:3 | 800T Hi`），默认 3:2 且关滤镜的新图与纯 RAW 自动隐藏留白。

你可以在 Studio Lite 页面拟合 sRGB LUT，也可以基于随附 56 款胶片用机内原生参数微调，做出自己的相机直出（SOOC）效果。

[简体中文使用说明](docs/guide.md) · [English user guide](docs/guide.en.md) · [56 款胶片清单](assets/library.json) · [Agent 工作流程](SKILL.md)

## 作者实机展示

| 新增影像控制槽位 | 机内 RAW 处理 | 彩色预设的原厂颗粒 |
| --- | --- | --- |
| ![001：GRSlot 新增影像控制槽位](docs/images/camera-demo/001.jpg) | ![002：机内 RAW 处理的 GRSlot 槽位](docs/images/camera-demo/002.jpg) | ![003：彩色预设的颗粒感设置](docs/images/camera-demo/003.jpg) |
| 001 · 在机身「影像控制」中选择 GRSlot 新增的槽位。 | 002 · 在机内处理 RAW 时，也能选择 GRSlot 槽位里的胶片预设。 | 003 · 彩色预设也能使用原厂「颗粒感」，图中设为 1 档。 |

| DISP 回放 · 拍摄时使用的预设 | DISP 回放 · 机内后期使用的预设 |
| --- | --- |
| ![004：DISP 回放显示拍摄时使用的 Vision3 5207](docs/images/camera-demo/004.jpg) | ![005：DISP 回放显示机内 RAW 处理时使用的 Ultramax 400](docs/images/camera-demo/005.jpg) |
| 004 · 回放详细信息显示拍摄时使用的 Vision3 5207。 | 005 · 回放机内 RAW 处理后的照片，详细信息显示所用的 Ultramax 400，颗粒为 1 档。 |

![GRSlot 菜单预览：六个 Golden 槽位及六款胶片图标](docs/images/six-slots.png)

*当前公开 59 款固件的 ARM 离线渲染预览。图中六槽为默认分配示例。*

## 在相机上是什么样

以下为当前公开 59 款版本在相机中文界面下的真实 ARM 离线渲染预览（[简体中文 6 屏总览大图](docs/images/menu-overview-zh-cn.png)）：

| GRSlot+ 四项主菜单 | 胶片分类（公开 59 款） | 胶片操作 |
| --- | --- | --- |
| ![GRSlot+ 四项主菜单：更换胶片、胶片参数、HDF、恢复默认](docs/images/grslot-main-menu.png) | ![胶片分类：公开 59 款分类计数](docs/images/categories.png) | ![胶片操作：装入槽位、收藏、胶片资料、返回](docs/images/film-actions.png) |

| 胶片参数（双页备注 1/2） | HDF 高光模拟（七档菜单） | Golden 六槽选择 |
| --- | --- | --- |
| ![Ultramax 400 胶片参数与推荐设置 1/2](docs/images/film-info.png) | ![HDF 高光模拟：关、白色 HDF 弱中强、红色 800T 弱中强](docs/images/hdf-menu.png) | ![Golden 六槽选择](docs/images/six-slots.png) |

<details>
<summary>展开看 Portra 800 的六个版本</summary>

![Portra 800 的 Spektrafilm、Push 和 Spectral 版本](docs/images/portra-800-versions.png)

</details>

### 胶片图标

![Ultramax 400、Gold 200、Portra 400、Pro 400H、Vision3 5207、C200 的原始像素图标](docs/images/film-icon-gallery.png)

*与上方六槽使用同一套图标。40×40 原像素等比放大三倍。*

这些图标可以在 **Studio Lite** 里自定义。打开胶片资料，点「更换图标」导入自己的图片，或点「自定义图标」修改文字、配色、分隔线和色条。编辑器会以 40×40 像素预览，文字和长度以界面提示为准。

## Studio Lite 进阶：拟合 LUT 与导入个人库

![Studio Lite 的胶片库和 Golden 六槽](docs/images/studio-lite/six-slots.png)

常规选片和直接生成固件请参考顶部「第一次使用 · 方式 A」。除了默认 59 款公开胶片外，你也可以在 Studio Lite 里导入自己的 `.cube` 或个人胶片库：

在顶部点「新建本地项目」或切换到已有项目，再展开「导入 .cube LUT 并自动拟合」。选择或拖入输入与输出均为 sRGB 的 .cube 文件。点击已完成的任务，用内置样图或自己的 JPG/PNG 查看原 LUT 和 GR III 拟合模拟效果。填好名称、品牌分类和备注后，点「加入当前项目」或「一键全部加入」。新胶片会出现在胶片库和 Golden 六槽中，可在右上角生成固件。每个项目最多同时选择 101 款胶片，项目与素材保存在 Git 忽略的 `studio-lite/local-projects/`。

拟合需要 NumPy、SciPy 和 Pillow。在仓库根目录，用启动 Studio 的同一个 Python 环境运行 `pip install -r studio-lite/requirements-fit.txt`，然后重启 Studio。如果使用 `.venv`，运行 `.venv/bin/python -m pip install -r studio-lite/requirements-fit.txt`。

已有 GRSlot 原生参数库时，可在仓库根目录导入为独立项目。项目 JSON 会保存原生 M1、曲线、M2 和 RGBA 图标字节，构建可直接读取同一份 JSON。

```bash
python3 -B studio-lite/import_personal_library.py --source "/源工作目录" \
  --project-id personal-library --title "我的胶片库"
```

源目录需包含 `FILM_LIBRARY.json` 或 `inventory/film-bank-addressed.json`、原生参数文件、图标和完整六槽分配。导入后在网页顶部的项目菜单中选择它。已有同 ID 的项目时，脚本需要显式传入 `--overwrite` 才会替换胶片库和配置。

## 使用范围与免责声明

GRSlot 是独立社区项目，与理光无隶属或授权关系。原厂固件由使用者自行通过官方渠道取得。厂商名称和标识归各自权利人。使用或分享 LUT、图标和其他素材前，请确认相应授权。

### 固件版本限制

**目前唯一已完成作者真机实测的底座是标准 GR III 官方 2.10；GR IIIx 官方 1.60 为实验性支持，尚未在真机实测。** 评估上机兼容性时，请在机身上核对机型和当前固件版本，再单独校验电脑上的原厂更新文件。

- **标准 GR III（官方 2.10）**：唯一已完成实机验收的底座。高于 2.10 时停止，理光明确说明安装 2.21 后无法退回旧版本。[理光 GR III 固件说明](https://www.ricoh-imaging.co.jp/english/support/digital/gr3_s.html)
- **GR IIIx（官方 1.60 · 实验性）**：经逐字节对比，GR IIIx 官方 1.60 的底层系统架构、图标库与 GRSlot 改动位置完全兼容（仅 31 个机身识别/时间字节不同且自动原样保留），现已支持本机生成并通过容器与 ARM 启动校验，**但尚未在真实 GR IIIx 机身刷机测试**。若机身已升至 GR IIIx 官方 1.71，无法降级回 1.60，请勿使用。[理光 GR IIIx 固件说明](https://www.ricoh-imaging.co.jp/english/support/digital/gr3x_s.html)
- **机身使用第三方固件**：不要混刷或叠加。只有在该机身有适用且已确认可行的恢复流程时，才先恢复对应版本的官方原厂固件（GR III 2.10 或 GR IIIx 1.60）。无法确认能恢复，就停止使用这套流程。

### 机型兼容性

- **GR III（官方 2.10）**：已支持本机生成（含六槽胶片 + 五档画幅框/纯 JPG 裁切 + 白色 HDF / 红色 800T 高光模拟）；同源运行时已由作者实机验收，当前升级后的公开 59 款打包固件已通过本机容器与 ARM 校验，待实机确认（回执 `camera_status` 为 `NOT_TESTED`）。
- **GR IIIx（官方 1.60）**：已开放实验性本机生成（输入与输出均为 `fwdc243b.bin`），目前处于「已通过本机容器/字节/ARM 校验、待真机实测」状态，请谨慎试用。
- **GR IV（GR4）**：未在本项目中适配或验证，当前工具不可用于 GR4 固件。

### 风险与免责声明

**请勿将本仓库的方法、配置或产物叠加到其他第三方固件上。** 不同固件的改动可能冲突，导致异常、数据丢失、无法开机或永久变砖，也可能影响保修。自行进行固件实验前，请备份照片和设置，并核对适用的官方恢复条件和使用条款。

仓库里的菜单图来自已实测的特定版本。Agent 校验通过只说明文件、配置和胶片数据符合当前检查规则。每份新生成的固件都需要独立验证，已有实机记录不能沿用到新的机型、版本或胶片组合。反馈问题时，请提供机型、版本、文件 SHA-256 和复现步骤，勿上传原厂或修改版固件。

本项目按现状提供。在适用法律允许的范围内，作者不对使用、混刷或自行刷机造成的损失承担责任，且不提供刷回原厂、救砖或维修服务。依法不得排除或限制的责任仍适用。[使用前提与风险](references/usage-and-risk.md) · [许可证](LICENSE)

## 致谢

- 感谢 **Andrea Volpato** 开源 Spektrafilm，随附 16 款相机拟合预设的数据适用 CC BY-SA 4.0。[Spektrafilm](https://github.com/andreavolpato/spektrafilm)
- 感谢 **Jan Lohse** 开源 Spectral Film LUT，35 款拟合预设的源项目采用 MIT，输入经 Alcedo 导出和色彩空间转换。具体来源及导出包版本见 [派生记录](CHANGELOG.txt)。[Spectral Film LUT](https://github.com/JanLohse/spectral_film_lut)
- 感谢 **zidage 和 Alcedo Studio 贡献者**。Alcedo Studio 的胶片库包含 Spectral Film LUT 和 Spektrafilm，本仓库的 35 款 Spectral 拟合预设以 Alcedo 导出的 CUBE 为中间输入。[Alcedo Studio](https://github.com/zidage/AlcedoStudio)
- Inspired by [DARKSLIDE GR](https://github.com/LiorMoment/darkslide-gr).

GRSlot 自研程序与文档按 **MITNC-1.0** 提供。第三方数据、字体和其他材料保留各自的许可。逐款署名及文件指纹记录在胶片清单。[来源说明](SOURCES.md) · [第三方声明](THIRD_PARTY_NOTICES.md) · [胶片清单](assets/library.json)

## 作者

- 小红书主页名称：Vincent郑大钱🌊
- 小红书号：493659547

## 请我喝杯咖啡 ☕

GRSlot 会继续保持免费开源。

如果它让你的 GR3 变得更好玩，也恰好帮你省下了一些折腾的时间，欢迎请我喝杯咖啡：

- [在爱发电请我喝杯咖啡](https://afdian.com/a/vincentzdq)（单次支付，不会自动续费）

> 赞助完全自愿，仅用于支持作者个人业余整理、实拍测试与维护文档的时间，不涉及任何功能解锁、刷机服务或一对一技术支持。
