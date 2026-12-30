# Studio Lite 本机 API

Studio Lite 只监听 `127.0.0.1`。使用同一个 Python 环境安装 `requirements-fit.txt` 中的 NumPy、SciPy、Pillow 可启用拟合与预览。固件生成沿用 Apple Clang 与 Unicorn 要求。使用随附库时，项目默认保存在 `studio-lite/local-projects/`，拟合任务的临时文件保存在各项目的 `uploads/`。任务状态和预览保留到手动移除、服务器关闭或队列回收。

所有 POST 和 DELETE 请求都带 `X-GRSlot-Client: studio-lite`。JSON 请求使用 `application/json`。有项目归属的写请求使用查询参数 `?project_id=<id>`，默认项目的 ID 为 `default`。浏览器打开 `/?project_id=<id>` 可编辑该项目。

| 方法和路径 | 输入与结果 |
| --- | --- |
| `GET /api/health` | 返回 `studio`、`code_hash` 和 `pid`；启动器用 `code_hash` 判断运行中的后台是否为当前代码版本，不一致时自动重启 |
| `GET /api/build-environment` | 实时检测本机 Clang 与 Unicorn 2.1.4，返回 `ready`、`has_unicorn`、`has_clang` 和可用 `python` 路径 |
| `GET /api/projects` | 返回项目 ID 和名称 |
| `POST /api/projects` | 传 `{"name":"My Project"}`，返回新项目及 ID |
| `GET /api/project?project_id=<id>` | 读取项目、revision 和胶片清单 |
| `POST /api/project?project_id=<id>` | 保存完整项目对象，其中包含读取时的 revision |
| `POST /api/build?project_id=<id>` | 以 `application/octet-stream` 上传原厂 BIN，传请求头 `X-GRSlot-Revision`。构建使用该 revision 的快照 |
| `POST /api/lut/jobs?project_id=<id>` | 传 `{"files":[{"name":"look.cube","data":"<base64>"}]}`，返回各文件的 job ID。每批 1–16 份，单份最多 24 MiB，请求体最多 96 MiB |
| `GET /api/lut/jobs?project_id=<id>` | 列出当前项目在本次 Studio 会话中的拟合任务 |
| `GET /api/lut/jobs/<job>?project_id=<id>` | 返回 `queued`、`validating`、`fitting`、`complete` 或 `error`，以及进度、校验拦截原因、指标和可用的预览 URL |
| `DELETE /api/lut/jobs/<job>?project_id=<id>` | 无请求体。支持移除任意状态的队列项，成功返回 HTTP 200 和 `job_id`。已移除或不属于该项目的任务返回 HTTP 404 |
| `GET /api/lut/jobs/<job>/source.jpg?project_id=<id>&v=<version>` | 返回未套 LUT 的 JPEG，取自随附样图或上传的照片，与原 LUT、拟合效果预览同尺寸 |
| `POST /api/lut/jobs/<job>/preview?project_id=<id>` | 以 `application/octet-stream` 上传 JPEG/PNG。请求接受后轮询状态，`preview_pending` 完成时读对应 JPEG |
| `POST /api/lut/jobs/<job>/add?project_id=<id>` | 传 `revision`、`name` 和 `category`，可加 `icon`、`icon_design` 和 `notes`。返回新胶片 UID、完整项目和新 revision |
| `POST /api/lut/jobs/add?project_id=<id>` | 传 `revision` 及 `items` 数组，每项包含 `job_id` 和单项添加的胶片资料。成功时一次保存并返回完整项目及 `uids` |

任务状态和任务列表的每项均包含 `source_preview_url`、`original_preview_url`（原 .cube LUT）和 `fitted_preview_url`（GR III 拟合）。对应地址也可从 `previews.source`、`previews.original` 和 `previews.fitted` 读取。渲染成功后，三张图共用新版本号。渲染失败时，`preview_error` 返回错误，先前的地址和图片仍可用。

移除后，任务及预览立即无法访问。排队的工作取消并立即清理上传文件，已开始的校验、拟合或预览渲染退出后清理临时文件并丢弃结果。添加接口收到已移除的 job ID 时返回 HTTP 404，整批均不写入项目。已加入项目的胶片会保留。

保存、添加和生成遇到过旧 revision 时返回 HTTP 409 和 `code: "revision_conflict"`。可重新读取项目再合并页面改动。拟合预览和指标使用 Base256 近似成像模型。缺少色域标记的任意 CUBE 仅凭数值无法判定输入空间，后端会拒绝已声明的非 sRGB 空间、异常定义域、部分可识别的 Log 曲线及无效数据。

固件同时最多选中 101 款。保留全部 56 款随附胶片时可加 45 款。单项目可保存 101 款自定义胶片，构建时只写入已勾选的胶片。命令行用 `build_firmware.py --project <project.json> --firmware <official.bin> --output <new-dir>` 读取项目内拟合参数。外部准备库的 `--library` 属于 `check_project.py` 校验入口。

个人库导入脚本把完整库保存在项目 JSON 的 `native_library` 字段。该项目的胶片列表、六槽默认和图标从本地库读取。原生 M1、曲线、M2 与 RGBA 以 Base64 存储，固件构建直接写入解码后的原字节。普通项目保存可以编辑选片和资料，替换完整个人库需要重新运行导入脚本并指定 `--overwrite`。
