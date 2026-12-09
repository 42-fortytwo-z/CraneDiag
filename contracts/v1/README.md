# CraneDiag exchange contract 1.x
以 report.schema.json 为根，和 session、finding、evidence 三份 schema 一起解析；官方 schema 标识为离线逻辑 ID，不需要联网。兼容规则参见 DEVELOPMENT.md §17.3。

契约 1.0 继续提供单条 finding。契约 1.1 的 findings 按规则配置顺序列出全部结论，finding 同步保留其中第一条。各结论和证据分别使用独立 ID。

- 精确时间按十进制字符串传输：elapsed_ns、event_t_ns、t_ns；null 表示未知/未发生。
- 原时间戳为读取器返回值的十进制秒表示。BLF 源时间与 ASC 的相对源时间不混用，不能从纳秒字段推断采集分辨率。
- 所有接收端保持 UNKNOWN、DEMO、归因状态、证据 ID 和单位原样；不得从缺失推断正常。
- 允许兼容小版本加字段，拒绝不支持的大版本及引用指向错误。程序不向 schema URL 发请求。
- fixtures 中仅合成样例；demo_session.json 是 demo_report.json 的会话摘要。
