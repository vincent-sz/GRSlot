# 验证要求

## 已提供的准备工具

运行 `python3 -m unittest discover -s tests -v`。指定 `GRSLOT_OFFICIAL_FIRMWARE` 后执行真实原厂容器集成检查。工具必须拒绝错误 SHA、IIIx/其他机型 profile、缺少拟合、来源不匹配、preview 冒充原件、范围声明缺失、非有限数值及参数溢出。

`verify_assets.py` 对照清单逐一核验 profile、三个原生数据文件、原生整数编码、图标尺寸、59 款唯一身份及默认六槽。使用 `python3 scripts/verify_assets.py /absolute/prepared-project` 校验实际交付目录，核对所选胶片与六槽，并检查每款必需文件的完整集合。

`tests/verification.json` 是旧版历史记录。当前结果以本次命令实跑为准。

导入测试区分原厂集成检查和模拟输入校验。模拟原厂检查的测试不能充当实际容器或相机证据。

## 发布前验收

本地构建器通过内置检查及磁盘读回后保存 `fwdc239b.bin`。本次检查覆盖原厂 SHA-256、RTOS、ICONBIN、六槽冷启动调用约定、预设索引、原生图标与文字别名和实际容器读回。只有与已实机确认的默认 59 款构建逐字节一致时，回执的 `camera_status` 才标为 `CAMERA_PROVEN_SAME_SHA`；自选删减或修改图标生成的新文件会标为 `NOT_TESTED`，需由使用者自行评估与验证。

必须对实际产物完成以下检查。

1. 严格输入 SHA 和源版本锁，所有修改可追踪，稳定基线受保护。
2. ARM 分支、literal、ABI、栈、真实 public/processing/RAW/DNG 映射及回退消费者。
3. 六槽×三组独立参数，Grain 隔离，切换、冷启动、损坏与失败时的持久化行为，旧 UserData/U/BOX 边界。
4. Install、两种 Restore、冷启动均保留用户九项参数和 Grain，禁止重新引入 Recipe 写入。
5. 完整 UI 页面、分类计数、默认映射、资源、导航及恢复默认；复用视图后其他菜单的显示与按键隔离、原生绘制保全以及 GRSlot 返回。
6. DNG、RAW 显影、Playback/DISP 和 Grain 对应路径，原厂与非 Golden 回归。
7. 每个容器 block 的边界和允许变化，解码与重封装往返、编码和解码 sum32、确定性重建、磁盘读回及完整最终 SHA。
8. 发布准入扫描覆盖源文件、数据、历史残留模块和 Git 历史。仅检查菜单条目不能替代资产与历史扫描。

每项验收的结果和覆盖范围随该次发布记录。

## 实机证据

- **公开版默认 59 款历史实机基线（无画幅/HDF）**：SHA-256 `44b41c72358f37ad1b3a00afd5c0c34b24e2787dc914b33e8b88c58475207c2e` 于 2026-11-22 获作者（Vincent）实机确认通过：正常开机、六槽切换与拍照直出（含颗粒）、GRSlot 菜单选片换卷与恢复默认（保留九项参数与颗粒）、Fn/ISO/ADJ 原生菜单无串扰、机内 RAW 处理、回放 DISP 显示胶片名/图标/颗粒均正常。
- **画幅裁切 + 白色 HDF / 红色 800T 升级说明**：同源 GR III 2.10 运行时（含 `GRS4A_CFM`/`GRS4A_HFM` 独立持久化、`0x5503a080`/`0x5503a0c0` 零堆冲突状态区、开机 BSS 清零扩展与同步快门 token 门控）已于 2026-12-15 在作者真机上通过全部五档画幅、HDF/800T 强弱与关机记忆验收；升级后的公开 59 款构建已通过本机容器、ARM 模拟与 RAM 安全门禁校验，回执 `camera_status` 仍如实标注为 `NOT_TESTED`，待实际刷机确认。
- **历史构建来源**：ButtonMenuFix（SHA `32b6c4ffe15acd69f9b69c090ebbf6e04bb6fabc31d46f1788daf91cfa578d0d`）于 2026-11-15 获作者确认按钮菜单修复成功。每个新生成的固件的电脑验证、SD 读回和用户相机验收分别记录，并关联具体 SHA。
