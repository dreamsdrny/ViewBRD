"""Offline, escaped HTML report. No JavaScript, external links or design uploads."""

from html import escape
import json

from ..comparison.insights import KINDS, STATUS, enrich_report


def html_report(report):
    report = enrich_report(report)
    e = lambda value: escape(str(value), quote=True)

    def table(headers, rows):
        return "<table><thead><tr>" + "".join(f"<th>{e(v)}</th>" for v in headers) + "</tr></thead><tbody>" + "".join(
            "<tr>" + "".join(f"<td>{e(v)}</td>" for v in row) + "</tr>" for row in rows) + "</tbody></table>"

    overview = report["overview"]
    output = ["<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width'>",
              "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:\">",
              "<title>BRD 版本核对报告</title><style>body{font:15px/1.6 'Microsoft YaHei','Segoe UI',sans-serif;margin:24px;color:#182b3a;background:#f5f7fa}"
              "h1,h2{color:#123d58}table{border-collapse:collapse;width:100%;margin:12px 0;background:white}td,th{border:1px solid #ccd6de;padding:8px;text-align:left;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}"
              "th{background:#e2edf4}article{background:white;border:1px solid #ccd6de;padding:16px;margin:18px 0;break-inside:avoid}.important{border-left:6px solid #d47b00}.notice{background:#fff2d6;padding:12px}"
              "pre{white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer}a{color:#07558e}.old{color:#ad1c37}.new{color:#087044}.badge{font-weight:bold}"
              "@media print{body{margin:8px;background:white}details{display:block}}</style>",
              "<h1>BRD 版本核对报告</h1>", f"<p class='badge'>{e(overview['headline'])}</p>",
              f"<p>{e(report.get('baseline', ''))} → {e(report.get('target', ''))} · {e(overview['file_identity'])}</p>",
              "<div class='notice'>只核对已导入设计子集；未发现几何差异不等于制造说明、文字、负片铜层或完整 BRD 一致。Gerber/钻孔/IPC 未自动参与。</div>",
              "<h2>优先核对</h2><ul>"]
    for text in overview["highlights"]:
        output.append(f"<li>{e(text)}</li>")
    output.extend(["</ul><h2>输入文件与追溯信息</h2>", table(["角色", "文件", "SHA-256", "字节数"],
        [(role, report.get("sources", {}).get(side, {}).get("path", "未提供"), report.get("sources", {}).get(side, {}).get("sha256", "未提供"),
          report.get("sources", {}).get(side, {}).get("bytes", "未提供")) for side, role in (("baseline", "基准"), ("target", "目标"))]),
        f"<p>报告协议：{e(report.get('schema'))}；算法版本：{e(report.get('algorithm_version'))}；显示增强版本：{e(report['readable_report_version'])}</p>",
        "<h2>按类型核对结论</h2>", table(["类型", "新增", "删除", "修改", "待确认", "不可判定", "结论"],
            [(r["label"], *[r["counts"].get(s, 0) for s in ("added", "deleted", "modified", "unresolved", "unsupported")], r["conclusion"]) for r in report["by_kind"]])])
    inventory = report.get("inventory", {})
    if inventory:
        a, b = inventory.get("baseline", {}), inventory.get("target", {})
        kinds = sorted(set(a.get("physical_by_kind", {})) | set(b.get("physical_by_kind", {})))
        output.extend(["<h2>输入设计对象统计</h2><p>物理焊盘/过孔已分组，不把逐层实例重复计算。数量相等不代表内容一致。</p>",
                       table(["对象类型", "基准数量", "目标数量", "净变化"], [(KINDS.get(k, k), a.get("physical_by_kind", {}).get(k, 0), b.get("physical_by_kind", {}).get(k, 0),
                              b.get("physical_by_kind", {}).get(k, 0) - a.get("physical_by_kind", {}).get(k, 0)) for k in kinds])])
    output.extend(["<h2>按图层统计</h2>", table(["基准层", "目标层", "基准实例数", "目标实例数", "变化统计"],
         [(r["baseline_layer"], r["target_layer"] or "未映射", r["baseline_objects"] if r["baseline_objects"] is not None else "原报告未记录",
           r["target_objects"] if r["target_objects"] is not None else "原报告未记录", " / ".join(STATUS.get(s, s) + ":" + str(n) for s, n in r["counts"].items()) or "未检出超过容差变化") for r in report["by_layer"]]),
         "<h2>差异索引</h2><ol>"])
    ordered = sorted(report["findings"], key=lambda f: (0 if f["priority"] == "重点" else 2 if f["status"] in ("unsupported", "unresolved") else 1))
    for i, f in enumerate(ordered):
        output.append(f"<li><a href='#finding-{i}'>{e(f['priority'])} · {e(f['status_label'])} · {e(f['label'])} · {e(f['change_summary'])}</a></li>")
    output.append("</ol>")
    for i, f in enumerate(ordered):
        output.extend([f"<article id='finding-{i}' class='{'important' if f['priority'] == '重点' else ''}'>",
                       f"<h3>{e(f['priority'])} · {e(f['status_label'])} · {e(f['kind_label'])} · {e(f['label'])}</h3>",
                       f"<p>{e(f['change_summary'])}</p><p>图层：{e(' / '.join(f['layers']))}<br>位置：{e(f['location'])}</p>",
                       table(["修改前 / 基准", "修改后 / 目标"], [(f["before_display"], f["after_display"])]),
                       f"<p>{e(f['engineering_note'])}</p><p>{e(f['note'])}</p>"])
        if f["changed_values"]:
            output.append(table(["字段", "修改前", "修改后"], [(r["field"], r["before"], r["after"]) for r in f["changed_values"]]))
        output.append("</article>")
    output.extend(["<h2>范围、容差与限制</h2><ul>"])
    output.extend(f"<li>{e(note)}</li>" for note in overview["scope_notes"] + report.get("limitations", []))
    output.extend(["</ul><details><summary>比较选项 / 容差内忽略统计</summary><pre>",
                   e(json.dumps({"options": report.get("options", {}), "ignored": report.get("ignored_within_tolerance", {})}, ensure_ascii=False, indent=2)), "</pre></details></html>"])
    return "\n".join(output)
