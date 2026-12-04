# Allegro SKILL 导出桥接

> v0.3 直接打开 `.brd` 使用项目内独立 C++ 解析，不依赖 Cadence。这里的 SKILL 是可选交换脚本，不是查看器必需组件；它的运行验证状态不变，不要把独立解析成功当成 SKILL 已验证。

`export_viewbrd.il` 是可加载的只读导出原型，入口 `vbExport(filename)`；输出符合 `viewbrd-1` 的 JSON。它不创建/删除图形、不改设计单位、不改变选择过滤器、不保存原板。

## 使用

1. 在 **Allegro PCB Editor** 中打开原 BRD。需要可执行 AXL SKILL 的版本及许可；不能假定 Free Viewer 能执行。
2. 命令窗口：

   ```lisp
   skill load("D:/Evan/View-Brd/skill/export_viewbrd.il")
   skill vbExport("D:/boards/example.brd.pcb.json")
   ```

3. 等待 `ViewBRD: ... objects exported` 提示。如果出现 `FAILED`，输出可能不完整，不能用于查看，请提供命令窗口错误定位。
4. 在 Evan_View 中显式打开输出 JSON。正常打开原 BRD 使用独立解析器，**不会自动回退 `<原路径>.pcb.json`**；只有旧 API 显式指定 `native_brd=False` 才使用旁路模式。

导出前建议在 Allegro 中确认动态铜皮已更新；脚本不会自动更新设计，以保持只读。

## 实现范围

- `axlDBGetDesign()`、`axlDBGetDesignUnits()` 获取设计和单位；mils/inches/mm/microns/cm 转换为 mm。
- `axlSubclassRoute(?field 'isEtch)` 取得铜层。
- 遍历 symbol/pins/children、net/branches/children，去重 dbid。
- 常规 line/arc 导出路径，圆弧离散化。
- `axlDBGetShapes()` / `axlPolyFromDB()` 提取实际形状、逐层焊盘，保留多边形孔洞。
- 器件名称、位号、原点和旋转；器件外形为 symbol 包围盒近似，非精确封装实体。
- 焊盘使用世界坐标轮廓；宽/高属性是世界 AABB，**不等于旋转前的 padstack 名义尺寸**。
- 中心圆钻孔导出直径；槽孔、偏置孔不假装成中心圆。
- 丝印文字可导出；当前查看器可显示模型中的旋转/镜像，但本原型导出的文字未保留这些属性。

遇到不能可靠读取的孔洞，宁可省略对应多边形，并在 warnings 中提示，不用实体铜去代替未知 void。曲线只有 vertices 而没有 segment dbid 时也会省略，避免把曲边悄悄当直边。

## 尚需真实 Allegro 验证

本次开发环境没有用真实 BRD 执行此 SKILL 脚本。结构测试只确认括号配对和不包含改板 API，不能证明它在任何 Allegro 版本都能运行。

首轮实板验证重点：

1. Allegro 版本及许可是否支持以上 AXL API/关键词。
2. 多边形 `segments` 是否为按边界排序的世界坐标 dbid，`holes` 是否完整。
3. `axlPolyFromDB(pin/via ?layer ... ?padType "REGULAR")` 的坐标和层映射，特别是底层镜像和盲埋孔。
4. 非网络对象、旧 `BOARD GEOMETRY/OUTLINE` 线型板框、孤立线的枚举；当前可能缺失。
5. 动态铜皮、热焊盘、复杂异形焊盘和多层洞的真实性。
6. 非 ASCII 位号/网络名的输出编码；老版本 SKILL 输出可能是本地代码页，而查看器按 UTF-8 读取。此时需确认编码后转存 UTF-8，不能盲目替换乱码。

阻焊/钢网、anti/thermal padstack、槽孔及偏置钻孔、柔刚结构等未完整导出。不能以当前输出做 DFM 签核。提供一块脱敏小板、Allegro 版本、导出错误或 JSON，即可继续做版本适配和几何对照。
