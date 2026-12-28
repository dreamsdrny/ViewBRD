# v0.11 · Excel / 逐层 SVG 与工程复核工作区

## 交付目标

- 不再通过 GUI 输出 JSON 核对报告，提供 `.xlsx`、当前层 `.svg`、全层 `.zip`。
- 核对报告保留来源、参数、状态和限制，未知项不伪装成一致。
- `D00001…` 是同一次比较的稳定复核编号，GUI / Excel / SVG 共用；不写回 BRD。
- 专业复核工作区不等于制造认证，当前仍是导入二维子集。

## 代码职责

| 模块 | 职责 |
|---|---|
| `comparison/layers.py` | 图层配对、改名/未映射/目标独有层归属、D 编号 |
| `services/comparison_excel.py` | openpyxl 流式多 sheet、坐标、状态色、链接、长文本分段、可选 XY 分布图 |
| `services/comparison_svg.py` | 按层输出真正矢量路径、文字、孔洞、前后颜色及编号框注 |
| `services/comparison_delivery.py` | 原输入保护、原子写入、Excel 与逐层 ZIP 组织、取消与临时文件清理 |
| `services/comparison_worker.py` | 后台加载、核对、导出及协作取消 |
| `ui/comparison/window.py` / `style.py` | 文件/参数区、图层目录、联动画布、结构化前后值与导出入口 |

新增运行依赖：openpyxl 3.1.5、et-xmlfile 2.0.0；源码/wheel 许可原文随发布包保留。

## 同时修正的问题

1. 基准未映射层可能在单层显示中串到目标同名层：改为明确的配对侧过滤，不用名称兜底猜测。
2. region 使用映射后图层名，旧筛选逻辑漏掉改名层：统一 `difference_on_layer`。
3. 新文件加载后取消映射仍替换输入状态：仅在用户确认映射后交接输入；失败/取消保留原结果。
4. 任务失败/取消仍可能显示“完成”：增加独立运行/失败/取消状态，不覆盖旧结果。
5. Excel 写入设计字符串：强制文本类型，不执行公式；超长值不静默丢失，分段附录保存。
6. 导出失败或中断：目标文件直到完整写入才原子替换，清理本次私有临时文件和 openpyxl XML spools。
7. 图层级不可判定没有物理坐标：不编造定位框；SVG 使用明确文字警告。
8. 筛选改变后旧区域标记残留：清理上次差异覆盖，再按新选择绘制。

## 验收

- pytest：**323 passed**；1 条原有 Qt 拖放 API 弃用警告。
- Ruff F 类检查通过。
- XLSX 用 openpyxl 重新打开，验证 sheet、数值坐标、状态、内部/外部链接、长文本、公式保护及图表引用。
- SVG 用 XML 解析逐个验证，确认不使用截图 `<image>`、无脚本，框注编号与 Excel 对应。
- 取消测试覆盖 Excel / SVG / ZIP，确认旧输出与两份输入都不被覆盖。
- 端到端自测 `--comparison-self-test` 验证原查看窗口保留、Excel 多 sheet、逐层 SVG ZIP 及 GUI 截图。
- Windows 冻结包另通过复制到中文目录、清空 PATH、移除外部 Python/EDA 环境后的自动运行检查。

## 私有实板样本

`S-860-000686_FAB_BRD_Rev_A.BRD` / `S-860-000759_FAB_BRD_Rev_A.BRD`：

- 90 sheet（7 个公共 sheet + 83 个逐层 sheet）。
- 83 张单层 SVG，交付包无 JSON。
- 8 条结果：1 条制造说明修改、5 条新增文字、2 条负片层不可判定。
- `MANUFACTURING/FAB_NOTES` 的 `ENIG → IMSN` 在画布、表格、SVG 中编号一致。
- 本机热缓存导入/核对/导出约十余秒；仅 Excel + 全层 SVG ZIP + 单层 SVG 导出约 5.9 秒，非性能保证。
- SHA-256 复核两份 BRD 不变，旧 `revision-comparison.json` 不变。
- 本机样本输出：`build/686-759-review-final.xlsx`、`build/686-759-review-final.zip`、`build/686-759-fab-notes-final.svg`。

**尚未逐项人工对照全部 Allegro 对象；未在独立干净虚拟机验证；未通过制造认证。** 原生 BRD 不写回；原软件 `.evpcb` 工程、查看模型缓存及开发诊断仍可使用 JSON，不属于用户核对交付输出。
