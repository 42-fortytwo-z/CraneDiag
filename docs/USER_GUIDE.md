# CraneDiag 1.0.0rc9 | Windows 发布候选

**整车诊断规则使用 DEMO 配置。研发版可从历史文件读取 J1939 报码和已记录的 UDS 响应。**

在 Windows 开发环境首次运行 `Setup-CraneDiag.cmd`，然后双击项目目录中生成的 `Start-CraneDiag-Service.lnk` 或 `Start-CraneDiag-Engineering.lnk`。快捷方式直接打开 App，无需控制台窗口。研发和售后各有入口，日间和夜间设置按版本保存。移动安装目录后，可再次运行安装脚本生成快捷方式。

离线安装需要 Windows x64 和 Python 3.12 x64。将配套依赖包中的 `wheelhouse` 文件夹放在安装脚本旁，再运行脚本。脚本读取带 SHA-256 的锁定清单，并通过本地 wheel 安装。也可将 wheelhouse 目录作为脚本第一个参数。离线安装后若直接使用 CLI，可在解压目录的 PowerShell 中执行 ``$env:PYTHONPATH = (Resolve-Path .src).Path``，再用 `.venv` 中的 Python 运行命令。

1. 点击「试跑合成样例」或选择匹配的 BLF/ASC 文件，点击「开始诊断」；读取期间可以取消。
2. 在「诊断概览」看现象是否成立，再去「诊断证据」。研发版还可以查看原始报文和曲线，并双击证据定位到原始帧。
3. 在「报告导出」保存 HTML 和版本化 JSON。报告只保存在所选目录。UNKNOWN 不等于正常，候选原因也不等于已人工确认。
4. 研发版的报文预览最多 5,000 帧，曲线每个信号最多 12,000 点，诊断扫描完整日志。

## 车型资料与规则配置

1. 在窗口顶部选择「26 款 50T 增程」或「27 款 50T 增程」。两个入口分别记忆上次选择的车型。初次打开默认显示 26 款。
2. 点击「车型资料」。在「故障码」按来源工作表、SPN、FMI 或故障描述查找。选中条目后可查看源工作表行号和完整文字。切到「规则依据」可查询源表中的检测使能、触发、持续时间和恢复条件。
3. 点击「导入 / 更新故障码表」并选择当前车型的 XLSX。26 款故障主表为 `Sheet1`，27 款故障主表为 `VCU`，并支持 BMS、MCU、TCU、油泵电机、PDU、空压机 ACM 和 DCDC 故障分表。每款导入资料独立保存在本机用户目录 `%LOCALAPPDATA%\CraneDiag\vehicles`，两个入口均可查看。XLSX 以只读方式打开。导入失败时保留上次成功保存的资料。
4. 在研发版「当前车型的规则配置目录」为两款分别选择配置目录。目录中的 `rules/rex.yaml` 或 `rules/index.yaml` 决定该配置运行哪些规则。切换车型后，界面清除前一轮日志和诊断结果并恢复所选车型的目录和软件版本。售后版提供资料查阅和默认 DEMO 回放。

Excel 里的自然语言、单位和待定标记按原文显示。它们是待核验的规则依据。当前回放加载器接受 DEMO 配置。一键试跑使用内置合成数据，并保留已保存的车型配置。

## 多规则诊断

研发版可点击「试跑多规则样例」。当前规则选择器会同时切换概览、证据和曲线事件。导出的 HTML 与 JSON 会包含所有规则。

多规则配置在配置目录的 `rules/index.yaml` 中按顺序列出规则文件名，格式与 [DEMO 规则集](../profiles/demo/rules/demo-suite.yaml) 一致。每个规则文件须置于同一 `rules` 目录，规则 ID 需唯一。CLI 可通过 `diagnose --rule-set demo-suite.yaml` 指定其他索引。单规则配置继续使用 `rules/rex.yaml`。当前规则加载器适用于 DEMO 配置。

研发版的「研发工具」包含报文工作台、信号曲线、离线协议和报文采集。窗口变窄时可横向滚动表格，也可拖动表头分隔线调整列宽。把鼠标悬停在路径输入框上可以查看完整路径。

## 研发版报文工作台

- 「报文预览」可按诊断配置里的总线和十六进制 CAN ID 筛选。筛选范围是诊断载入的前 5,000 帧及单独定位的证据帧。双击诊断证据会清除筛选并定位到对应帧。
- 「全段统计」可直接选择 BLF 或 ASC。按采集通道、CAN ID、标准或扩展帧、经典 CAN 或 FD、收发方向分别统计。表格按观测到的最长间隔从大到小显示。单帧组只有计数，错误帧和远程帧单列计数。时间戳异常及达到分组上限时，界面会显示被跳过的帧数。
- 「导出 JSON」保存完整统计，包括日志 SHA-256、读取质量、间隔值和最长间隔两端的原始帧号。界面筛选只影响表格。统计反映日志中的观测间隔，评估通信超时仍需要已核实的周期、工况和通道覆盖。

```powershell
.\.venv\Scripts\python.exe -m cranediag inspect-traffic --log .\记录.blf
```

## 研发版周期核验

打开「报文工作台 → 周期核验」。点「试跑合成样例」可以同时看到在上限内、间隔超限和无法核验三种结果。检查其他日志时，选择 BLF 或 ASC 和匹配的 JSON 核验配置，再点「开始核验」。配置结构可参考 [DEMO 核验配置](../profiles/demo/timing.json)。

- `source` 记录预期周期和工况来源，`demo` 标明是否使用合成配置，`window_ms` 给出已知报文应发送的起止时间。时间为日志相对时间，单位为整数毫秒，两端均纳入核验。
- 每项 `checks` 指定采集通道、CAN ID、标准或扩展帧、经典 CAN 或 FD、收发方向、预期周期 `period_ms` 和允许的最大间隔 `max_gap_ms`。间隔上限应大于或等于预期周期。CAN ID 可用整数或以 `0x` 开头的十六进制。
- 程序比较窗口内相邻数据帧的时间间隔。间隔等于上限时记为在上限内。时间窗未完整覆盖、目标通道或报文未观测到、只有单帧或所有帧时间戳相同，以及录制不完整或时基异常时，会给出无法核验的原因。无超限但窗边观测不足时也会提示。
- JSON 记录日志与配置的 SHA-256、阈值、最长间隔两端帧号，以及超限次数。ECU 掉线定性还需结合已核实的工况、供电状态和采集覆盖。

```powershell
.\.venv\Scripts\python.exe -m cranediag inspect-timing --log .\examples\traces\abnormal.blf --policy .\profiles\demo\timing.json
```

## 研发版虚拟 CAN 采集

1. 进入「报文采集」，点击「录制虚拟样例」并选择输出目录。界面显示录制状态和两个通道的帧数。
2. 录制完成后点击「回放录制」，从诊断概览查看结论，也可打开原始帧和信号曲线。
3. 停止录制或出现丢帧时，保留已有的 `partial.blf` 和 `capture.json`。如需查看部分录制，请保留这两个文件在同一目录。诊断报告会注明录制未完整，结论为 `UNKNOWN`。

以下命令在项目目录运行。每次录制生成独立子目录，终端输出实际日志路径。

```powershell
.\.venv\Scripts\python.exe -m cranediag capture list
.\.venv\Scripts\python.exe -m cranediag capture demo --case abnormal --out .\captures
```

虚拟总线使用合成时间和帧内容。`capture.json` 记录队列丢帧、接收超时和各通道录制帧数。虚拟后端未提供驱动丢帧计数，此项为 `null`。

## 研发版 PCAN 采集

1. 确认 Windows 已安装 PEAK 驱动。打开「报文采集」并点击「识别 PCAN」，选择已接线的空闲通道和总线波特率。完成其他软件的采集并释放通道后，可点击「识别 PCAN」刷新占用状态。
2. 点击「开始只听采集」并选择输出目录。采集持续到点击「停止采集」。
3. 停止后，软件释放 PCAN 通道，把 `pcan.blf` 和 `capture.json` 保存到同一目录，再自动打开故障识别结果并保存 `faults.json`。如果驱动在采集中报错，已收到的报文保存为 `partial.blf`。

## 研发版离线协议

打开「离线协议」，选择 J1939 DM1、J1939 DM2 或 UDS，再载入 BLF 或 ASC。「导出 JSON」保存当前协议的结果、源日志 SHA-256 和证据帧号。

选择「自动识别故障」可以一次扫描同一日志里的 DM1 和 DM2。表格标注当前报码和历史报码，并按所选车型匹配 SPN/FMI。未查到车型描述的报码仍显示 SPN、FMI、来源和证据帧。报告里的 `DM1` 与 `DM2` 各自保留原始报码预览、传输异常和故障码表版本。未解出有效 DM1 时，界面显示当前报码状态未知。

识别完成后，顶部显示识别结果与组数，列表首列显示故障描述。选中任意一行，顶部会显示该条的来源、出现次数和首末证据帧。展开「扫描详情」可查看扫描范围、匹配、异常和报告保存状态。

「选择车型 DBC」可多选当前车型的 DBC，文件路径按车型保存。自动识别会读取 DBC 明确定义的故障位和等级。表格显示状态、CAN ID 和首末证据帧。`faults.json` 的 `dbc_faults` 还记录信号名、原始值、DBC 的 SHA-256 和证据帧数据。同一帧格式存在相互冲突的 DBC 定义时，软件会跳过这些帧并显示数量。

### J1939 DM1 与 DM2

表格显示 SPN、FMI、车型资料、相对时间、采集通道、源地址、发生次数及证据帧号。

- 选择正确车型并读取日志后，车载报码会按 SPN 和 FMI 同时匹配故障码表。单条命中显示描述，多条命中显示候选数量。旧转换方式保留原始字节，缺表和无匹配各自有状态。
- 选中匹配行，点击「查看匹配条目」或双击，可查看候选条目的工作表行号、触发和恢复条件。表内描述供故障对照，车辆报文中的源地址可用于进一步核对报码控制器。
- 桌面导出的 DM1/DM2 JSON 在 `catalog_lookup` 中记录车型、工作簿名称和 SHA-256，以及逐条预览和汇总中命中的报码和来源行。同一对 SPN/FMI 的候选只列一次。原始报文证据、灯状态和传输问题可在协议报告中查看。工作簿更新后重新读取日志即可匹配新表。

勾选「全段汇总」后，程序按通道、源地址、SPN 和 FMI 分组。每组的「报码条数」统计包含该码的报文数。同一报文重复列出的报码按一条计数。首末证据按报文首帧在日志里的顺序确定，BAM 保留该次传输的原始帧号列表。双击汇总行同样可查看车型资料。

桌面和 CLI 的 JSON 都通过 `dtc_summary` 保存全段汇总。最多保留 2,000 组。达到上限后，已有分组继续统计，未入组的报码条数另行记录。旧转换方式的原始字节保存在逐条预览范围内的 `messages` 中。

CLI 可直接输出协议 JSON。

```powershell
.\.venv\Scripts\python.exe -m cranediag inspect-dm1 --log .\记录.blf
.\.venv\Scripts\python.exe -m cranediag inspect-dm2 --log .\记录.blf
```

两种模式都支持经典 CAN 单帧和广播 BAM。缺包、重复包、超时和未完成的重组分别计数。旧转换编码只保留原始字节。整份日志参与统计，JSON 默认预览前 500 条带故障或不可用标记的消息，并标出省略数量。零条结果仅表示该段日志里没有观测到所选报码。

报码字段、历史故障 PGN 与广播传输见 [Beijer DM1 字段说明](https://www.beijerelectronics.com/docs/drivers/x2/CAN-FreeCAN-built-in/Latest/iX/en/additional-information.html#read-dm1-message---dm1)、[Danfoss J1939 DM2 说明](https://assets.danfoss.com/documents/latest/530408/BC512174249024en-000103.pdf#page=19) 和 [Temposonics J1939 协议手册](https://temposonics.encoders.ru/pdf/Protocol_Manual_MH-Series_MH_SAE_J1939_EN.pdf#page=10)。

### 被动 UDS

填写采集文件中实际使用的请求和响应 CAN ID。29 位 CAN ID 勾选界面的「29 位 CAN ID」，CLI 使用 `--extended`。例如，下面的命令使用合成样例中的 11 位 ID 读取历史文件。

```powershell
.\.venv\Scripts\python.exe -m cranediag inspect-uds --log .\记录.asc --request-id 0x7E0 --response-id 0x7E8
```

适用于经典 CAN 的 ISO-TP 普通寻址，支持单帧和多帧重组。支持的响应包括 `0x19 01` 按状态掩码统计 DTC、`0x19 02` 按状态掩码读取 DTC、`0x19 0A` 读取支持的 DTC，以及 `0x22` 读取单个 DID。DID 值以原始十六进制保留。界面显示正响应、负响应、等待、超时、缺包和未配对响应等状态。

离线分析使用 1 秒首次响应窗口、收到 `0x78` 后 5 秒等待窗口，以及 1 秒分段间隔。日志提早结束会标记为未完成。JSON 按整份日志统计，默认保留前 500 个事件和对应帧号。协议格式参考 [Linux ISO-TP 文档](https://dri.freedesktop.org/docs/drm/networking/iso15765-2.html) 和 [UDS 服务说明](https://udsoncan.readthedocs.io/en/latest/udsoncan/services.html)。

## Windows 原生 onedir 演示构建
在 Windows 11 x64 装好 Python 3.12 x64 后，在项目目录打开 PowerShell：
```powershell
.\packaging\build_windows.ps1
```
脚本装依赖、运行测试并分别构建 `dist/CraneDiag-Service` 和 `dist/CraneDiag-Engineering`，每个目录里有自己的 EXE。脚本从非项目目录启动两个 EXE 运行合成回放检查，记录 EXE 的 SHA-256。整目录复制，不能只复制 EXE。企业环境请使用批准的依赖源。也可在用户自己的 GitHub 仓库手动运行 Windows desktop demo 工作流，**仅允许合成数据和通用代码**。

- 以上是构建流程，交付源码不含 Windows EXE。
- M6 安装包、卸载、更新、代码签名和干净系统测试仍未完成。这两个 onedir 目标不是安装程序。

## Windows M2 界面验收

1. 构建通过后，将两个完整的 `dist` 应用目录复制到未预装 Python 的 Windows 11 x64 电脑，例如放在 `C:\诊断验收\` 下。断网后分别双击两个 EXE。
2. 将显示分辨率设为 1920×1080，逐档检查 100%、125%、150% 缩放。每次更改缩放后重新打开应用，用 Tab 和空格检查导航、导入和导出按钮，必要时滚动导入区。
3. 通过中文路径导入 `examples/traces/abnormal.blf` 的副本。完成诊断后，用中文目录导出 HTML 和 JSON。确认 HTML 的结论和证据可读，JSON 的 `app_version` 与所运行版本一致，`schema_version` 为 `1.0`，`finding.state` 为 `TRIGGERED`。研发版再查看波形并双击证据跳转到原始帧。
4. 两版分别切换日间和夜间，关闭后重开确认主题各自保存。另以 1280×720、100% 缩放检查紧凑布局。
