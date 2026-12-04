# Qiao_Layout 0.9 · 表面开窗、铜区尺寸、盲孔/埋孔

本版程序名 **Qiao_Layout.exe**，内部 Python 包名保留 `viewbrd`。源 BRD 只读，修改保存到自包含
`.evpcb` 布局工程（v2），可读取上一版 v1 工程。**不提供原生 BRD 写回、制造签核或 DRC。**

## 运行

- 本机：`dist/0.9.0/Qiao_Layout/Qiao_Layout.exe`。
- 便携：`release/Qiao_Layout-0.9.0-windows-x64.zip`，整包解压，不可只复制 EXE。
- 源码：同版本 `source.zip`；校验：同版本 `SHA256SUMS.txt`。

打开 BRD/PCB JSON/KiCad/`.evpcb` → **Ctrl+E** 开启编辑 → 菜单 **Layout → 表面开窗 / 铜区 / 盲埋孔**，
或左侧“开窗/铜/孔”页。该页画布单击只选择，不拖动元件；重叠对象用 Tab 切换，也可 Ctrl+F 按 ID/位号查找。
所有几何输入使用 **mm**，工具栏 mm/mil 不改变这里的单位。长面板可上下滚动。

## 一、开窗：圆半径 0.5 或自定义

这里“表面开窗”按**阻焊层开口**实现，不是机械钻孔，也不是从铜层挖走铜。

1. “表面开窗”子页选择 Top/Bottom。
2. 输入中心 X/Y，形状选“圆形”，**半径填 0.5**，点击“新增开窗”。实际外径为 **1.0 mm**。
3. 矩形用宽/高；自定义多边形在文本框输入绝对板坐标，例如：

   ```json
   [[10,10],[12,10],[12,11],[11,12],[10,11]]
   ```

   自定义坐标直接决定轮廓，此模式不使用中心/半径/宽高推算形状。自交、零面积、越界等轮廓拒绝提交。
4. 修改已有开窗：先打开阻焊层，选择该层 pad 类型对象 → “读取选中开窗” → 修改参数 → “替换选中开窗”。
   选择铜焊盘时只取其中心方便新增，不会把铜焊盘直接当阻焊开窗替换。
5. 没有阻焊层时创建必要的 `MASK/TOP` / `MASK/BOTTOM`；已有标准阻焊层则复用。操作成功后定位/显示新对象。

仅替换选中的单个开窗，不修改整个 padstack 或同类所有焊盘；明确归属元件的已有开窗修改后仍随元件变换。
单独新增开窗是板坐标独立对象，不自动关联元件，不自动改变钢网/铜盘。含孔洞的原开窗暂拒绝直接替换。
圆采用 128 边近似，渲染/测量不是精确 CAD 圆精度保证。

## 二、铺铜区域大小

本版修改**正片 copper polygon 的显示占用边界**，不等价于完整 EDA 动态铺铜/重新计算填铜。

- 调整现有铜区：选择铜层上的 polygon → “铜区大小”页 → “读取选中铜区” → 修改宽/高 →
  **“按宽高缩放选中铜区（保留孔洞）”**。
- 缩放围绕当前包围盒中心，X/Y 比例独立；外边界与已有孔洞一同缩放，网络/图层保持原值。
- 新增铜区：选择正片铜层、网络与圆/矩形/自定义多边形，点击“新增铜区”。
- 无孔洞的已有铜区可“替换外轮廓”；有孔洞时拒绝此操作，避免把 void 错填成实铜。
- 删除/恢复：选中新增铜区可删除；选中修改过的原始铜区可恢复原始轮廓，均可撤销。
- 负片铜层不允许新增/修改铜区，不猜测反相几何；丝印、板框和机械图形不会当作铜区编辑。

**不会自动避开其他网络、钻孔、板边，不自动生成热焊盘/孤岛清理/连通判定。**放大或更改孔洞尺寸可能造成短路风险，
本程序仅记录几何结果并明确警告，不显示“DRC 通过”。

## 三、盲孔、埋孔、通孔

“盲孔/埋孔”页设置 X/Y、网络、铜焊盘直径、钻孔直径、起止实际铜层和孔类型。

假定四层板按 Top / L2 / L3 / Bottom 排列：

| 类型 | 示例 | 层跨度规则 |
|---|---|---|
| 盲孔 | Top→L2 或 L3→Bottom | 仅一端是外层 |
| 埋孔 | L2→L3 | 两端均内层 |
| 通孔 | Top→Bottom | 两端为顶/底外层 |

起始层必须位于终止层上方，不可同层或倒序；**钻孔直径 > 0 且 < 铜焊盘直径**。
点击“新增孔”；修改时选择本程序新增的任一分层孔实例，读取后修改；删除时整颗物理孔的所有层实例一起删除。
原始 BRD 过孔不支持反推修改其完整 padstack。

数据只在实际跨度内的铜层生成 annulus/via 实例，孔中心显示为空。埋孔不会在 Top/Bottom 伪造焊盘。
不自动开阻焊窗，不创建真实 3D 孔壁；如果需要表面露孔，应单独添加阻焊开窗。
负片层内也只表示孔盘/孔洞实例，并不重建其周围负片铜和 antipad。

本版只有层顺序/几何尺寸的一致性检查；**没有介质厚度、纵横比、最小环宽、激光微孔、压合次数、叠孔、连接或板厂工艺认证**。
不能据此认为任意跨度都可制造。

## 保存、撤销与限制

- Ctrl+Z/Y 撤销/重做；Ctrl+S 保存 `.evpcb`。v2 包含 placements、routes、shapes、overrides、vias。
- 缺少 v2 新记录的损坏工程会拒绝打开，不用空数组掩盖数据丢失；旧 v1 项目正常读取。
- 修改集 `.changes.json` v2 包含新几何和物理 via，不可执行，不是 Cadence BRD。
- 元件移动后原走线/铜区依旧不跟随、不自动填铜。独立新开窗/铜区/孔均为板坐标。
- 每次提交同步验证并重建场景，大型实板可能等待数秒；预览不等于已提交。
- 历史发布目录保留；程序未签名，尚未在独立干净 Windows 虚拟机验收。

## 代码位置与调用示例

```text
design/features.py              轮廓校验、mask layer、物理 Via 与跨度展开
design/document.py              shapes / overrides / vias；投影渲染对象
editing/features.py             SetOpening / SetCopper / ResizeCopper / SetVia / DeleteFeature
ui/editing/features_panel.py    三个参数页与命令绑定
adapters/project.py             工程 v2 读写，兼容 v1
runtime/feature_check.py        源码/冻结程序功能验收
```

```python
from viewbrd.adapters import default_registry
from viewbrd.editing import Editor
from viewbrd.editing.features import SetOpening, ResizeCopper, SetVia

io = default_registry()
editor = Editor(io.load("input.brd"))
editor.execute(SetOpening("top", x=10, y=20, radius=0.5))
# 传入实际对象 ID / 图层 ID / 网络名，不按下面文字猜测你的设计：
editor.execute(ResizeCopper(target_id="实际铜区ID", width=12, height=8))
editor.execute(SetVia(10, 20, 0.6, 0.3, "实际顶层ID", "实际内层ID", "实际网络", "blind"))
io.save("evan-project", editor.document, "output.evpcb")
```

完整验收：`.venv\Scripts\python.exe scripts/validate_project.py --package --verify-source --brd "D:/your-board.brd"`。
查看 `build/validation/` 日志、JUnit 和 `report.json`，冻结程序结果在 `build/evan-view-release-smoke/report.json`。
