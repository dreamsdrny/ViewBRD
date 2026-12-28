# 07 · v0.8 独立编辑核心 + 可替换适配器

本文为 v0.8 架构记录。v0.12 新增完全独立、受限的实验性 BRD writer，不能将下文“没有写入器”的旧版说明当作当前完整状态；同时也不能将新 writer 当作完整 CAD 保存。当前操作、验证与严格边界见 [铜皮/孔编辑与实验保存](../layout-copper-native.md)。

## 依赖方向

```text
ui/editing + ui/tools → editing → design → domain
adapters → design + 已有格式导入器
ui/editing → adapters / rendering / queries / measurement
```

`design`、`editing` 不导入 Qt、不启动进程、不读取文件。设计核心不依赖 Cadence 或 KiCad。
原始 BRD 解析继续在已有 C++ 隔离进程中运行，没有原生 BRD 写入器。

## 第一阶段设计文档

`DesignDocument` 保存一个不在编辑过程中修改的导入几何基准快照；`Placement` 以元件对象稳定 ID 为键，
记录当前 X/Y/旋转/锁定。通过明确位号和放置实例 text 链映射子图形归属；不按相似坐标/文字猜测。
子图形始终从原始快照进行刚体变换，避免累计旋转误差，孔洞及多层焊盘同时变换。
新增走线使用 UUID，删除后重做保留相同 ID。渲染列表下标只在界面边界临时使用。

**这是支持布局的导入几何文档，不是已经完成的 padstack/netlist/约束数据库。**
完整物理焊盘栈、网络连通引擎、规则层、DRC、自动填铜是后续模块，不在本版伪造。

## 事务与撤销

命令 `SetPlacement` / `SetLocked` / `AddTrack` / `DeleteTrack` 生成候选文档，不原地改当前文档。
`Editor.execute(command, prepare)` 先验证候选，再调用 UI 提供的场景准备函数。
准备失败时当前文档、历史、旧场景均不改变；准备成功后提交并记录历史。
撤销/重做同样先准备再提交；文档 revision 单调递增，保存点 ID 与 revision 分离。
新分支清空 redo，历史限制 100 条。保存成功才更新保存点，写盘失败不清 dirty。

拖动预览不改文档；鼠标释放提交一次命令，Esc/失焦取消预览。
编辑提交重建一次原生场景，保留视口和显示状态；更新搜索、测量、对象数量。
本版为同步场景准备，大型设计仍有提交延迟，不宣称百万对象实时编辑。

## 适配器接口

`adapters/registry.py` 定义 `DocumentImporter`、`DocumentExporter` 协议及显式注册表。
默认：

- `GeometryImporter`：复用原有 BRD/JSON/KiCad 读取，校验源文件前后 SHA-256。
- `ProjectAdapter`：导入/导出 `.evpcb`，自包含基准快照、位置和新增走线；不依赖原文件存在。
- `ChangeSetExporter`：输出 `.changes.json`，明确 `executable: false`，只用于后续适配器开发。

新增适配器可注册到 `window.layout_editor.registry`，后台加载和同步 API 使用同一注册表。
没有扫描执行任意插件/Python 代码；工程只读 JSON。调用未注册 `native-brd` 导出会明确拒绝。
导出扩展名校验和注册表原路径校验避免覆盖输入；工程临时文件完整写入后原子替换。

```python
from viewbrd.adapters import default_registry
from viewbrd.editing import Editor
from viewbrd.editing.commands import SetPlacement

registry = default_registry()
editor = Editor(registry.load("input.brd"))
component = next(iter(editor.document.placements.values()))
editor.execute(SetPlacement(component.id, component.x + 1, component.y, component.rotation))
registry.save("evan-project", editor.document, "output.evpcb")
editor.mark_saved()
```

## 后续可替换的模块

1. 用完整设计导入器替换几何导入，加入焊盘栈、逻辑网络、层结构和约束。
2. 独立连接/规则引擎处理物理连通与合法性；现在不能将网络名或几何距离当作 DRC。
3. 渲染 C ABI 增加稳定 ID 增量更新，优化提交延迟，不把渲染图形当作主设计数据库。
4. 单独路由核心处理过孔、自动避障/推挤；先明确网络/规则，再提交路由事务。
5. 有许可的 Cadence Editor 桥接器可消费带源哈希的修改集，在原设计副本中执行经过验证的操作。
   具体 AXL/SKILL API 和保存能力必须按实际版本实测；Free Viewer 不提供此保证。

## 回归检查

`tests/test_editing.py` 检查精确撤销、保存点分支、锁定、失败回滚、几何/孔洞/多层变换、
非法坐标、负片层拒绝、原子保存、工程往返、注册替换与原文件保护。
`tests/test_layout_ui.py` 检查实际拖动/取消、数值旋转、布线点击、保存重开、未保存拦截、显示保持及小屏滚动。
`runtime/layout_check.py` 在源码和冻结 EXE 中验证移动旋转、撤销、锁定、走线、工程往返、修改集、原板不变。
