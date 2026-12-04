"""Import provenance and limitations, not a claim of manufacturing completeness."""

from collections import Counter

from ..domain.model import Board


def quality_report(board: Board) -> dict:
    report = dict(board.import_report)
    report.update(
        {
            "board": board.name,
            "source": board.source,
            "model_objects": len(board.objects),
            "model_by_kind": dict(Counter(o.kind for o in board.objects)),
            "layers": len(board.layers),
            "copper_layers": sum(l.kind == "copper" for l in board.layers),
            "components": len(board.components),
            "nets": len(board.nets),
            "warnings": list(board.warnings),
        }
    )
    report.setdefault("origin", "未提供结构化导入统计（JSON/其他适配器）")
    report.setdefault("status", "limited" if board.warnings else "unverified")
    report.setdefault("issues", [])
    report.setdefault(
        "limitations", ["数据未经过制造级完整性认证；没有自动 DRC/DFM 判定。"]
    )
    return report


def quality_text(board: Board) -> str:
    report = quality_report(board)
    lines = [
        f"导入质量报告 · {board.name}",
        f"来源：{board.source}",
        f"状态：{'存在限制/近似' if report['status'] == 'limited' else '未完成制造级验证'}",
        f"模型：{report['model_objects']:,} 对象 / {report['copper_layers']} 铜层 / "
        f"{report['components']} 器件 / {report['nets']} 网络",
        "",
    ]
    if report.get("raw_blocks") is not None:
        lines.extend(
            [
                f"读取原始块（本适配协议）：{report['raw_blocks']:,}",
                f"产生模型实体的来源块：{report.get('represented_source_blocks') or 0:,}",
                "原始块含链接、模板和元数据；与实体不是一对一，不计算假覆盖率。",
                "",
            ]
        )
    lines.append(
        "对象类型："
        + ", ".join(f"{k}={v:,}" for k, v in report["model_by_kind"].items())
    )
    lines.extend(["", "限制与近似：", *["• " + text for text in report["limitations"]]])
    if report["issues"]:
        lines.extend(["", "适配事件（计数是事件/形状，不等于省略的 PCB 对象总数）："])
        lines.extend(
            f"• {item['message']}：{item['count']}" for item in report["issues"]
        )
    if board.warnings:
        lines.extend(["", "导入原文：", *["• " + text for text in board.warnings]])
    return "\n".join(lines)
