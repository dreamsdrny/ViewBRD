# ViewBRD 数据协议 v1

本协议仍用于 v0.4；公共校验/序列化实现位于 `src/viewbrd/importers/board_json.py`，跨格式路由位于 `services/board_io.py`，纯模型位于 `domain/model.py`。

v0.5 保持 `viewbrd-1` 兼容，新增可选 `import_report` 对象（origin/status/raw_blocks/issues/limitations/negative_layers 等）。它是导入统计/警告，不是可信签名或制造完整性认证；旧文件未提供时质量状态为未知。原始块与实体不是一对一。

所有长度用 **mm**，角度用度，世界坐标为 **X 向右、Y 向上**；正角度逆时针。KiCad 导入器将原生 Y-down 转换为这一坐标系。几何不依赖 GUI 或原始文件格式。

```json
{
  "schema": "viewbrd-1",
  "units": "mm",
  "name": "Example",
  "source": "Allegro export",
  "warnings": [],
  "layers": [
    {"id": "TOP", "name": "Top", "color": "#f47778", "kind": "copper", "visible": true},
    {"id": "OUTLINE", "name": "Outline", "color": "#e9d7a3", "kind": "outline", "visible": true}
  ],
  "objects": [
    {"id": "outline-1", "kind": "outline", "layer": "OUTLINE", "width": 0.1,
     "points": [[0,0], [40,0], [40,25], [0,25], [0,0]]},
    {"id": "track-1", "kind": "track", "layer": "TOP", "net": "GND", "width": 0.2,
     "points": [[5,5], [10,10], [20,10]]},
    {"id": "pad-1", "kind": "pad", "layer": "TOP", "net": "GND", "refdes": "J1", "pin": "1",
     "x": 5, "y": 5, "width": 1.8, "height": 1.8, "drill": 0.9, "shape": "circle"},
    {"id": "pour-1", "kind": "polygon", "layer": "TOP", "net": "GND",
     "points": [[1,1], [39,1], [39,24], [1,24]],
     "holes": [[[15,8], [25,8], [25,18], [15,18]]]}
  ]
}
```

## 图层

`id` 必须唯一，对象只能引用已有图层。`color` 为 `#RRGGBB`；`kind` 典型为 `copper`、`outline`、`technical`；`visible` 控制初始状态。图层名称无需限制为 Top/Bottom，以支持实际 Inner 层名。

Evan_View 0.6 可选 `role` 字符串：明确声明为平面的铜层用 `"plane"`，其他未声明为 `""`。显示分类不会凭 GND/VCC 名称推断；旧文件不提供仍兼容。逐层对象显示过滤只保存在当前会话，不写入模型。

## 对象

`id` 全局唯一，`kind` 为 `outline | polygon | track | pad | via | component | silk | text`。

| 字段 | 语义 |
|---|---|
| `layer` | 所属图层 ID；多层焊盘/过孔以逐层对象表示 |
| `net` | 网络名称，可为空 |
| `points` | 世界坐标路径/外轮廓；存在时优先于 x/y/width/height 生成的轮廓 |
| `holes` | 多边形 void 坐标环；偶奇规则填充，不受环方向影响 |
| `x`, `y` | 焊盘/过孔中心、器件放置原点或文字位置 |
| `width`, `height` | 无 points 的焊盘/器件名义尺寸；有 points 时可用于描述 AABB，应在 properties 标明 |
| `width`（走线） | 走线物理线宽 |
| `shape` | `rect`、`circle`、`oval`；异形焊盘请直接提供 points |
| `rotation` | 生成焊盘/器件轮廓的角度；points 已是世界坐标，不再旋转 |
| `drill` | 当前仅支持中心圆孔；有 drill 的 pad/via 自动增加孔洞 |
| `refdes`, `pin`, `package` | 位号、引脚和封装 |
| `text` | 文字对象内容 |
| `properties` | 额外只读属性字典，包括近似标记 |

闭合多边形可不重复首点；outline/silk/track 为开路径，如需闭合，请显式重复首点。holes 只用于填充图元。circle/oval 轮廓当前为 48 点离散近似，所有测量和渲染不能被视为无限精度曲面。

读取器拒绝非有限数、超范围坐标（绝对值大于 1,000,000 mm）、负尺寸、无效/重复 ID、不存在的图层和无效几何。暂不检查多边形自交、ring 嵌套或电气规则；数据生产方仍需提供正确轮廓。

铜皮绘制在走线/焊盘后方。文字叠加由 Qt 绘制，其余几何和拾取由 C++ 完成。
