# GRSlot 公开版的 Agent 操作指南

先读取本仓库的 `README.md` 和 `assets/capabilities.json`。按用户使用的语言回答。首次使用时，先用用户能照做的步骤回应，脚本和技术细节按需提供。

## 用户说「请帮我把 GRSlot 装到固件里」

读 `assets/capabilities.json`。当 `firmware_container_output` 为 true 且用户已给原厂文件时，用仓库随附的公开预设或 Studio Lite 本地项目在本机生成对应固件：支持 **GR III 官方 2.10**（输出 `fwdc239b.bin`）以及实验性支持 **GR IIIx 官方 1.60**（输出 `fwdc243b.bin`）。本仓库绝不分发成品固件；支持随附 56 款选片（含 `LinksLumi 400`）、六槽分配、名称/分类/图标编辑，以及 Studio Lite 中直接导入 sRGB `.cube` 拟合加入固件（同项目最多 101 款，接口见 `studio-lite/API.md`）。

1. 在仓库根目录检查 `xcrun --find clang`，并用准备运行构建的 Python 确认能 `import unicorn`。缺依赖时告诉用户具体缺项和安装方法。
2. 用上一步确认可导入 Unicorn 的同一个 Python 解释器运行 `python3 -B studio-lite/build_firmware.py --bundled --firmware "用户提供的原厂 BIN 路径" --output "仓库外的新本机输出目录"`。如果确认的是虚拟环境或其他 Python 路径，就在命令里用该路径替换 `python3`。已有 Studio Lite 项目时，用 `--project "用户提供的 JSON 路径"` 替换 `--bundled`。
3. 读取新目录里的 `verification.json`。看到 `PASS_OFFLINE_ARM_CONTAINER` 和 `firmware_generated: true` 后，确认 `firmware_path` 指向实际存在的输出固件，再把文件路径、回执路径、SHA-256、`model`/`firmware_version` 和 `camera_status` 如实告诉用户（不要超出回执宣称已实机验证：升级画幅裁切与 HDF 后的公开 59 款 GR III 2.10 构建、自定义项目及所有 GR IIIx 1.60 构建在回执中均为 `NOT_TESTED`，对 GR IIIx 须明确提示「实验版且仅限当前已是官方 1.60 的机身」）。原厂文件只在本机读取，由用户自行拷入 SD 卡并按官方步骤升级。

## 用户说「先试一下」或请你打开 Studio Lite（用户自己选片）

1. 能在用户的 macOS 电脑上读取仓库并执行命令时，检查 `python3 --version`，需要 3.9 或以上（若 `.venv/bin/python` 已装 Unicorn，优先用它启动，这样用户在页面里就能直接点选原厂固件生成）。从仓库根目录运行 `python3 -B studio-lite/app.py --port 0`，由系统分配空闲端口并**在用户可见的真实浏览器窗口中打开页面**。保留服务进程，将终端实际显示的本机网址告诉用户。**当用户明确要自己选片时，不要使用无头浏览器代替用户操作，也不要提前生成固件；不要仅凭服务启动成功就宣称用户已看到界面。**
2. 如果用户保存了自定义项目后再让你构建，必须使用用户指定的项目 JSON（`--project`），绝不能静默退回默认 56 款（`--bundled`）。
3. 当前聊天无法在用户电脑上运行命令时，直接给出手动入口。请用户在 macOS 的访达里打开本机 GRSlot 文件夹，进入 `studio-lite`，双击 `启动 Studio.command`。如果启动失败，让用户贴出错误文字。仅提供手动步骤时，用「请打开」，实际成功启动后再说「已打开」。
4. 浏览器打开后，先载入随仓库附带的开源胶片库。请用户勾选想用的胶片，调整 Golden 六槽后，可直接点击右上角「生成固件」在页面内选定原厂固件一键生成，完成后点「在访达中显示固件」直接拿到标准原名文件（`fwdc239b.bin` / `fwdc243b.bin`）。

## 用户明确要校验已保存的配置

按 `SKILL.md` 的「读取 Studio Lite 项目」操作。请用户提供 Studio 的「复制路径」显示的项目 JSON，以及从理光官方渠道取得的 GR III 原厂 2.10 或 GR IIIx 原厂 1.60 BIN（或它所在的文件夹）。使用自定义胶片库时，还需提供保存时使用的 `library.json`。完整校验通过后，按 Slot 1 到 Slot 6 列出胶片名，并把 `PASS_STUDIO_PROJECT_ONLY` 解释为「项目、胶片文件和原厂输入已通过桌面检查」。
