# CraneDiag 1.0.0rc14 | Windows 发布候选

## 启动新版研发界面（公开源码）

在仓库根目录使用 Python 3.12 x64 和虚拟环境。保留源码目录结构，以便加载合成配置和界面资源。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[gui,dev]"
.\.venv\Scripts\python.exe -m cranediag.rd_desktop
```

在「故障诊断」选择「试跑故障样例」，即可查看合成的当前报码和历史报码。双击记录核对原始帧。也可以拖入本地 ASC 或 BLF 文件，按时间查看故障列表，导出 JSON 报告。采集页面支持设置保存格式、命名和分段。

公开版不含实车日志、车型 DBC、故障码表或控制器模型。实车信号解码和故障码说明需要在本机配置对应车型的资料。历史报码的时间表示日志接收时间，无法据此推断故障首次发生时间。

以下启动方式仍适用于原有桌面版。

面向 26 款和 27 款 50T 增程的离线诊断工具。整车诊断规则使用 DEMO 合成配置。研发版的「离线协议」可读取历史 BLF/ASC 中的 J1939 DM1、DM2 和已记录的 UDS 响应。

## Windows 桌面使用

应用目录内双击 `CraneDiag-Service.exe` 打开售后版，双击 `CraneDiag.exe` 打开研发版。售后版可选择保存位置、采集报文或打开现有 BLF/ASC。停止采集或打开报文后，软件自动分析故障并保存结果。PCAN 使用 PEAK 驱动。同星、ZLG、Vector 和 Kvaser 使用本机 TSMaster 64 位 SDK 和厂商驱动。

售后版窗口右上角可切换日间和夜间模式。软件会记住上次的选择。

售后版采集前可输入或选择故障现象。停止采集后，已匹配的现象会自动使用报文核对。打开已有 BLF 或 ASC 后，可在「按现象反查」手动选择。现已覆盖 33 类现象，首组使用「上不了高压」「挂不了挡」「踩油门无动力」「增程器不起机」「充电速度慢」「电动空压机不打气」「挂不上取力」等现场用语。结果显示报文支持的检查发现、请求和反馈、原始帧位置及所用 DBC 版本。

1. 解压到一个可写目录并准备 Python 3.12 x64。若有配套依赖包，将里面的 `wheelhouse` 文件夹解压到安装脚本旁。双击 `Setup-CraneDiag.cmd` 后会使用本地锁定的 wheel。也可以从已批准的 pip 源安装依赖。
2. 双击安装后生成的 `Start-CraneDiag-Service.lnk` 或 `Start-CraneDiag-Engineering.lnk`，直接打开 App。先点「试跑合成样例」，或手动选择 DEMO 配置与匹配的合成 BLF/ASC。
3. 在「报文工作台」「信号曲线」「诊断证据」之间切换。双击证据跳到原始帧。可将诊断结果导出为 HTML / JSON。曲线的竖线标出已判定事件。
4. 单次诊断扫描全段，但报文默认只预览前 5,000 帧；超过预览范围的证据可单独定位。每个信号最多显示前 12,000 个样点。读取中可以取消；软件等待后台释放文件后再关闭，不生成部分报告。

顶部可切换「26 款 50T 增程」和「27 款 50T 增程」。点击「车型资料」查看或更新当前车型的故障码和表内规则依据。研发版按车型记忆各自选定的规则配置目录和软件版本。流程详见 [桌面使用指南](docs/USER_GUIDE.md#车型资料与规则配置)。

研发版读取 DM1 或 DM2 后，按当前车型的 SPN 和 FMI 显示故障描述。选中报码可展开来源行和原表条件，导出的 JSON 会记录此次匹配使用的工作簿版本。

选择「全段汇总」可按通道、源地址和 SPN/FMI 查看重复报码的条数及首末证据帧。汇总涵盖逐条预览范围以外的有效报码。

研发版的「报文采集」可识别 PCAN 通道，并将经典 CAN 报文以只听模式录制为 BLF。点击「开始只听采集」后持续接收，点击「停止采集」后保存。

PCAN 录制结束后，研发版自动识别 J1939 DM1 当前报码和 DM2 历史报码，用所选车型的故障码表匹配描述。录制目录内的 `faults.json` 保存识别结果与证据。已有 BLF 或 ASC 可在「离线协议 → 自动识别故障」中读取。

识别页面顶部显示识别状态和报码组数。列表第一列显示故障描述。选中报码后，顶部同时显示完整故障名称、来源和首末证据帧。

在「自动识别故障」中点击「选择车型 DBC」，可为 26 款和 27 款各自配置 DBC。软件还会解析有明确枚举的故障位和等级，并在报告中记录信号值、DBC 指纹及证据帧。

研发版可点击「试跑多规则样例」，再从「当前规则」切换结论、证据和事件曲线。同一报告包含本次核验的全部规则。

等价命令为 `python -m cranediag gui --profile profiles/demo`，需要先安装 `.[gui]` 依赖。从项目根目录启动可直接使用一键样例。

## Windows 11 快速运行（PowerShell）
在解压后的 CraneDiag 目录执行。使用 Python 3.12 x64。
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m cranediag demo generate --out .\demo_out
.\.venv\Scripts\python.exe -m cranediag diagnose --profile .\profiles\demo --log .\demo_out\abnormal.blf --out .\reports\demo
Invoke-Item .\reports\demo\report.html
```
初次安装需要批准的镜像或离线 wheel；装好后诊断不用联网。Linux 的虚拟环境解释器位于 `.venv/bin/python`。无须安装即可直接打开 `examples/abnormal/report.html` 查看示例结果。

## 验收用例
| 样例（ASC 与 BLF） | 现象判定 | 原因判定 |
|---|---|---|
| normal | 未触发：窗口内收到运行反馈 | 不评估 |
| abnormal | 已触发：请求持续但没有运行 | 示例功率低且随后锁存，有候选证据 |
| missing | 已触发 | 缺功率帧，不归因 |
| stale | UNKNOWN | 运行反馈过期 |
| short | UNKNOWN | 日志过短，不能证明持续 |
| abnormal + `--software-version unknown` | UNKNOWN | 软件版本不匹配 |

报告里的帧号从 1 开始，按读取顺序编号。时间为会话内相对值，源时间戳另存。DBC 按通道、标准/扩展帧和 CAN ID 区分。配置使用可读 YAML，支持 all/any/not 和白名单比较。事件与候选原因分开，锁存不能单独证明低功率。样例中的功率、帧 ID、信号和时间均为合成值。


## v1.2 里程碑与报告契约
当前含 M0/M1 的 DEMO 离线闭环、M2 双版界面和 M3 CAN 录制。已在 PCAN-USB Pro FD 上验证经典 CAN 只听录制和回放。M4 支持经典 J1939 DM1/DM2 单帧及广播 BAM 重组，也可按指定 CAN ID 对读取日志中的 UDS DTC 和单 DID 响应。详见 `docs/PROGRESS.md`。
使用 `python -m cranediag inspect-report --input examples/abnormal/report.json` 校验并读取离线交换报告。
使用 `python -m cranediag inspect-traffic --log examples/traces/abnormal.blf` 读取整段日志的报文分组、间隔统计及证据帧号。研发版「报文工作台」也可运行和导出这项统计。
研发版「报文工作台 → 周期核验」可按明确的报文分组、应发送时间窗和间隔上限检查日志。该页面提供合成配置和日志的一键样例。
`contracts/v1` 含 Schema 与样例。原 v0.2 未带契约版本的报告需从原日志重新导出。

Windows 两个独立 onedir 构建步骤见 [桌面使用指南](docs/USER_GUIDE.md)。两版可分别保存日夜主题，暂不含 Windows 安装程序。
