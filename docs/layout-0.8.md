# Evan_View 0.8 · 独立编辑核心与 Layout 测试版

## 已实现的范围

本版能打开 BRD / KiCad / PCB JSON，在本程序内进行**导入二维几何的元件布局与基础手动布线**，
保存独立 `.evpcb` 工程。不是完整 Cadence 数据库编辑器，不包含原生 BRD 写入器。
程序读取源文件，不覆盖原 BRD；修改工程可在没有原文件时重新打开。

- 元件鼠标拖动、栅格吸附、数值 X/Y/角度、90° 旋转。
- 元件与有明确位号归属的焊盘、丝印、文字联动；跨层焊盘实例一起变换。
  BRD 文字通过放置实例的明确 text 链建立归属，不按文字内容猜测。
- 锁定/解锁；命令事务；撤销/重做；保存点与未保存提示。
- 45° 基础走线路径：选择已有网络、正片铜层、线宽；两次点击提交。
  默认栅格吸附，可吸附同层同网络的可见焊盘/过孔中心；Alt 临时关闭。
- 只删除本版新增走线，不删除/改写导入的原始走线与铜区。
- 原子保存 `.evpcb`、导出 `.changes.json` 修改集；输入校验与原文件覆盖保护。
- 图层颜色/显示/不透明度与视口在编辑提交后保留；测量缓存失效、查询索引重建。

## 操作

1. 整包解压 `Evan_View-0.8.0-windows-x64.zip`，运行 `Evan_View.exe`。
2. 打开 BRD，等待导入；先查看质量报告中的限制。
3. **Ctrl+E / 布局编辑**，左侧出现 Layout 页。默认仍可在关闭编辑时只查看。
4. 单击元件或其焊盘并拖动；松开提交，Esc 取消预览。默认 0.25 mm 栅格，可修改。
5. 选中后按 **R** 旋转 90°，或在左侧填 X/Y/角度后“应用”。锁定元件不能移动/旋转。
6. **Ctrl+Z / Ctrl+Y** 撤销/重做。
7. **T / 45° 布线**，选择铜层、网络、线宽，先打开该层及走线显示，再点击起终点。
   每两次单击生成一个对象，可重复操作；Esc 取消当前未提交路径。关闭布线后可选择新增走线，Delete 删除。
8. **Ctrl+S** 保存 `.evpcb`；Ctrl+Shift+S 另存。工程内含原始导入快照、当前元件位置和新增走线。
9. 从文件菜单再次打开 `.evpcb`，修改应保留。关闭/换文件时若未保存，可保存、放弃或取消。
10. Layout 菜单可导出修改集，仅作为后续导出适配器的输入协议，**不会执行 Cadence 或生成 BRD**。

坐标和布局数值输入固定为 mm；工具栏 mm/mil 只控制查看/测量显示，不改变工程坐标单位。
中键/右键平移、滚轮缩放、Shift 框选缩放和原有查看功能保留。

## 非常重要的限制

- **移动元件不移动原走线，不更新铜区、不重算填铜、不保证电气连接。**
  布局变化后原有连接可能断开，原铜区甚至可能与新位置冲突。界面与导出数据明确带此警告。
- 45° 路径不是自动布线：无避障、推挤、差分、等长、DRC、过孔换层或自动连通判定。
  网络由用户明确指定，不把几何接触当作已经连通或符合规则。
- 不支持翻面、替换封装、批量对齐、增加元件、完整板框编辑；元件外形仍可能只是导入包围盒。
- 不完整/不明归属的图形不能保证跟随，负片铜层不能新增走线；未知 padstack 和缺失数据仍受导入报告限制。
- 重复/空位号的元件保留显示但不能编辑，其子对象不猜测归属；无完整 padstack/原理图 netlist，不冒充生产级设计数据库。
- `.evpcb` 不是原生 `.brd`，不能仅改后缀当作 Cadence 文件。没有厂商二进制/许可依赖，也不写回 BRD。
- 编辑提交前同步准备场景，较大板每次提交可能短暂等待；拖动仅绘制预览，不反复重建全板。
- 撤销历史最多 100 条，仅在当前会话保留；保存工程保留最终状态，不保存撤销历史。

## 文件夹划分

```text
src/viewbrd/
  design/             厂商无关设计文档、稳定 ID、元件变换、45° 路径
  editing/            纯命令事务、锁定、添加/删除走线、撤销/重做和保存点
  adapters/           显式注册的可替换导入/导出协议及工程实现
  ui/editing/         Qt Layout 面板与控制器
  ui/tools/           鼠标手势和无副作用预览
  importers/          原有格式解析和几何适配（继续复用）
  rendering/          原有 C++ 渲染桥（继续复用）
  runtime/            应用入口和冻结包自测
tests/
  test_editing.py     纯核心、工程与适配器测试
  test_layout_ui.py   实际 Qt 编辑操作回归
```

没有移动/删除上一版源码、旧发布包或用户板。新版 EXE 输出到 **`dist/0.8.0/Evan_View/`**，
与旧 `dist/Evan_View` 分开，避免覆盖仍在运行的 v0.7。

## 自动验收

```powershell
.\.venv\Scripts\python.exe scripts/validate_project.py --package --verify-source
# 增加私有实板的独立冷导入、冻结程序布局和原文件哈希检查
.\.venv\Scripts\python.exe scripts/validate_project.py --package --verify-source --brd "D:/your-board.brd"
# 单独运行布局自测（生成工程、修改集、截图与报告）
.\.venv\Scripts\python.exe -m viewbrd --layout-self-test build/layout-test.json
.\.venv\Scripts\python.exe -m viewbrd "D:/your-board.brd" --layout-self-test build/real-layout-test.json
```

验收日志：`build/validation/`；冻结 EXE 结果：`build/evan-view-release-smoke/report.json`。
源码包重建使用本机依赖，不是独立干净 Windows 虚拟机验证；程序未商业签名。
