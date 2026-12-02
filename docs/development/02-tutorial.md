# 02 · Python + C++ PCB 查看器开发教程

这是一份可以按步骤执行的教程，读完可搭建环境、运行工程、理解一次打开 PCB 的路径、添加业务功能、运行测试并生成 EXE。它不是 Cadence 文件格式的完整规格。

## 1. 环境准备

已验证环境为 Windows x64、Python 3.12、PySide6 6.12、Zig 0.13 提供的 Clang。无需安装 Cadence、KiCad、Visual Studio。先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，然后：

```powershell
cd D:\Evan\View-Brd
uv sync --python 3.12
uv run python scripts/build_native.py
uv run python scripts/build_allegro.py
uv run python -m viewbrd
```

依赖版本锁定在 `uv.lock`。首次获取 Python/PySide/构建器需要网络；第三方解析 C++ 已在项目中，无需下载 EDA 程序。

## 2. 先用确定性输入，不急着研究 BRD

```powershell
uv run python -m viewbrd --demo
uv run python -m viewbrd examples/minimal.kicad_pcb
uv run python -m viewbrd examples/sensor-hub.pcb.json
```

演示板明确为合成数据。检查图层开关、选择、缩放、Net 高亮，再进行真实 `.brd` 对照。遇到文件显示不全，先看导入说明，不要把省略的图元当作已完整解析。

## 3. 推荐读代码顺序

1. `domain/model.py`：Board、Layer、Entity；长度 mm，Y 向上。
2. `importers/board_json.py`：入口校验，拒绝负尺寸、未知层、NaN。
3. `services/board_io.py`：按文件头和扩展名选择 adapter。
4. `importers/allegro.py`：项目内解析进程、取消、超时和独立缓存。
5. `importers/allegro_geometry.py`：raw blocks → PCB 几何；局部焊盘变换/底面映射。
6. `services/loading.py`：工作线程准备完整 Board 和新 renderer，再通知 UI。
7. `rendering/native.py` 与 `native/renderer.cpp`：ctypes + C ABI、图元上传、BVH/扫描线。
8. `ui/canvas.py`：相机、底面视角、文字与测量叠加。
9. `ui/main_window.py`：Qt 面板、菜单、加载生命周期。
10. `runtime/bootstrap.py`、`runtime/resources.py`：启动和源码/EXE 双模式。

## 4. 实验：增加一个“走线总长度”查询

不要在画布每次绘制时遍历所有对象。业务函数放在 `services/queries.py`，界面只负责调用并显示。

以下是教程示例，**尚未加入实际产品 API**：

```python
import math
from viewbrd.domain.model import Board

def total_track_length(board: Board, net: str = "") -> float:
    return sum(
        math.dist(a, b)
        for obj in board.objects
        if obj.kind == "track" and (not net or obj.net == net)
        for a, b in zip(obj.points, obj.points[1:])
    )
```

返回值始终 mm；`format_length(value, "mil")` 仅改变显示单位。离散圆弧长度是近似，不应叫电气真实长度。用一个两段线测试，不启动 Qt：

```python
from viewbrd.domain.model import Board, Entity, Layer

def test_total_track_length():
    board = Board("test", [Layer("T", "Top", "#ff0000")], [
        Entity("1", "track", "T", points=[(0, 0), (3, 4), (6, 4)], width=.2)
    ])
    assert total_track_length(board) == 8
```

测试通过后，在 `ui/main_window.py` 中增加 QAction 并显示结果。不要从 services 引用 QMessageBox；避免业务层必须创建 QApplication 才能运行。

## 5. 实验：新增文件导入器

在 `importers/` 新建文件，输出必须是 Board，最终通过 `board_from_dict()` 公共校验。再在 `services/board_io.py` 注册识别规则，至少覆盖：

- 正常文件、缺失文件、未知/损坏数据。
- 单位转换与 Y 轴规则。
- 对象层引用、圆弧、旋转和镜像。
- 不支持的实体用 warnings 标记，不用假矩形代替未知铜皮。
- 任意错误不覆盖已有视图、不修改原始文件。

不要给 BRD 错误添加“调用 Extracta 补救”的默认分支，那违背独立运行要求。

## 6. C++ 渲染如何协作

Python 将原始点坐标、ring offsets、layer/net/object 索引上传给 `vb_add`，最后 `vb_finalize` 创建 BVH。C++ 每帧根据相机和图层状态生成 RGB32 帧，Qt 显示帧并绘制文字/测量。不是 Python 对每个走线调用 painter 绘制。

修改函数参数时，C++ 和 ctypes 的 `argtypes`/`restype` 必须一致。ABI 不兼容修改需提升 `vb_version()` 和 Python 校验版本，然后重新编译，防止旧 DLL 导致内存访问错误。

```powershell
uv run python scripts/build_native.py
uv run pytest tests/test_native.py -q
```

## 7. 验证分层

```powershell
uv run pytest tests/test_io.py tests/test_standalone.py -q
uv run pytest tests/test_native.py -q
uv run pytest tests/test_gui.py tests/test_architecture.py -q
uv run ruff check src/viewbrd --select F
```

Qt 离屏截图：

```powershell
$env:QT_QPA_PLATFORM='offscreen'
uv run python -m viewbrd --demo --screenshot build/tutorial-demo.png
```

真实 BRD 验证：

```powershell
uv run python scripts/validate_standalone.py "D:/your-board.brd" --refresh
```

不要提交/打包公司板、缓存 raw JSON 或厂商样板。源码包的 examples 仅含合成/最小测试数据。

## 8. 最后生成可执行程序

```powershell
uv run python scripts/package_windows.py
uv run python scripts/smoke_release.py
uv run python scripts/verify_source_release.py
```

执行顺序为：编译两个 C++ 产物 → 测试 → PyInstaller → 便携 ZIP 与对应源码 ZIP。便携包不是只有一个可拷贝的 EXE，必须保留 `_internal` 与解析/DLL。详见 [发布文档](04-packaging.md)。

## 9. 正确理解 GPL 和 SKILL

第三方解析核心保留作者和 GPL 来源；本项目可自行修改，但分发组合软件需遵守 GPL 并提供对应源码。`skill/` 是可选数据交换脚本，必须在用户另行运行 Allegro 时执行，**不参与独立 EXE 的 BRD 读取**。
