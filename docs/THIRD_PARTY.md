# 依赖与来源
未复制上游代码。依赖由用户环境安装，本包不含第三方 wheel。
- python-can 4.6.1：BLF/ASC 文件接口，LGPL-3.0，https://github.com/hardbyte/python-can
- cantools 41.0.2：DBC 解析与编解码，MIT，https://github.com/cantools/cantools
- PyYAML 6.0.3：安全加载静态配置，MIT，https://github.com/yaml/pyyaml
- pytest 8.4.2、Ruff 0.14.10：开发依赖。
- requirements.lock 记录本次 Linux 解析版本，未做跨平台哈希锁定；发行前需复核许可和离线安装清单。
- 桌面选装：PySide6 6.10.1（Qt for Python，商业或对应 LGPL/GPL 选项，分发前核查）、pyqtgraph 0.14.0（MIT）。具体传递依赖见 requirements-gui.lock；本源码包不捆绑 wheel。
- 配套本机离线依赖包保留原始 wheel 及其许可证文件，并提供文件 SHA-256 和各 wheel 的许可元数据。企业分发仍需按流程审核。
- v0.3.0 增加 Pydantic 2.12.5 做配置类型校验；jsonschema 4.26.0 和其依赖 referencing 做本地版本化 JSON 交换验证，不从网络获取 Schema。
- 按 v1.2 继续使用 python-can/cantools 的公开接口；SavvyCAN 仅参考工作流及职责划分。未整体 Fork、复制上游代码或随包分发厂商驱动。
- 构建用 PyInstaller 6.17.0；正式分发前审查 bootloader 许可例外、Python、Qt 与传递组件许可。参见 https://pyinstaller.org/en/stable/ 与 https://pyinstaller.org/en/stable/spec-files.html 。
- 界面借鉴 Vector CANoe 的波形、报文及事件追溯工作流；不复制品牌图标、截图、界面资产或代码。
