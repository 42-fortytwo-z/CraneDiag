"""Presentation of a diagnosis; no UI or CAN access."""
import html
import json

from .contracts import to_wire
from .storage import atomic_write


def finding_section(finding):
    s = html.escape
    labels = {"TRIGGERED": "现象成立", "NOT_TRIGGERED": "本段未触发",
              "UNKNOWN": "证据不足", "SUPPORTED": "候选原因有样例证据支持",
              "INSUFFICIENT": "证据不足，无法归因", "REFUTED": "样例不支持该候选原因",
              "NOT_EVALUATED": "未评估原因"}
    capture_notice = "<p>录制未完整，无法判定。</p>" if finding["reason"] == "CAPTURE_INCOMPLETE" else ""
    rows = []
    for e in finding["evidence"]:
        row = [e["frame_seq"], f'{e["t_ns"]/1e9:.6f}', e["bus"],
               e["signal"], e["value"], e["unit"] or "", e["data_hex"]]
        rows.append("<tr>" + "".join(f"<td>{s(str(x))}</td>" for x in row) + "</tr>")
    return (
        f'<section><h2>{s(finding["name"])} · {labels[finding["state"]]}</h2>'
        f'{capture_notice}'
        f'<p>{labels[finding["cause_state"]]}。缺失信号 '
        f'{s("、".join(finding["missing_signals"]) or "无记录")}</p>'
        '<h3>证据</h3><table><thead><tr><th>帧号</th><th>相对时间 s</th><th>总线</th>'
        '<th>信号</th><th>物理值</th><th>单位</th><th>原始数据</th></tr></thead><tbody>'
        + "".join(rows) + '</tbody></table></section>'
    )


def export(out, result):
    wire = to_wire(result)
    serialized = json.dumps(wire, ensure_ascii=False, indent=2, allow_nan=False)
    sections = "".join(finding_section(f) for f in result.get("findings", [result["finding"]]))
    body = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>CraneDiag DEMO</title>'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<style>body{font:16px system-ui;max-width:950px;margin:2rem auto;padding:0 1rem}'
        'section{margin:2rem 0}table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:.35rem}'
        'pre{overflow:auto;background:#f5f7fa;padding:1rem}</style>'
        '<h1>CraneDiag 离线诊断</h1><p><strong>DEMO 合成配置</strong></p>'
        f'{sections}<details><summary>完整报告数据</summary>'
        f'<pre>{html.escape(serialized)}</pre></details></html>'
    )
    out.mkdir(parents=True, exist_ok=True)
    for name, text in (("report.json", serialized + "\n"), ("report.html", body)):
        atomic_write(out / name, text)


