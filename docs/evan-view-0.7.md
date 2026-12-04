# Evan_View 0.7 · 实际 Allegro 界面对照与可测试发布

## 界面变化

本机实际打开 `C:/Cadence/SPB_17.4/tools/bin/allegro_free_viewer_classic.exe`，并只读打开
`S-860_000897_FAB_BRD_REV_A.brd` 对照。参考其 Visibility / Find 分区和紧凑工具栏，
不是移植厂商代码，也不声称与原厂所有功能等价。

- 左侧全局 **全开 / 全关 / 上次** 同时控制板层及逐层对象开关。“上次”恢复操作前的开关，
  再点可切回；不改变颜色、不透明度、铜区填充方式或镜像。
- **板层 / 对象矩阵** 分页，不再把两个长列表挤在同一页。板层页有眼睛、分类/名称过滤、
  外层/内层/单层；对象矩阵保留逐层 Pins/Vias/Traces 等。
  对象页“所有板层 / 关闭板层”只改变板层，不改变对象过滤。
- 矩阵支持方向键定位、**空格 / Enter** 切换；Alt+单击只显示当前层当前对象类型。
  全部行只统计实际含该类对象的层，空单元格不再导致错误的部分选中。
- 右侧 **Find · 拾取过滤** 与设置菜单同步，只影响鼠标选择/预选，不隐藏对象。
  左侧显示控制则影响绘制、拾取和吸附。
- 收紧工具栏和面板间距，状态栏显示当前层；侧栏可以关闭，从“视图”菜单重新打开。
  “恢复工作区布局”恢复两侧面板。
- 当前铜层同步选中行/不透明度；新板清除旧名称/分类过滤、测量模式、镜像与显示历史。

## 修复

1. KiCad 槽孔未导入真实孔洞时标记受阻，拒绝误导性边缘测量。
2. 质量报告可选计数为 `null` 时不再因格式化崩溃。
3. 显示自测不读取/覆盖用户窗口布局。
4. 板名、测量提示使用纯文本，避免误识别为富文本。
5. Python、pyproject、uv.lock、Windows EXE 版本元数据一致性纳入测试。

## 自动测试

```powershell
# 重编 C++、语法/静态检查、pytest、GUI 自测、截图
.\.venv\Scripts\python.exe scripts/validate_project.py
# 额外构建便携包、隔离目录运行 EXE、重建交付源码并重测
.\.venv\Scripts\python.exe scripts/validate_project.py --package --verify-source
# 可选：私有实板冷导入、性能及原文件 SHA-256 不变检查
.\.venv\Scripts\python.exe scripts/validate_project.py --package --verify-source --brd "D:/your-board.brd"
```

结果：`build/validation/report.json`、`pytest.xml`、各步骤 `.log`；冻结程序验收：
`build/evan-view-release-smoke/report.json`；源码重建：同目录 `source-rebuild.json`。
这是本机隔离路径/环境验收，不冒充独立干净 Windows 虚拟机认证。

## 手动验收

1. 整包解压 ZIP，运行 `Evan_View.exe`，确认图标、只读标记、欢迎页。
2. 打开/拖入 BRD，Ctrl+I 检查明确报告的缺失项。
3. 1366×768 左右确认画布和底部控制可用，侧栏可收起/恢复。
4. 测试板层眼睛、Alt+单击单层、外层/内层；隐藏层不能选中。
5. 对象矩阵鼠标/键盘切焊盘和走线，空单元格无效。
6. 全局全关后无 PCB 对象；“上次”恢复；全开后对象过滤也恢复。
7. Find 选“仅器件”：焊盘仍显示，但鼠标只选器件；再恢复全部。
8. Ctrl+F 查位号/引脚/Net；滚轮缩放、中键平移、B 镜像、单位切换。
9. M 测两点；D 选两个对象，Tab 切候选，Enter 确认；负片/缺孔明确拒绝。
10. 导出 PNG、CSV、质量报告，另存 JSON；换板检查旧过滤/镜像/测量无残留。

## 限制

BRD 仍由项目内 GPL C++ 核心独立读取，Cadence 仅用于本次视觉对照。
负片铜层、未知 padstack、缺失父对象等仍在质量报告中；未完成负片反相重建、精确槽孔
或全部几何一一对齐。没有编辑、DRC/DFM、3D，不保证制造精度。
不打包私有 BRD/Cadence 二进制；可选 SKILL 仅结构测试，未在 Viewer 内执行。
