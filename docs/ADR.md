# 架构决策 | DEVELOPMENT v1.2

- **Windows 先行。** 当前桌面依赖只在可选 GUI；不加入 iOS / Android SDK、FastAPI、中心服务、账号或网络监听。
- **模块边界。** `adapters/file.py` 用 python-can 解析 BLF/ASC，输出不依赖 CAN 库的 `domain.frames.Frame`；`adapters/dbc.py` 用 cantools 按总线和 ID 格式解码。后续厂商驱动接 `FrameSource`，不进入 GUI 和规则层。当前没有实车驱动。
- **规则、存储、界面。** `domain/rules.py` 计算三值逻辑，`replay.py` 组织离线会话；`reporting.py` 渲染，`storage.py` 负责本地文件；`desktop.py` 只负责交互与后台任务调度。SQLite 在需要会话目录/案例持久化时加入，诊断和交换不依赖数据库。
- **离线数据契约 1.x。** `contracts/v1` 提供 session/evidence/finding/report 四份 JSON Schema，可独立消费。报告、会话、结论、证据使用稳定哈希 ID；未关联案例时 `case_id` 为 null。纳秒是十进制字符串，不虚报计时精度。未支持的主版本明确拒绝，兼容小版本新增字段保留。原 0.2 版无 `schema_version` 的报告应使用原日志重新导出，不静默推断版本。
- **发布阶段。** M2 验证 Windows x64 PyInstaller onedir；M6 候选为独立研发/售后 Inno Setup 安装程序。Linux 测试不等于 Windows 启动、签名、安装或卸载测试，未生产 EXE。
