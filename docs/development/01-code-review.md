# 01 · 代码梳理与重构审查

适用版本：ViewBRD 0.4.0。审查目标是保留现有功能、独立 BRD 能力与 GPL 来源，同时解决维护和可执行发布问题，不进行未知文件的清理或覆盖。

## 原始实现的主要问题

| 原始问题 | 风险 | 本轮处理 |
|---|---|---|
| `app.py` 约 770 行，启动、样式、窗口、查询混合 | 修改界面影响启动；业务无法独立测试 | 启动移入 runtime，样式和窗口移入 ui，搜索/属性移入 services |
| `allegro.py` 同时管理进程、缓存、文件和复杂几何 | 解析规则与系统调用纠缠 | 拆为 `importers/allegro.py` 与 `allegro_geometry.py` |
| `BoardError` 在 io 中定义，导入器再依赖 io | 循环依赖容易扩大 | 错误移入纯 domain，格式路由与 JSON 校验分开 |
| 多处用 `parents[2] / build` 寻找二进制 | PyInstaller 发布必定易错，依赖 cwd/源码布局 | 统一 `runtime/resources.py`，区分源码与 frozen 资源 |
| 导入缓存的临时文件发布异常可能残留 | 不完整状态影响后续运行 | 完整写入、原子替换、finally 清理项目临时文件 |
| 静态检查发现 KiCad 返回类型 `Board` 未导入 | 注解工具失败 | 补入 domain 类型导入，并增加静态检查 |
| 导入帮助仍提及 BRD 旁路自动回退 | 与独立解析约束冲突 | 明确只显式打开 JSON；原生解析失败不回退 |
| 无冻结后的应用入口、运行库清单和对应源码包 | 只有本机开发环境可运行；GPL 分发不完整 | 新增 PyInstaller 配置、便携 ZIP、源码 ZIP、校验清单和发布自测 |

## 保留的能力和兼容性

- 现有 Board/Entity/Layer 字段、`viewbrd-1` 数据协议不改版。
- 原生 `.brd` 仍由项目内 C++ 程序读取；不引入厂商程序、许可服务器或上轮 Extracta 缓存。
- C++ 渲染 ABI 维持 2；已有图层/拾取/铜皮/网络逻辑不改变。
- 模块顶层的 `app.py`、`model.py`、`io.py`、`native.py`、`allegro.py` 等成为兼容入口，老测试与脚本不需要一次性重写。
- 第三方核心源码保持原样，其 `UPSTREAM.json` SHA-256 回归测试继续执行。
- `legacy/`、`cadence/`、`signoise.run/` 未无故删除。前两者仅是历史资料；`signoise.run` 是运行时产生的旧文件，未纳入发布或源码清单。

## 重构并非全部完成

`ui/main_window.py` 仍负责较多 Qt widget 装配，未来可按面板拆成 Explorer/Inspector。`allegro_geometry.py` 仍为复杂数据映射函数，适合以后引入有状态 Builder；本轮先切断系统/GUI耦合，避免同时改写大量逆向几何规则。

本轮不宣称解决：负片铜层、槽孔方向/偏置、全部复杂 padstack、3D、编辑和 DFM。这些需要真实板对照，不能用架构重构掩盖缺失。

## 审查检查点

```powershell
uv run pytest -q
uv run ruff check src/viewbrd --select F
uv run python -m compileall -q src scripts tests
```

另外使用 `tests/test_architecture.py` 检查纯 domain/importers 不依赖 Qt、兼容入口对象一致，以及运行时资源路径。对应源码包通过显式白名单生成，不混入缓存、私有 BRD、厂商样板、开发虚拟环境或 PyInstaller 中间产物。
