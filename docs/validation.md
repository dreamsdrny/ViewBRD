# 开发验证记录

> **最新 v0.3：项目内独立 BRD 解析，无本机 Cadence 依赖。** 验证和源码位置见 [v0.3 说明](v0.3-standalone.md)；本页下文是历史版本基线。

> **v0.2 最新验证见 [v0.2 使用说明](v0.2-usage.md)。** 已完成实际 Cadence Extracta 原生 BRD 导入；69 项测试通过。下面是 v0.1 的历史基线，不代表当前导入功能仍未实现。

环境：Windows x64，Python 3.12.13，PySide6 6.12.0，Zig 0.13.0 提供的 C++17 工具链。

## 实际运行的检查

- `uv sync --python 3.12`：依赖安装成功，锁文件 `uv.lock`。
- `uv run python scripts/build_native.py`：生成 `build/viewbrd_renderer.dll`。
- `uv run pytest -q`：**45 passed**；模型、文件导入、原生 C++ 渲染/拾取、Qt 交互、SKILL 源码结构检查。
- `uv run python -m compileall -q src scripts tests`：Python 编译检查。
- Qt 离屏运行合成演示板及最小 KiCad 示例，PNG 输出位于 `build/viewbrd-demo.png` 和 `build/viewbrd-kicad.png`。
- 显式加载 Windows 字体，修复离屏插件没有枚举系统字体时中文/英文全部成为方框的问题。

## 本机合成基准（非生产板性能承诺）

命令：`uv run python scripts/benchmark.py --objects 10000 --frames 30`

| 项目 | 测量结果 |
|---|---:|
| 10,000 条短走线图元上传 | 42.49 ms |
| 1280 × 720 C++ CPU 渲染中位数 | 5.92 ms |
| 30 帧最大耗时 | 9.43 ms |
| 1,000 次拾取平均 | 0.0137 ms / 次 |

基准场景：规则阵列短走线、单铜层、固定缩放，仅代表此数据分布；大量铜皮/全板长走线/高 DPI/生产级大板可能显著不同。还没有 GPU 后端或空间索引。

## 未验证

- 真实 Allegro BRD 的 SKILL 运行导出、各版本授权/API、多边形/焊盘/盲埋孔完整性。
- KiCad 制造几何完整一致性；当前只是二维查看子集。
- 实板精确间距、DRC/DFM、3D、PCB 编辑。
- 非 Windows 平台、安装包分发和百万级对象。

后续实板测试需提供 Allegro 版本、脱敏 BRD 或导出 JSON，并对照板框尺寸、层数、对象/器件/网络数量、代表性焊盘/铜皮/钻孔及镜像位置。
