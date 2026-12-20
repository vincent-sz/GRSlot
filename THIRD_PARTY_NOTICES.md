# 第三方材料与授权范围

## 程序

GRSlot 自研程序与文档适用 MIT + NO CLAUDE License (MITNC-1.0)。Spektrafilm 数据适用 CC BY-SA 4.0，Spectral Film LUT 数据适用 MIT，Source Han Sans 字体适用 SIL OFL 1.1。Unicorn 由用户在本机安装，生成固件时必须用于离线 ARM 验证，仅编辑项目时可选，仓库不分发该依赖。

## 数据

Spektrafilm 作者为 Andrea Volpato。按 CC BY-SA 4.0 使用，原始许可及附加来源说明在 `licenses/SPEKTRAFILM_LICENSE.txt`。LiorMoment 的导出、白点和拟合修改按同一数据许可记录。本次筛选及命名调整见 `SOURCES.md`。

## 图标与字体

GRSlot 自研图标模板布局按 MITNC-1.0 提供。Source Han Sans 字体版权及 SIL OFL 1.1 全文在 `licenses/SOURCE_HAN_SANS_LICENSE.txt`。本包附描边后的图标。Studio Lite 的图标编辑器随附同字体的英数字子集 `studio-lite/web/icon-lettering.otf`，沿用随附 SIL OFL 1.1。

RICOH、GR、Kodak、Fujifilm、Adobe 等名称和标识归各权利人所有，用于说明兼容对象及风格来源。程序或模板许可不授予这些商标的额外权利。

## 厂商固件和用户文件

原厂固件及其中厂商资源由使用者自行提供。本仓库提供输入哈希和读取工具，完整固件及历史 RTOS 未随包分发。

用户自行提供的 LUT、图像和拟合参数按其原有来源及授权处理。它们不会因本地导入自动成为本仓库授权的数据。用户导入输出应保存在仓库以外。

35 款 Spectral Film LUT 预设来自 Alcedo 的 `spectral_film_lut` 导出包 `2026.10.01.1`。原包内 Jan Lohse 的 MIT 许可随附于 `licenses/SPECTRAL_FILM_LUT_LICENSE.txt`。原始导出和转换记录见 [CHANGELOG.txt](CHANGELOG.txt)。

历史完整底座和稀疏二进制补丁均未发布。

## 历史 ARM 模式来源（gr3-film-mods）

MIT License

Copyright (c) 2026 idontknownihil

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
