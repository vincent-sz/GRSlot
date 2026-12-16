# 菜单自定义

用户已批准整套成功版 UI 纳入 skill，并允许其他使用者自行修改。

## 源码与资源

- `source/filminfo/menu.c` 为当前分发包的菜单主体，保留枚举编号 MAIN；标准 GR III 2.10 构建会启用 `GRS_ENABLE_ASPECT_HDF`，外层 `GRSlot+` 子菜单扩展为「更换胶片」「胶片参数」「HDF」三项（「胶片参数」自动聚焦当前拍摄槽位并直达该槽胶片资料页），并引入 `aspect_frame.inc`（五档画幅框 + 纯 JPG 裁切 + ADJ 挂钩）与 `hdf_halation.inc`（白色 HDF / 红色 800T 高光模拟）。GR IIIx 1.60 构建不启用该宏，保持原单行外层子菜单。
- `source/filminfo/core.c` 为既有 Assignment journal 逻辑。
- `source/filminfo/p4a.h`、`native_font.inc`、`native_frame.inc` 为现有 ABI 和绘制适配。
- `assets/icons/films/` 提供 59 款胶片的 40×40 RGBA，首批 12 款另有 PNG、描边 SVG 和布局数据。
- `assets/icons/ui/` 提供菜单图标 SVG 和原始图标数据。

构建器从 `film_bank.h`、`library_data.h`、`families.h` 生成当前所选胶片和默认槽位的头文件，并在 FilmInfo 原地址重新链接菜单。固定的原生地址与原厂输入 SHA 绑定。

## 可修改内容

菜单文案、胶片显示名称、图标、分类、分类顺序、胶片排列、收藏构建配置、页面布局、焦点样式及按键导航均属于允许的自定义范围。修改以用户请求为边界，优先复用现有绘制和导航实现。

当前成功版导航为 SLOTS → ENTRY → CATEGORIES → FAMILIES（分组品牌）→ GRID（多版本）→ ACTION；单版本从 FAMILIES 直达 ACTION，其他大类从 CATEGORIES 进入 GRID。安装、详情和恢复默认拥有对应确认或返回路径。ACTION 包含 Install to Slot、Favorites: Build Config、Film Info、Back。收藏按构建配置生效。

固定六槽和颜色链身份属于当前平台契约。修改菜单页数不等于扩大 Image Control 槽位数量。

## 联动验证

精简或新增胶片时，同时检查分类计数、空分类、翻页、名称和图标指针、film order、默认映射、Restore Current 和 Restore All。导航修改覆盖首尾循环、上下左右、拨轮、确认及逐级返回。

原生 Select 视图复用会保留绘制回调。`grs_draw` 绘制前须通过活动面板检查（当前平台 `0x540c5a58`，GRSlot 面板 `0x02000141`）。复用平台时核对该绑定，回归覆盖 Fn、感光度、ADJ 等原生菜单、原厂 underlay 和 GRSlot 返回。

文字和布局需检查 LCD 宽度、分页及焦点范围。新资源不得覆盖原厂资源。保持参数、Grain、持久化和 RAW/Playback 的实际消费者关系。

当前包可交付源码修改和参数准备，完整固件输出受平台重建缺口约束。

新视图须同时接入按键与绘制。BrandFilm 初版因 FAMILIES 漏进绘制条件而出现空白，Fix1 已补齐。验证必须确认原生文字、卡片、焦点及实际 paint callback，单色背景变化会造成漏检。
