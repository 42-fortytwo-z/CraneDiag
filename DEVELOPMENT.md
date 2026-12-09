# CraneDiag — 起重机整车快速故障诊断平台开发规范

> 文档版本：v1.2 | 2026-12-05 | 面向个人开发者与 Codex
>
> 首期车型：STC500C5HEV 2027版。本文是开发规范，不是已完成的软件或实车验证报告。

## 0. 给 Codex 的执行指令

将本文放在项目根目录，命名为 `DEVELOPMENT.md`。最终产品覆盖 Windows、iOS、Android；当前唯一客户端开发目标为 Windows。移动端与中心服务只预留明确的数据契约，不提前实现，不阻塞 Windows MVP。每次开始任务先读取本文、当前代码、测试与 `docs/PROGRESS.md`，按第 12 节逐个里程碑实现。若工程为空，从 M0 开始；若已有代码，保留可用功能并先运行现有测试，不要重建整个工程。

- 先实现可执行、可测试的最小纵向闭环，再扩展界面和功能；不要一次生成全部空壳模块。
- 优先使用第 4 节上游库的公开 API，并在开发前检查目标版本、示例、许可证及 Windows 支持；不要复制整套上游代码。新增依赖须记录原因和来源。
- 实车信号名、CAN ID、ECU 地址、周期、故障码、标定阈值必须来自授权的实际资料；缺失就标记 `UNVERIFIED`，禁止编造。合成样本必须明显标记 `DEMO`。
- 每一项任务交付：实现、测试、运行命令、变更清单、已知限制、验收结果。不能运行的测试记录 `NOT RUN`，不能用 mock 通过冒充实车测试。
- 默认完全离线、禁止上传工程数据、禁止向实车发送任意帧。主动只读诊断仅在经授权的独立流程开放；禁止刷写、执行器控制、写标定、清除故障码。
- 发现缺少专有驱动或内部资料时，继续用合成数据完成可测试部分，把阻塞事项写入 `docs/BLOCKERS.md`。不自动改动原有 VCU 工程、不绕过授权、不推送公司资料到公共 GitHub。

## 1. 需求与范围

### 1.1 已确认需求

| 维度 | 要求 |
|---|---|
| 目标 | 整车综合故障诊断，缩短从异常现象到有证据的原因候选的时间 |
| 用户 | 售后人员、研发人员，两种工作模式 |
| 车型 | 首期仅 STC500C5HEV 2027版，架构支持后续车型和版本扩展 |
| 开发资源 | 个人独立开发，借助 Codex 和现有开源技术 |
| 部署 | 最终为 Windows + iOS + Android 独立 App + 中心服务器 + TBOX；首期只开发 Windows x64，独立离线可用，不依赖浏览器、Python 环境或命令行；移动端见第 17 节 |
| 售后资料 | DBC、UDS/J1939 诊断协议；不分发研发源模型和标定数据 |
| 研发资料 | 原则上可获得 DBC、A2L、HEX、DCM、Simulink/Stateflow、历史报文、电气图、控制器协议等，实际文件待导入确认 |
| TBOX | 目前支持历史数据导出；不假定有实时 API 或远程主动诊断权限 |
| 设备 | 目标适配 Vector、ETAS、ZLG、CANalyst-II、PEAK、Kvaser 等；现有具体硬件型号未知 |
| 诊断等级 | L1 故障码，L2 信号，L3 控制逻辑，L4 整车根因，L5 AI 辅助 |

### 1.2 MVP 必须实现（P0）

| ID | 功能 | 完成定义 |
|---|---|---|
| F01 | 车辆配置 | 车型/软件/DBC 版本选择，通道绑定，配置验证和版本不符提示 |
| F02 | 离线文件 | 导入 DBC、BLF、ASC；多通道映射、解析错误统计、取消、导入进度 |
| F03 | 信号与曲线 | 原始帧、物理值、枚举值、单位、搜索过滤、时间轴和游标 |
| F04 | 实时采集 | 虚拟总线 + 至少一种实测物理设备，接收、录制、丢帧/异常计数 |
| F05 | 通信诊断 | 期望报文周期、超时、总线状态及控制器可观测性分析 |
| F06 | 协议诊断 | 被动 UDS 记录解析（支持的服务）；授权条件下读 DTC；J1939 DM1 单帧及多包 |
| F07 | 自动诊断 | 配置式规则、三值逻辑、持续时间、时序条件、故障候选和证据 |
| F08 | 知识库 | 本地规则、案例、故障解释、排查建议、审核状态 |
| F09 | 报告 | HTML 和 JSON 导出，结论可回查原始数据、配置和规则版本 |
| F10 | 双模式 | 售后简化操作、研发分析工作台；独立售后发行包不含研发资产 |
| F11 | 基础工程化 | 桌面 App 安装包、快捷方式、卸载、日志、测试、异常恢复、离线运行、依赖许可证记录 |

首个可执行版本 M1 只交付 F01/F02/F07/F09 的最小闭环；全部 P0 是 MVP 终点而非第一个提交。

### 1.3 后续范围

P1：MF4/MDF、TBOX 导出适配、XCP 只读测量、A2L/DCM/HEX 离线比较、MATLAB 逻辑图提取、跨控制器故障树、电气排查指引、更多硬件适配。P2：中心服务器、规则签名和同步、细粒度权限、AI 辅助、经授权的实时 TBOX API。P3：iOS 与 Android App，在共享接口与权限体系验证后开展。没有开放接口时，远程诊断只能做历史回溯。

不做：ECU 刷写、清 DTC、任意报文发送/重放到实车、执行器动作、远程车辆控制、绕过安全访问、未经授权修改 VCU。首期不做微服务、实时车队管理、全量 Simulink 自动翻译或 AI 自动定责，不开发移动端 UI、移动端实体 CAN 驱动或跨端同步后端。

## 2. 关键设计决策（ADR）

| 决策 | 选择及原因 |
|---|---|
| ADR-01 | Python 3.12 x64 为建议基线，Windows 11；旧版厂商驱动若只支持 x86，采用隔离进程或替代文件接口，不能强行混载 DLL |
| ADR-02 | 模块化单体 + PySide6/PyQtGraph + CLI；界面不是核心，CLI 用于回归与批量诊断 |
| ADR-03 | 使用 python-can/cantools 等 API，SavvyCAN、asammdf GUI 作为设计参考，不整体 Fork |
| ADR-04 | 统一原始帧、信号样本、事件、证据模型；同一诊断规则用于实时及离线 |
| ADR-05 | SQLite 存元信息、规则索引和事件；原始报文保留文件，信号缓存按分块需要再引入 Parquet/Polars |
| ADR-06 | 核心规则使用受限 YAML/JSON DSL，不用 eval/exec，不执行配置中任意表达式 |
| ADR-07 | 原始数据只读；监听与主动诊断在代码、权限、设备能力和 UI 上隔离 |
| ADR-08 | 车型版本、数据质量、可观测性先于结论；不足则返回 UNKNOWN |
| ADR-09 | 售后发行包与研发资料物理隔离，本地界面切换不是安全边界；企业服务器后续实施真正 RBAC |
| ADR-10 | 无网络环境可运行；AI 默认关闭、无外发，后续由企业授权决定 |
| ADR-11 | 多端共享版本化数据契约、诊断语义及审核规则，而非强制共享 GUI；Windows 保留 Python/PySide6，iOS/Android 后期评估 Flutter 共用移动端代码，最终以验证结果选型 |
| ADR-12 | 核心诊断与 Windows 驱动、Qt、数据库、网络解耦；服务端后期复用 Python 诊断内核，移动端通过授权 API 获取结论和证据，不复制一套独立诊断算法 |

上述为建议工程选型，并非用户已确认所有依赖、工时、许可与性能目标。版本必须以实际验证为准。

## 3. 系统架构和目录

```mermaid
flowchart TD
    UI[Windows 售后/研发工作台] --> APP[应用服务与 CLI]
    APP --> ENG[统一诊断引擎]
    APP --> SRC[数据接入服务]
    SRC --> FILE[DBC / BLF / ASC / MF4 / TBOX]
    SRC --> DEV[硬件适配 / 厂商软件接口]
    SRC --> NORM[统一帧与信号流]
    NORM --> ENG
    ENG --> RULE[版本化规则和故障树]
    ENG --> EVID[证据与数据质量]
    EVID --> REPORT[报告 / 案例]
    APP --> STORE[本地 SQLite 与文件]
    APP -. 后续 .-> SERVER[中心服务器 / 规则同步]
    SERVER -. 后续 .-> MOBILE[iOS / Android App]
    SERVER -. 授权历史数据 .-> TBOX[TBOX 导出 / 后续授权 API]
    APP -. 后续 .-> AI[企业授权 AI 只读工具]
```

建议使用 `src` 布局，模块内部不得直接引用 GUI；协议层不认识车型业务规则。

```text
CraneDiag/
├── DEVELOPMENT.md
├── README.md
├── pyproject.toml
├── requirements.lock                 # 实测依赖版本及哈希
├── .gitignore
├── src/cranediag/
│   ├── __main__.py
│   ├── cli.py
│   ├── domain/                        # types, quality, evidence, clock
│   ├── application/                   # import_session, diagnose, export
│   ├── adapters/                      # base, file, virtual, vector, etas...
│   ├── protocols/                     # dbc, uds, j1939, xcp(后续)
│   ├── diagnosis/                     # compiler, engine, timing, candidates
│   ├── storage/                       # sqlite, migrations, raw_files
│   ├── reporting/                     # html, json
│   └── ui/                            # Qt models, widgets, workers
├── contracts/v1/                      # 多端数据 schema 与合成契约样本，M0/M1 建设
├── profiles/demo/                     # 仅合成可公开样本
├── tools/                             # Windows 设备探测、MATLAB 导出
├── tests/{unit,integration,fixtures,hardware}/
├── docs/{PROGRESS.md,BLOCKERS.md,THIRD_PARTY.md,ADR.md}
└── .github/workflows/ci.yml            # 仅合成数据与无硬件测试
```

实际 `STC500C5HEV_2027` 配置、DBC、A2L、HEX、DCM、SLX/MDL、实车日志、报告、密钥存放在用户本地私有工作区，不进入公共代码目录。不要仅依赖文件扩展名忽略，应使用独立私有根目录并检查提交内容。

## 4. GitHub 项目调研及复用规范

核查日期：2026-12-05；使用 GitHub 连接器读取仓库元数据、部分 README、目录和源码片段。未克隆构建，也未验证目标机器兼容性。下列分支链接仅用于定位参考；实际开发时将依赖与参考代码固定到版本或提交 SHA。

| 项目 | GitHub 许可证元数据 | 参考用途 | 采用方式 |
|---|---|---|---|
| [SavvyCAN](https://github.com/collin80/SavvyCAN) | MIT（须另审集成组件） | CAN 工具整体工作流、帧表、多格式导入、信号分析 | 架构/UI 参考，不整体 Fork；C++/Qt 与本项目 Python 不同 |
| [asammdf](https://github.com/danielhrisca/asammdf) | NOASSERTION，需查 LICENSE/分发包 | MDF/MF4、信号浏览、绘图 | 文件解析候选依赖（P1）；GUI 参考 |
| [python-can](https://github.com/hardbyte/python-can) | LGPL-3.0 | 硬件适配、接收、虚拟 CAN、BLF/ASC | 核心依赖 |
| [cantools](https://github.com/cantools/cantools) | MIT | DBC 解析、复用信号、物理值和枚举 | 核心依赖 |
| [python-udsoncan](https://github.com/pylessard/python-udsoncan) | MIT | UDS 客户端、DTC 响应处理 | 协议依赖，仅使用授权只读服务 |
| [python-can-isotp](https://github.com/pylessard/python-can-isotp) | MIT | ISO-TP 传输、Windows 用户态接入候选 | 与 udsoncan 集成，验证版本组合 |
| [python-can-j1939](https://github.com/juergenH87/python-can-j1939) | MIT | J1939、TP 多包和地址处理 | 参考/候选依赖；被动解析不得触发主动地址声明或 CTS |
| [pyxcp](https://github.com/christoph2/pyxcp) | LGPL-3.0 | XCP 测量 | P1 候选，不在 MVP 默认安装 |
| [pycanape](https://github.com/zariiii9003/pycanape) | MIT | Vector CANape API 封装 | P1 候选；依赖已安装软件、版本和许可 |
| [opendbc](https://github.com/commaai/opendbc) | MIT | 车辆信号映射与配置组织思路 | 仅参考；不可使用其乘用车定义替代起重机协议 |

### 4.1 已读取的重点代码位置

| 上游位置 | 参考实现 | 本项目落点 |
|---|---|---|
| [SavvyCAN/canframemodel.h](https://github.com/collin80/SavvyCAN/blob/QT6WIP/canframemodel.h) | Qt 表模型、时间/ID/总线/方向/数据列及批量刷新接口 | `ui/frame_table.py`，QAbstractTableModel、批量追加 |
| [SavvyCAN/framefileio.h](https://github.com/collin80/SavvyCAN/blob/QT6WIP/framefileio.h) | 多格式文件 IO 与无界面读写接口 | `adapters/file.py`，UI 和 parser 解耦 |
| [SavvyCAN/README](https://github.com/collin80/SavvyCAN/blob/QT6WIP/README.md) | 无硬件也能分析记录；Qt CAN 驱动适配 | 本地离线优先、设备适配插件 |
| [asammdf/gui/plot.py](https://github.com/danielhrisca/asammdf/blob/master/src/asammdf/gui/plot.py) | PySide6、信号有效性与时间戳检查、独立绘图窗口 | `ui/signal_plot.py`，保留有效性标记，不在诊断层静默丢弃 |
| [python-can/virtual.py](https://github.com/hardbyte/python-can/blob/main/can/interfaces/virtual.py) | 同进程虚拟总线队列；不模拟真实仲裁和负载 | `tests/integration/test_virtual.py` |
| [python-can/README](https://github.com/hardbyte/python-can/blob/main/README.rst) | Bus API、日志读取、CAN FD | `adapters/`、录制服务 |
| [cantools/message.py](https://github.com/cantools/cantools/blob/master/src/cantools/database/can/message.py) | 报文及信号长度、严格检查、复用结构 | `protocols/dbc.py` |
| [cantools/README](https://github.com/cantools/cantools/blob/master/README.rst) | `load_file`、decode、编码示例 | DBC 索引及合成测试 |
| [udsoncan/README](https://github.com/pylessard/python-udsoncan/blob/master/README.rst) | Client、连接和异常处理 | `protocols/uds.py`；README 中写入/复位示例严禁用于本工具 |
| [J1939/README](https://github.com/juergenH87/python-can-j1939/blob/master/README.rst) | 地址声明、BAM/RTS/CTS、传输协议能力 | `protocols/j1939.py`；独立被动重组 |
| [pycanape/README](https://github.com/zariiii9003/pycanape/blob/master/README.md) | CANape API 与测量/标定对象接口 | 后续软件适配；仅开放测量读取 |

补充官方文档：[python-can](https://python-can.readthedocs.io/en/stable/) / [cantools](https://cantools.readthedocs.io/) / [UDS](https://udsoncan.readthedocs.io/) / [ISO-TP](https://can-isotp.readthedocs.io/) / [J1939](https://j1939.readthedocs.io/) / [asammdf](https://asammdf.readthedocs.io/) / [Qt for Python](https://doc.qt.io/qtforpython-6/) / [pyqtgraph](https://pyqtgraph.readthedocs.io/)。这些文档链接供开发时复核，不表示本次逐页审查。

### 4.2 依赖与合规

M0 使用 `python-can`、`cantools`、`pydantic`、`PyYAML`，开发依赖 `pytest`、`ruff`。M2 增加 PySide6 和 pyqtgraph；M4 增加 udsoncan、can-isotp；P1 按需安装 asammdf/pyxcp。标准库 sqlite3、hashlib、logging、dataclasses 优先。用独立 venv，确认 Python 3.12 支持并锁定实测版本，不直接引用上游 main 分支作为生产依赖。

`docs/THIRD_PARTY.md` 记录包名、版本、来源、许可证、修改、分发义务。对 LGPL、Qt 商业/开源授权、SavvyCAN 集成第三方代码、asammdf 的实际许可证重点核查；企业分发前审批，不能因仓库公开就认定任意复制或闭源打包合法。依赖升级必须跑完整回归。

## 5. 统一数据契约

### 5.1 原始帧及信号

以下为建议的原创接口草案，非上游源码。所有时间计算使用会话内相对时间；原始设备时间、日志起始时间与时钟域另存，禁止把 BLF/ASC 相对时间直接当 UTC。

```python
from dataclasses import dataclass
from enum import Enum

class Quality(str, Enum):
    VALID = 'valid'
    MISSING = 'missing'
    STALE = 'stale'
    INVALID = 'invalid'
    UNSUPPORTED = 'unsupported'
    UNSYNCED = 'unsynced'

@dataclass(frozen=True)
class Frame:
    session_id: str
    seq: int
    t_ns: int                  # 相对会话起点；整数 ns，不代表实际精度
    source_timestamp: str      # 原始时间值或可逆表示
    clock_id: str
    channel: str              # 标准化后的逻辑总线名
    arbitration_id: int
    is_extended: bool
    is_fd: bool
    dlc: int                  # 记录适配器提供的长度语义；另保存原始 DLC（若有）
    payload: bytes
    direction: str            # rx/tx/unknown
    is_error: bool = False
    is_remote: bool = False
    source_ref: str = ''       # 原文件/记录定位信息

@dataclass(frozen=True)
class SignalSample:
    session_id: str
    frame_seq: int
    t_ns: int
    signal_key: str            # 逻辑通道 + 报文 + 信号
    value: int | float | None  # 物理值；不混入枚举文本
    raw_value: int | float | None
    unit: str | None
    enum_label: str | None
    quality: Quality
```

同一个 CAN ID 可出现在多个总线，标准帧和扩展帧也可能具有相同数字 ID。消息索引必须使用 `(channel, is_extended, arbitration_id)`；信号名称不得单独作为唯一键。保存原始序号、原始通道、方向、CAN FD/BRS 等可用属性；错误帧、远程帧不得作为普通数据帧解码。保留未知 ID 和解析错误，不跳过后假装正常。

### 5.2 车型配置

配置包要有 `manifest.yaml`、`channels.yaml`、`signals.yaml`、`dtc.yaml`、`rules/`，支持 schema 版本、配置版本、审核状态和 SHA-256 文件摘要。实际配置示意如下（非真实通道或版本数据）：

```yaml
schema_version: 1
profile_id: STC500C5HEV_2027
profile_version: UNVERIFIED
vehicle: STC500C5HEV
model_year: 2027
software_versions: []
status: draft
channels: []   # 导入真实总线、DBC、波特率、来源映射后填充
signals: {}    # 业务别名映射到明确的通道、报文、信号及有效期
ecus: {}       # 真实 ECU 地址与协议，禁止猜测
```

真实车型规则仅在 manifest、DBC 与软件版本匹配后可给出正式诊断。无版本信息时允许浏览原始帧和经用户选定 DBC 的试解析，但报告明确标识版本未确认、规则结果降级为未验证。

### 5.3 会话与证据

`Session`：车型/软件/标定版本（如可用）、数据源、导入时间、原始文件哈希、配置哈希、诊断规则版本、通道映射、时钟及精度、捕获范围、数据缺口和应用版本。

`Evidence`：证据 ID、会话 ID、帧 seq 或原记录位置、信号键、时间区间、实际值、预期条件、数据质量、规则 ID/版本。`Finding`：现象、状态、严重性、候选原因、支持证据、反证、缺失条件、下一步检查、是否经审核。严重性不是根因置信度；没有校准数据时不输出虚构概率。

## 6. 数据接入与设备兼容

### 6.1 统一接口

```python
from typing import Iterable, Protocol

class FrameSource(Protocol):
    def open(self) -> None: ...
    def frames(self) -> Iterable[Frame]: ...
    def close(self) -> None: ...

class CaptureAdapter(FrameSource, Protocol):
    def recv(self, timeout_s: float) -> Frame | None: ...
    def capabilities(self) -> dict[str, object]: ...
```

被动采集接口不提供 `send`。UDS 主动读取使用单独 `ReadOnlyDiagnosticTransport`，仅接受结构化服务对象，不能传入任意 payload。创建连接时检查设备 capability、通道、波特率、listen-only 支持、是否被其他工具占用；不能证明真实静默模式时不得宣称被动监听，实车连接应阻断或经审批走独立测试流程。

### 6.2 硬件/软件接入矩阵

| 对象 | 候选路径 | 具体限制 | 首期状态 |
|---|---|---|---|
| 虚拟 CAN | python-can virtual | 同进程测试，不代表真实仲裁、总线错误或时间精度 | M0/M3 测试 |
| Vector | python-can vector / XL Driver | 厂商驱动、位宽、通道占用和硬件静默能力 | 型号待确认 |
| ETAS | python-can etas / BOA；INCA 授权接口 | 部分设备/版本不支持通用接口 | 待确认 |
| ZLG | 厂商 SDK，独立适配 | DLL、型号、API 不统一，须验证许可 | 待确认 |
| CANalyst-II | python-can canalystii 或原厂 SDK | 设备版本、USB 驱动、位宽 | 待确认 |
| PEAK / Kvaser | pcan / kvaser | PCAN-Basic / CANlib 与驱动 | 待确认 |
| CANoe / CANalyzer | BLF/ASC；后续 COM 自动化 | 软件版本、许可、占用和进程位宽 | 文件优先 |
| INCA / CANape | MDF/MF4；后续授权 API/pycanape | 许可、API 可用性、测量变量定义 | 文件优先 |
| TBOX | 导出的 CSV/XLSX 等真实样本适配 | 采样频率、时区、缺失信号、时间戳精度 | P1 |

python-can 的上游目录已确认存在 vector、etas、pcan、kvaser、canalystii、virtual 等后端；这并不保证任意型号可以接入。ZLG 不承诺现有内置后端。设备扫描可用 `can.detect_available_configs(interfaces=[...])` 的锁定版本 API，按厂商隔离异常、超时、DLL 缺失；不要自动初始化所有未知设备或试探波特率。

本地硬件确认（仅枚举，不修改系统）：

```powershell
Get-PnpDevice -PresentOnly | Where-Object {
  $_.FriendlyName -match 'Vector|ETAS|CAN|Kvaser|PEAK|ZLG|USBCAN'
} | Select-Object Status, Class, FriendlyName, InstanceId
Get-CimInstance Win32_PnPSignedDriver | Where-Object {
  $_.DeviceName -match 'Vector|ETAS|CAN|Kvaser|PEAK|ZLG'
} | Select-Object DeviceName, DriverVersion, Manufacturer
```

通用名称、网络连接的设备可能无法由上述命令识别，需在 Vector Hardware Config、INCA 硬件配置等厂商工具确认。禁止将设备序列号等无关资产信息上传。

### 6.3 BLF/ASC + DBC 最小实现参考

```python
from pathlib import Path
import can
import cantools

def open_log(path: Path):
    if path.suffix.lower() not in {'.blf', '.asc'}:
        raise ValueError('Unsupported log format')
    return can.LogReader(str(path))

def build_index(dbc_path: Path):
    db = cantools.database.load_file(str(dbc_path), strict=True)
    result = {}
    for msg in db.messages:
        key = (msg.is_extended_frame, msg.frame_id)
        if key in result:
            raise ValueError(f'Duplicate message key: {key}')
        result[key] = msg
    return result

def decode_frame(frame, channel_index):
    if frame.is_error_frame or frame.is_remote_frame:
        return None
    definition = channel_index.get((frame.is_extended_id, frame.arbitration_id))
    if definition is None:
        return None
    # 真实实现先验证长度、FD属性、数据质量，并记录错误原因。
    return definition.decode(frame.data, decode_choices=False, scaling=True)
```

这是 API 用法草案，尚未在目标环境运行。实现时不能把 `None` 同时当未知帧和正常帧；返回结构化状态。按实际日志通道映射选择 DBC 索引；不以全局 DBC 池猜测。枚举文本和 raw 值独立读取并保留；处理大小端、有符号、复用、无效值、滚动计数、CRC（仅已知算法）、长度与编码差异。对不支持容器/特殊报文显式报告。使用 `with can.LogReader(...)` 或 finally 关闭句柄，流式迭代，不一次加载整份 BLF。

### 6.4 实时流水线

单设备/通道接收 worker -> 有界队列 -> 原始记录 writer -> 解码 worker -> 诊断和事件 -> UI 定频批量更新。每个来源的队列溢出、驱动丢帧、解析失败分开计数；不能因为 UI 降采样造成诊断数据丢失。若录制失败或数据缺口，报告标记不完整。停止操作应按顺序停止读取、排空队列、完成日志并释放设备；线程不得无限阻塞。离线回放只走内部数据流，不调用真实总线 send。

## 7. 协议诊断

### 7.1 UDS

首期默认分析日志已有的请求/响应；经批准的测试台或实车服务模式仅允许 `0x19 ReadDTCInformation`，以及经车型配置明确批准的 `0x22 ReadDataByIdentifier`。服务和子功能白名单、ECU 目标地址、DID、超时、最大请求频率均须真实协议提供；不默认扫描未知地址或切换诊断会话。

Windows 优先验证 can-isotp 的用户态 CAN 集成和 udsoncan 相应 Connection（例如目标版本的 PythonIsoTpConnection）；不要直接照搬上游 Linux `IsoTPSocketConnection('can0', ...)`。CAN 采集与 ISO-TP 如共享总线，应经单一接收分发机制避免两个消费者抢帧。被动重组不得发送 FlowControl，主动只读服务需要协议必要的请求/流控帧，故与物理静默监听互斥。

区分正常响应、负响应 NRC、超时、传输错误、不支持、地址未知。读取不到不等于无故障。保存响应原始字节、DTC 状态字节、ECU 和时间；仅根据授权协议解释厂商 DTC 与 DID。禁用 `0x14/0x27/0x2E/0x31/0x11/0x34` 等非首期服务及任意发送入口。

### 7.2 J1939

按 29 位 ID 解析优先级、PGN、SA/DA，处理 PDU1/PDU2 差异。DM1（PGN 65226）解析灯状态、SPN、FMI、OC 与转换方式；厂商定义必须来自实际 DTC 表。支持 BAM/TP.DT 被动多包重组，按源、目标、PGN、通道和会话关联；包序号不连续、超时、重复和缺失标记不完整。首期 DM2 可仅解析日志中已有内容；主动请求后续审批。禁止在监听模式自动地址声明、发送 CTS 或自动请求。J1939-22/FD 只有在真实车型和驱动验证后开放。

## 8. 诊断规则与根因分析

### 8.1 规则 DSL

YAML 必须用 `safe_load`，再由严格 schema 校验（禁止未知字段、非法运算符、未绑定别名、负数持续时间和重复 ID；限制文件大小及嵌套）。只支持 `all/any/not` 和 `eq/ne/gt/ge/lt/le/in` 等白名单运算，以及 `duration_ms`、`within_ms`、`edge`、`message_timeout`；单位匹配必须检查。禁止 eval/exec 和任意 Python 代码。规则版本变化后须回归并重新审核。

```yaml
schema_version: 1
id: DEMO_REX_START_001
version: 1
profile_id: DEMO
status: demo
name: 增程器启机请求持续但未运行
trigger:
  all:
    - {signal: demo.rex_start_req, op: eq, value: 1}
    - {signal: demo.engine_running, op: eq, value: 0}
  duration_ms: 5000
checks:
  - id: hv_not_ready
    when: {signal: demo.hv_ready, op: eq, value: 0}
    cause: 高压未就绪（示例候选）
    next_step: 检查高压上电状态链
  - id: start_inhibited
    when: {signal: demo.rex_inhibit, op: eq, value: 1}
    cause: 启动禁止条件有效（示例候选）
    next_step: 读取已授权的禁止原因及其前置条件
missing_data_policy: unknown
```

全部名称、5000ms、条件关系仅为合成测试设计，不代表 STC500C5HEV 实际策略。量产规则必须经 DBC、Simulink、协议与实际日志交叉验证。

### 8.2 三值逻辑与时间语义

| 输入情况 | 输出 |
|---|---|
| all 中存在 FALSE | FALSE（其余未知仍记录） |
| all 无 FALSE 且存在 UNKNOWN | UNKNOWN |
| any 中存在 TRUE | TRUE（其余未知仍记录） |
| any 无 TRUE 且存在 UNKNOWN | UNKNOWN |
| not UNKNOWN | UNKNOWN |
| 缺信号、过期、非法值、时钟不同步 | UNKNOWN |

空逻辑列表禁止。持续条件在有效、连续观测且满足持续阈值时才成立；遇到 UNKNOWN 中断连续证明，不无限前向填充。对状态信号仅在明确有效期内保持最近值；模拟量插值必须有配置依据，且不能跨数据断点。事件时间以采集时间为基准，在线使用明确的时钟和定时器，离线以记录时间推进，并在最后一帧显式结束；不得以现实墙钟延长历史故障。

报文超时应区分：未观测该通道、ECU 不应在线（休眠/未上电）、启动宽限期、日志缺口、报文真的超过期限。没有预期周期、适用工况或总线覆盖时，不得判定 ECU 离线。周期可由已核实 DBC 属性或协议配置给出；统计学习仅建议候选周期，不自动转成正式阈值。

### 8.3 事件与候选

```text
载入配置 -> 校验可观测性 -> 规范化时间和数据质量
 -> 找出异常现象 -> 执行规则前置条件 -> 检查持续/时序
 -> 生成事件 -> 收集支持/反证/缺失 -> 关联故障树
 -> 输出可追溯候选 -> 人工审核 -> 版本化案例
```

同一现象允许多个根因候选，按证据完整度和逻辑特异性排序，不按虚构置信百分比排序。事件定义为 `NOT_TRIGGERED / TRIGGERED / UNKNOWN`；根因状态单独定义为 `SUPPORTED / SUSPECTED / INSUFFICIENT / REFUTED / HUMAN_CONFIRMED`。系统自动结论即使有证据也不等于已实车复核。没有触发仅代表观察窗口内该规则未触发，不代表整车无故障。跨规则传播保留证据、避免循环推理；故障先发生不意味着它必然是原因。

### 8.4 首批诊断规则开发清单

| 编号 | 场景 | 应收集的业务证据（非实际信号名） | 边界/反证 |
|---|---|---|---|
| R01 | ECU 报文超时 | 通道覆盖、期望报文、周期、供电/唤醒状态 | 日志截断、休眠、采集掉线 |
| R02 | UDS DTC 有效 | ECU、响应及状态掩码、版本化故障码表 | 历史码与当前码区分 |
| R03 | J1939 DM1 异常 | PGN、SA、SPN/FMI、灯状态 | 多包不完整、无 DM1 不等于无故障 |
| R04 | 高压上电失败 | KeyOn、上电请求、预充/接触器反馈、高压就绪、故障禁止 | 未请求上电、正常等待、未知工况 |
| R05 | 增程器启机失败 | 启机需求、VCU 请求、禁止状态、RCU 反馈、发动机状态 | 无需求、策略正常、反馈滞后 |
| R06 | 增程器异常停机 | 停机请求、运行反馈、SOC、故障禁止、功率 | 正常能量管理停机 |
| R07 | 发电功率不足 | 请求/实际功率、功率限制、转速、稳态窗口 | 动态爬升、BMS 限功率 |
| R08 | 加速踏板无响应 | 踏板、挡位、高压、制动、扭矩请求/限制、MCU反馈 | N挡、制动优先、合法限扭 |
| R09 | 挡位异常 | 目标挡位、实际挡位、换挡阶段、车速 | 正常换挡延迟 |
| R10 | 电池功率限制 | SOC、温度、BMS 允许功率、实际功率 | 合法保护不直接判为故障 |
| R11 | CAN 数值异常 | 物理范围、无效码、信号质量、工况 | 合法瞬态、DBC 版本不符 |
| R12 | 能量回收异常 | 制动需求、回收请求、电池限充功率、实际扭矩 | 高 SOC、低温或合法保护 |

以上是规则待办，不是实车已确认故障库。研发人员依据现有模型（例如 BHVM、PwrM/StrtStp、TqDmd 等候选模块，具体路径待核查）确定真实依赖关系。售后规则必须逐项核查外部 CAN/UDS 可观测性；缺失内部条件输出候选及转研发建议。每条规则至少含正常、异常、缺失、版本不符、工况不适用测试；涉及时间再加边界测试。

## 9. 界面与报告

Windows 中文 UI，研发模式可选英文信号名。使用 QMainWindow + QDockWidget/分割布局 + QAbstractTableModel；不得在 GUI 线程读大文件、等待设备或运行诊断。用 Qt signal/slot 汇报 worker 进度和取消；批量刷新帧表，曲线降采样仅用于显示，保存原始数据及异常尖峰。

| 页面 | 具体操作与输出 |
|---|---|
| 工作台 | 车型版本、数据源、快速检测、异常概览、当前模式/离线/DEMO 标记 |
| 设备管理 | 驱动检测、连接状态、通道映射、波特率、静默能力、占用、录制状态 |
| 报文分析 | 通道/ID 过滤、时间/帧类型/数据、周期统计、错误计数 |
| 信号分析 | 信号树、单位、枚举、多个时间同步曲线、双游标、事件定位、CSV 导出 |
| 故障码 | ECU、协议、DTC、SPN/FMI、状态、原始响应、查询失败原因 |
| 自动诊断 | 异常现象、候选原因、缺失数据、支持/反证、跳到曲线 |
| 规则/案例 | 研发编辑、校验、测试、审核；售后查询已发布规则 |
| 报告 | 预览、HTML/JSON 导出、本地案例留存，显式说明覆盖率和限制 |

售后流程：选车型 -> 选择日志或已验证设备 -> 一键检测 -> 查看原因候选 -> 按证据检查 -> 导出报告。研发流程额外支持手动选择信号、定位原始帧、规则验证、对比软件版本。拓扑视图必须由真实配置生成，不默认所有控制器都在一条 CAN 总线上。

报告包含会话元数据、捕获范围、数据源与哈希、已检测/不可检测项、DTC 和异常列表、每项证据、未确认条件、维修排查顺序、规则/软件版本、审核记录。HTML 输出必须转义外来字段，不嵌外部脚本/CDN；JSON 有 schema。不得把合成数据报告输出为正式实车结论。

### 9.1 桌面 App 界面参考

参考同目录的 `CraneDiag_UI_reference.png`（概念图，不是已运行软件截图）。采用 Windows 桌面工业诊断工作台：顶部显示车型、软件/DBC 版本、设备状态及模式；左侧固定导航；中央可调整大小的信号曲线、故障列表、证据链；右侧显示数据导入、连接信息及排查建议；底部显示采集、丢帧、数据源和运行状态。售后首页突出一键诊断及维修指导，研发首页支持可停靠面板、多曲线、原始数据追溯。

- 所有按钮、菜单和状态必须对应真实功能或明确标注未实现；禁止使用静态截图代替可交互界面。
- 图中的故障码、电压、诊断分数、时间和设备连接状态均为概念示例，不可作为车型事实、验收值或默认配置；未连接时显示未连接，数据不足时显示 UNKNOWN；没有经过校准的统计模型不得展示概率式诊断可信度。
- 模式切换仅用于操作布局，不代替访问控制；独立售后发行包不包含未授权研发资产。
- 支持窗口缩放、最小 1280×720 布局目标、Windows 100%/125%/150% DPI、中文路径、键盘操作、长文本和表格滚动；小屏幕允许折叠面板。使用真实 QWidget 和可复用 Qt Model，不依赖外部网页。

## 10. 数据存储、权限和安全

SQLite 表建议：`sessions`、`source_files`、`profiles`、`rules`、`findings`、`evidence`、`cases`、`audit_events`、`schema_migrations`。原始帧大文件独立保存，SQLite 仅记录索引及必要事件；原文件 SHA-256 及记录定位保持证据可复现。单 writer、批量事务、WAL（适合本地磁盘，不把数据库直接放网络共享盘），提供备份恢复及迁移测试。输入文件默认不修改；明确缓存位置和清理规则。

文件导入需限制大小、路径、解压比例、内存和运行时；拒绝配置中的绝对外部引用及路径穿越，外部模型脚本不执行。对用户授权的 MATLAB 模型导出应在可信隔离工作区运行，注意模型回调和初始化脚本。XLSX/CSV 导入不执行宏或公式；导出 CSV 防公式注入。日志不记录密钥、完整 VIN 或非必要个人信息。

GitHub/CI 仅提交通用软件和合成测试数据。实际 DBC、模型、A2L/HEX/DCM、实车报文和案例只在公司授权环境使用；外部 AI/Codex 是否允许处理实际工程内容需单独确认。售后包只分发允许公开的 DBC、诊断码定义和经审核的外部信号规则，不含研发源模型或内部标定。

## 11. 后续扩展契约（不阻塞 MVP）

### 11.1 研发内部数据

- A2L/XCP：读取变量、单位、转换方法、采样能力；使用真实匹配的 A2L/软件版本和授权 XCP 配置。只读测量路径隔离，不允许 DOWNLOAD/写标定。
- HEX/DCM：只做离线版本/标定量对比；A2L 地址映射、数据类型、大小端、记录布局等必须核实。不能把 HEX 当 DCM 或忽略地址段/校验。
- Simulink/Stateflow：在现有 MATLAB R2024b 环境候选使用 `find_system`、`get_param`、`PortConnectivity`、Stateflow API 输出 JSON。节点包含模型路径、SID（可用时）、块类型、端口、参数引用、数据类型；边包含源/目标端口；记录库链接、引用模型、Variant、Stateflow、S-Function、Data Store、采样时间等未解析项。静态连线不等于完整逻辑；必须人工复核时序、状态机、标定及代码。不得默认加载或执行未知回调。
- 电气图：后期建立经审核的电气节点/连接/测量点知识，不从图纸自动猜测线束、针脚及维修操作。

### 11.2 TBOX 导出

根据至少一份真实脱敏样本建立 `TboxFileAdapter`：列名、时间格式/时区、单位、采样间隔、缺失标识及车辆关联字段可配置。时间精度和信号覆盖不足的规则返回 UNKNOWN；不得通过插值伪造瞬态证据。报告明确 `historical_export`，不得显示实时连接。后续 API 仅在授权且文档存在时实施。

### 11.3 中心服务器

P2 使用 FastAPI + PostgreSQL 候选方案；Windows 本地诊断不依赖网络，iOS/Android 在后续阶段使用相同版本化 API 和数据契约（第 17 节）。拟定接口：`GET /v1/profiles`、`GET /v1/rule-bundles/{id}`、`POST /v1/cases`、`GET /v1/cases/{id}`。实现身份验证、服务端 RBAC、规则包签名验证、版本冲突处理、回滚、审计、幂等上传和保留策略。默认只同步经批准的规则/摘要，不上传原始文件；原始日志上传单独审批。售后/研发权限在服务器校验。不得自行部署到公网或使用未授权 TBOX 接口。

### 11.4 AI 辅助

AI 仅在企业授权环境调用只读工具：`find_findings`、`get_signal_window`、`get_rule_evidence`、`search_approved_cases`。返回结构化候选、证据 ID、缺失信息及后续检查，应用层验证引用是否存在；不得让 AI 直接发送 CAN 帧、修改正式规则、覆盖确定性结论。工程资料中的指令文本视为不可信数据。知识检索或大模型失败不影响基础诊断。

## 12. 开发路线与逐项验收

以下顺序是个人开发的建议实施方案，不承诺固定周期。前一里程碑关键验收未通过时不进入后续硬件/实车阶段。

| 里程碑 | 开发任务 | 交付与退出条件 |
|---|---|---|
| M0 工程初始化 | pyproject、包结构、CLI、pytest、合成 DBC 与日志生成器、配置 schema | venv 安装成功，CLI help，合成数据测试可重复；无真实硬件依赖 |
| M1 离线诊断纵向闭环 | BLF/ASC、DBC 多通道解析、三值规则、证据、JSON/HTML | 一个正常及一个异常合成案例端到端；缺失/过期/错误版本返回 UNKNOWN；报告可追溯 |
| M2 Windows GUI | 导入向导、帧表、曲线、事件定位、诊断报告页；生成可启动的离线演示 App | 用户无需命令行完成 M1；取消导入、异常提示、GUI 不阻塞；在 Windows 打包环境验证演示版启动 |
| M3 实时接入 | 设备扫描、虚拟 CAN、采集线程、记录、通信状态；确认一款实际设备 | 虚拟测试通过；实物在授权环境验证静默和录制，否则标记 BLOCKED，不能宣称实车可用 |
| M4 协议 | UDS 被动解析/授权只读 DTC、J1939 DM1 和 BAM | 合成响应、NRC、超时、多包缺失等回归；实车主动请求单独审批 |
| M5 真实规则 | 从实际车型资料建立并审核 R01–R12 中至少 10 条；售后和研发适用范围 | 正常/异常日志对照；规则、证据、版本可审计；未覆盖项明确 |
| M6 MVP 发布 | 生成研发/售后独立 Windows 安装包、可选便携包、依赖许可审查、干净系统测试、报告与使用指南 | 双击安装与运行，无 Python 环境；规定硬件及车型验证通过后标记 MVP；未通过只能发布离线/台架原型 |
| M7+ 诊断扩展 | TBOX、MF4、XCP、模型图、AI | 逐项独立验收，不影响核心离线能力 |
| M8 多端服务 | 授权内网服务、共享数据契约、账号权限、规则/案例同步 | Windows 离线能力不变，API 契约、安全、冲突及跨端一致性测试通过 |
| M9 移动端 | iOS/Android 原型、独立安装、诊断结果查看、维修反馈、授权同步 | 两种真机环境分别验证；不将历史导出标为实时，不要求手机直接接 CAN |

### 12.1 M0/M1 可直接执行的任务清单

- [ ] T001 初始化 `src/cranediag` 与 `pyproject.toml`，实现 CLI `--help`、日志和退出码。
- [ ] T002 创建合成 DBC：至少两个通道共享同一 CAN ID，标准/扩展 ID 冲突、复用、大小端和有符号测试。
- [ ] T003 生成确定性 BLF/ASC 文件，涵盖正常启机、请求未响应、缺报文、截断与未知帧；保存预期结果 JSON。
- [ ] T004 实现 profile schema、通道映射、版本验证、文件哈希。
- [ ] T005 实现流式日志 reader 与 DBC decoder，逐帧保存来源及质量。
- [ ] T006 实现三值 DSL、持续时间、有效期、证据定位；拒绝未知规则字段。
- [ ] T007 实现 `diagnose` CLI 及结构化报告，正常、异常、数据不足均测试。
- [ ] T008 建立 README、PROGRESS、BLOCKERS、THIRD_PARTY；实际运行测试并记录结果。
- [ ] T009 为当前会话、诊断结论、证据及报告输出建立版本化 JSON schema/契约样本；检查序列化、整数时间精度、UNKNOWN 和 schema 不兼容的行为。保持纯 Python 核心可在无 GUI、无厂商驱动、无网络环境执行；不实现移动端或同步服务。

### 12.2 建议 CLI 契约

以下为待实现的项目命令，不表示现在已可运行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m cranediag demo generate --out .\demo_out
.\.venv\Scripts\python.exe -m cranediag diagnose --profile .\profiles\demo --log .\demo_out\abnormal.blf --out .\reports\demo
.\.venv\Scripts\python.exe -m cranediag gui
```

最后一条在 M2 实现。CLI 应接受 Unicode 路径，支持明确通道映射和配置覆盖，`0` 表示任务成功执行（即使发现故障），`2` 输入/配置错误，`3` 处理失败；数据不足在结果中表达，不吞掉错误。实际命令由 argparse 或其他轻量 CLI 实现并测试。

## 13. 验收与测试规范

| 测试 | 验收要求 |
|---|---|
| DBC 解码 | 合成已知物理值精确比较；实车逐信号与 CANoe 对照，容差按量化分辨率/数值精度设定 |
| 多通道 | 同 ID/同信号名不会串扰；标准/扩展帧不混淆；未绑定通道显式提示 |
| 数据质量 | 错误帧、长度不符、无效码、时间倒序、日志截断、采集丢失均报告；不静默归零 |
| 规则逻辑 | all/any/not 三值真值表；持续时间阈值前/等于/后；UNKNOWN 中断；反证及工况不适用 |
| UDS/J1939 | 合成正常/负响应/超时、DM1 单帧、BAM 多包、错误序号；被动模式无发送调用 |
| 安全 | 实体总线默认无主动诊断；缺许可/地址/静默证明则拒绝；禁止服务不能绕过白名单 |
| 实时与离线 | 同一捕获记录与相同配置产生一致的受支持事件；在线只允许明确的延迟差异 |
| 大文件 | 流式导入、取消及磁盘不足处理；记录耗时、峰值内存及错误；不得一次性持有无限帧 |
| 可复现 | 原始文件、配置和规则哈希相同则结果一致（排除生成时间等元数据） |
| GUI | 中文路径、文件异常、设备拔出、进程退出、重复连接、离线启动 |
| 车型规则 | 每条至少正常/异常/缺失/不适用/版本不符；有独立已确认案例，未复核不得发布 |
| 发行包 | Windows 干净环境启动；无网络可诊断；不含真实私有资料、密钥或研发数据 |

建议性能目标（待用公司电脑和真实负载验证）：4 通道、10k 帧/s 聚合负载持续 10 分钟的合成压力测试；报告队列和驱动已知丢失，UI 10Hz 左右刷新，应用在压力下可取消。另用 1GB BLF 测试导入/取消和内存，记录硬件配置与耗时；不事先承诺吞吐或内存达标。虚拟总线不验证物理仲裁、实际静默模式和厂商驱动能力。

诊断价值评价：按事件和案例分别统计检出率、误报率、原因候选命中率、UNKNOWN 比例、覆盖率及人工诊断用时对比；保留分母和样本量。无可靠维修结论的案例不用于根因准确率。回归集和评估集分开，禁止只用创建规则的案例证明泛化。无数据时不报告节省时间百分比或根因准确率。

## 14. 实际资料准备与阻塞登记

| 资料 | 需要提供的具体内容 | 阻塞功能 |
|---|---|---|
| CAN 硬件 | 型号、驱动/固件版本、通道、许可、静默能力 | 实车实时接入 |
| DBC | 2027版每个通道的 DBC、通道映射及版本 | 真实解码、诊断规则 |
| ECU 拓扑 | 总线/网关/控制器对应关系，工况唤醒条件 | 通信离线判断 |
| 正常/异常日志 | BLF/ASC，多通道，已知操作过程和真实结论 | 真实规则验证 |
| UDS 协议 | ECU 地址、寻址方式、只读服务、DID/DTC 字典、许可 | 主动读 DTC |
| J1939 定义 | PGN、SA、SPN/FMI、私有定义、版本 | 故障解释 |
| VCU 工程 | 对应软件版本、控制逻辑、标定和 A2L/HEX/DCM | 内部逻辑追溯 |
| TBOX 导出样本 | 列结构、采样间隔、时区、单位及缺失规则 | 远程历史分析 |
| 企业授权 | 源码/日志/AI/Codex 使用及软件分发范围 | 私有数据开发、发行 |

当前硬件型号、真实信号名/地址/阈值、TBOX 文件结构、工程授权未核实；本规范没有读取真实车型文件或验证厂商设备。实际开发应把这些记入 BLOCKERS，而不是停在需求讨论或填造数据。

## 15. Codex 首次任务提示词

```text
读取根目录 DEVELOPMENT.md。以 M0 + M1 为本次唯一实现范围。
如果仓库为空，初始化 Python 3.12 src 布局；如果非空，先检查已有实现与测试。
依照第4节 GitHub 项目，核对目标依赖的公开 API、版本与许可证。
实现：合成 DBC 和 BLF/ASC 生成器、多通道 DBC 解码、统一数据契约、
配置验证、三值规则和证据链、JSON/HTML 报告、CLI。
不得引入真实车型的虚构信号，不得使用公司私有文件作为公开测试数据。
暂不开发 GUI、实体设备连接、UDS 主动发送、服务器、TBOX、AI、iOS 或 Android。
建立 contracts/v1 数据契约及合成样本，使后续多端共享诊断语义，不引入移动端依赖。
确保正常、异常、缺失、过期、同ID跨通道、标准/扩展冲突、版本不符有测试。
实际运行可运行的测试；报告通过/失败/未运行。更新 README、PROGRESS、BLOCKERS、THIRD_PARTY。
交付可以本地启动和执行的代码，不要只生成伪代码或空目录。
遇到缺失硬件/私有资料，继续完成合成数据闭环并记录限制。
```

完成 M1 后，再把任务限定为 M2。不要把上面所有功能一次性交给编程代理无验收地实现。


## 16. 首期交付物：独立 Windows 桌面 App（强制）

### 16.1 产品形态与范围

CraneDiag 首期必须为可在公司 Windows 电脑独立安装使用的桌面应用，而不是网页、Notebook、仅命令行脚本或仅供开发者运行的源码。最终产品还包括独立 iOS 与 Android App。默认 PySide6 原生 GUI，Python 仅作为内部实现语言。首期以 Windows 11 x64 为验证目标；Windows 10 或其他系统兼容性在实际测试后才能声明。Android/iOS App 纳入最终产品范围，但不纳入 Windows MVP 开发及验收范围，按第 17 节后续实现。中心服务器和 TBOX 是后续数据服务，不是桌面 App 启动的必要条件。

### 16.2 构建及安装策略

- 候选打包工具：PyInstaller（https://github.com/pyinstaller/pyinstaller），优先 `onedir`，便于定位 Qt 插件、厂商 DLL 与可选模块；安装器候选 Inno Setup（https://github.com/jrsoftware/issrc）。在 Windows x64 环境实测后锁定版本，审核许可证与分发条件。
- `CraneDiag.exe` 为 GUI 入口，正常启动无控制台窗口。保留开发 CLI 用于测试及批处理；正式用户无需配置 Python、MATLAB、Git 或 Codex 才能运行基础诊断。
- 提供安装向导、桌面/开始菜单快捷方式、应用图标、版本信息和卸载入口。默认按用户安装，不擅自修改系统驱动、安全策略或注册表中的无关配置。
- 软件目录与用户数据分离；使用 `QStandardPaths` 获取 Windows 用户配置、日志、缓存及数据库目录，支持用户选择诊断报告和原始日志保存位置。升级保留用户资料及数据库，迁移前备份并验证恢复。卸载默认保留用户数据，清除须明确确认。
- 厂商驱动、许可证、可选 CANoe/INCA/CANape、MATLAB 等仍可能需要独立安装或授权，不能假定 PyInstaller 可打包并分发所有厂商组件；缺失时禁用相关功能并提示原因，不影响离线诊断。
- 不要求企业外网访问或 ChatGPT 登录。服务器与 AI 未配置时离线功能保持可用。上线后企业认证、规则同步和权限管理按第 11 节实现。
- 售后和研发两个发行配置共享代码，但分离受限资源、诊断规则、可选模块和权限。发行前检查安装目录与压缩包，禁止包含真实私有测试日志、未授权模型、标定数据、密钥及内部开发缓存。
- 安装包 SHA-256、依赖清单、许可证说明、版本号与发行记录必须提供；企业签名证书及审批流程具备后再执行正式代码签名，不伪造签名状态。

### 16.3 建议工程及产物路径（待实现）

```text
packaging/
  cranediag.spec
  cranediag.iss
  build_windows.ps1
  release_profiles/
    service.yaml
    engineering.yaml
assets/
  app.ico
  icons/
docs/
  USER_GUIDE.md
  RELEASE_NOTES.md
  THIRD_PARTY.md
dist/
  CraneDiag/CraneDiag.exe
  CraneDiag-Service-<version>-win-x64-setup.exe
  CraneDiag-Engineering-<version>-win-x64-setup.exe
  SHA256SUMS.txt
```

上述路径是建议契约，不代表已经生成安装包。M2 至少交付可启动的演示版；M6 提交正式候选安装包、构建脚本及测试记录。可选便携版为完整 `onedir` 目录压缩包，不把单个 exe 从依赖目录中取出单独分发。

### 16.4 App 发行验收清单

- [ ] 在未预装 Python 的干净 Windows x64 环境安装、启动、退出、卸载；记录 OS 和依赖版本。
- [ ] 断网启动，从桌面快捷方式完成 DBC/BLF 导入、自动诊断、报告导出全流程。
- [ ] 文件导入、诊断、设备扫描不阻塞 UI；支持取消、错误提示、重新连接及异常退出恢复。
- [ ] 在目标 DPI 和分辨率下验证中文字体、布局、曲线、表格、窗口缩放和键盘操作。
- [ ] 无设备、缺厂商驱动、许可证缺失、设备被占用、拔出时不崩溃；真实接入能力按第 13 节单独验证。
- [ ] 升级后配置、历史会话和诊断规则可读取；失败可恢复备份。
- [ ] 安装器和运行时不修改原有 VCU 工程，不绕过厂商授权；售后发行包不包含研发资产。
- [ ] 记录实际构建命令、产物路径、SHA-256、测试证据、已知限制；未执行测试标记 NOT RUN，不能声明正式发布。

### 16.5 对 Codex 的追加指令

完成 M0/M1 核心闭环后，在 M2 将现有功能接入真实 PySide6 GUI，并参考概念图构建工业风工作台。保持诊断内核与 GUI 解耦。M2 之后持续验证可打包性，不把所有打包问题推迟到 M6。若当前 Codex 环境不是 Windows，完成源码、测试和 Windows 构建脚本，但将实际安装包构建和干净 Windows 测试标记为待执行。不得声称跨平台模拟测试等同于 Windows 真实安装测试。


## 17. 多端 App 总体架构与演进约束（v1.2 新增）

### 17.1 产品范围与职责

最终交付三个可独立安装的 App：Windows、iOS、Android。首期仍执行 M0–M6，仅开发 Windows 客户端；M8/M9 是后续任务，不得作为当前启动或验收前提。TBOX 目前只确认支持历史导出，后续远程在线能力取决于企业接口与授权。

| 能力 | Windows（首期目标） | iOS（后续目标） | Android（后续目标） |
|---|---|---|---|
| 实体 CAN/CAN FD、UDS/J1939 | 核心，依硬件验证 | 不承诺直连，优先授权网关/数据服务 | 不承诺直连，优先授权网关/数据服务 |
| DBC/BLF/ASC 离线深度分析 | 支持 | 优先浏览报告、按需服务端分析 | 优先浏览报告、按需服务端分析 |
| XCP、A2L、Simulink 深度分析 | 后续研发功能 | 不分发研发原始资产 | 不分发研发原始资产 |
| 故障列表、证据曲线、维修建议 | 支持 | 支持授权数据 | 支持授权数据 |
| 案例反馈及知识库 | 本地；后续同步 | 授权查询、现场反馈 | 授权查询、现场反馈 |
| TBOX 历史诊断 | 后续支持 | 通过中心服务器查看 | 通过中心服务器查看 |
| TBOX 在线监控 | 仅开放接口并验证后 | 同左 | 同左 |
| 无网络 | 完整首期本地诊断 | 已授权的缓存与待同步反馈 | 已授权的缓存与待同步反馈 |

移动端功能划分为建议方案，并不意味着用户已确认手机只做查看；后续如需手机直连 CAN，必须另行验证实际 USB/蓝牙/Wi-Fi 网关、系统权限、协议、硬件授权及静默能力。禁止将 Windows 厂商 DLL 直接视为手机可用驱动。禁止实现远程执行器控制、任意发送、清故障码或刷写。

### 17.2 技术路线：共享诊断契约，不强制共享 UI

```mermaid
flowchart TD
    VEH[车辆 CAN 网络] --> ADP[Windows 硬件适配层]
    FILE[BLF/ASC/DBC 等本地资料] --> CORE[Python 诊断内核]
    ADP --> CORE
    CORE --> DESK[Windows PySide6 App / 本地 SQLite]
    DESK -. 后续授权同步 .-> API[中心 API / 鉴权与权限]
    TBOX[TBOX 历史导出] -. 后续授权导入 .-> API
    API --> DB[中心数据库与批准的数据存储]
    API --> JOB[服务端复用 Python 诊断内核]
    API --> IOS[iOS App]
    API --> AND[Android App]
```

- Windows 继续采用 Python 3.12 + PySide6 + PyQtGraph；当前无须更换技术栈、引入 Flutter 或开发 Web UI。
- 共享层为 `domain`、`diagnosis`、`application` 中与平台无关的逻辑及版本化 schema。核心禁止 import Qt 或 Windows 厂商 SDK；I/O 通过接口注入，报告可直接由 CLI/单元测试调用。
- 服务端后期候选 FastAPI + PostgreSQL，直接复用可独立调用的 Python 诊断内核，不维护第二套故障判定逻辑。
- iOS/Android 后期优先评估 Flutter/Dart（参考 https://github.com/flutter/flutter 与 https://docs.flutter.dev/），也可根据原生硬件需求改用 Swift/Kotlin。该选择尚未锁定，不安装相关 SDK，不在 M0–M6 创建移动端空壳。验证目标平台、依赖授权、构建与签名条件后记录 ADR。
- 不强行在手机运行整个 Python/Qt 应用，也不为了统一语言把已验证的诊断内核重写一遍；需要移动端离线执行规则时，先验证业务需求，再以相同契约及黄金测试样本评估移植方案。

### 17.3 多端接口及数据契约（首期预留）

首期在 `contracts/v1/` 固定实际 JSON 报告、会话摘要、证据、配置/规则版本的 schema，并用合成案例验证。下列名称为建议契约路径，开发时以真实字段定义为准：

```text
contracts/v1/
  session.schema.json
  finding.schema.json
  evidence.schema.json
  report.schema.json
  fixtures/
    demo_session.json
    demo_report.json
# M8 才加入 openapi.yaml、同步 API 和鉴权测试
# M9 才加入 mobile/ 与对应构建工程
```

- 跨端 ID 使用稳定的唯一 ID，明确 session_id、case_id、finding_id、evidence_id 引用关系；不可使用本机绝对路径作为跨端标识。
- 纳秒级整数及可能超过 JavaScript 安全整数范围的值在跨端 JSON 中采用十进制字符串或明确定义的无损编码；区分 UTC 绝对时间、会话相对时间、原始时钟和实际采样精度。
- 统一状态语义：UNKNOWN、缺失数据、版本不匹配、候选根因、人工确认和 DEMO 标记不得在移动端降级为正常或已确认。
- 报告必须关联 profile/rule/app/schema 版本和源数据哈希。不同客户端读取相同已审核报告时，结论、证据 ID、单位及数据质量必须一致；客户端不能擅自重新解释根因。
- 兼容性：schema 版本显式声明；允许向后兼容的新增可选字段；不兼容主版本明确拒绝或走受测迁移，禁止静默丢字段。
- 首期保留本地 JSON 导入导出作为离线交换，不要求本地服务监听端口，也不承诺现有导出的每一类数据都可对外同步。

### 17.4 服务器、同步与安全（M8）

在第 11.3 节接口基础上，后续按需增加案件列表、证据窗口、诊断任务状态和反馈接口；使用 OpenAPI 固定契约。接口路径与字段在 M8 审核后锁定，不把以下能力误写成已实现：

- 查询诊断案例与报告、分页、数据版本、权限过滤及审核状态。
- 按授权范围查询对应证据和降采样曲线；完整原始报文不默认下发手机，降采样不得代替原始诊断证据。
- 现场反馈采用独立追加记录，保留作者、时间、版本、审核状态；既有诊断结果不可被移动端直接覆盖。
- 批准后同步：本地 outbox、唯一幂等键、失败重试、明确的待同步/失败/成功状态、服务器版本号及冲突处理；不得直接同步整个 SQLite 文件。
- 经企业审批的认证与服务器端 RBAC，最小权限、传输加密、审计、会话撤销、缓存有效期和清除策略。移动端敏感凭据放系统安全存储，不能硬编码 API 密钥。
- 默认不开公网端口、不自动外传工程资料；缓存或上传内容按企业权限最小化，原始 A2L/HEX/DCM、Simulink 源模型和内部标定不默认进入中心服务或手机。

### 17.5 后续移动端界面和交付

移动端按手机屏幕重新设计，不把 Windows 多面板布局等比缩小。建议以车辆/案例、故障概览、证据详情、维修指引、现场反馈、同步状态为主，显式显示数据来源、采样时间、历史/实时状态和证据不足提示。当前 UI 图仍是 Windows 参考图，移动端 UI 尚未设计。

| 发行目标 | 后续交付与验证 |
|---|---|
| Windows | 按第 16 节生成 x64 安装程序，首期验收 |
| iOS | 在受支持的 macOS/Xcode、真实签名与授权分发环境构建，真机验证；分发方式由企业资质及审批决定 |
| Android | APK/AAB 候选交付格式，实际签名、安装和企业分发/商店路径待确认，真机验证 |
| 服务端 | 受控部署、API 契约、数据库迁移、权限和备份恢复验证 |

移动端发行验收：分别验证 iOS/Android 真机安装与退出、授权与撤销、断网缓存、失败重试、重复上传、冲突处理、旧 schema、报告/证据一致性、无权数据隔离以及隐私与分发审批。没有实际签名/真机测试时标记 NOT RUN，不声明已兼容。Windows M0–M6 不依赖以上交付。

### 17.6 当前 Codex 执行约束

本次只实施第 15 节 M0/M1，逐步进入 Windows M2–M6。新增多端要求只落实到核心解耦、版本化 JSON 契约与合成测试样本；不提前搭建 FastAPI 服务、移动端工程、账号系统或远程设备接口。禁止以“多端兼容”为由重写可用 Windows 代码，禁止声明未实际测试的 iOS/Android 或实车兼容能力。更新 `docs/ADR.md` 和 `docs/PROGRESS.md`，明确当前实现、后续计划和真实阻塞。
