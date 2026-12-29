# Qiao_Layout — PCB 几何编辑与 Layout 测试版

**v0.14.1：打开 Gerber 不再自动缩放回全局。** 在已打开的资料上再打开另一份 Gerber（同板不同层）时，保持当前缩放与平移，方便在同一放大区域逐层对比；首次打开仍自动适配窗口。运行 `dist/0.14.1/Qiao_Layout/Qiao_Layout.exe`，便携包 `release/Qiao_Layout-0.14.1-windows-x64.zip`。以下保留历史版本记录。

**v0.14.0 新增：Gerber RS-274X 光绘导入。** 可直接打开 Gerber（`.gbr`/`.gtl`/`.gts`… 或 m1p/nth/r1n 这类无扩展名光绘），坐标严格按 `%FS%` 格式声明与 `%MO%` 单位解码，**尺寸真实不会放大缩小**；支持标准孔径、走线/闪光、圆弧、G36 区域，清除极性（LPC）布尔减扣出阻焊开窗。单文件=单图层。孔径宏/步进重复/负极性图像等按近似或提示。Gerber 为制造图像，非设计规则、非 DRC。运行 `dist/0.14.0/Qiao_Layout/Qiao_Layout.exe`，便携包 `release/Qiao_Layout-0.14.0-windows-x64.zip`。以下保留历史版本记录。

**v0.13.1：焊盘引脚编号＋网络名标注增强。** 打开 BRD 放大后，每个焊盘自动显示引脚编号和网络名（如 GND、USB3_5V0）：字号随焊盘尺寸自适应，网络名沿焊盘长轴排布（竖焊盘竖排），密集区域自动避让保证清晰；视图菜单可分别开关并记忆。运行 `dist/0.13.1/Qiao_Layout/Qiao_Layout.exe`，便携包 `release/Qiao_Layout-0.13.1-windows-x64.zip`。以下保留历史版本记录。

**v0.13.0 新增：线宽/线距查询（W）。** 打开 BRD 后按 W：按铜层列出全部线宽档位（段数/总长，mm/mil），点击档位或输入 5.5mil/4.0mm 等目标值即画布高亮并逐条定位对应走线；按目标间距（等于±公差或不大于）查询同层铜对象对（走线/焊盘/过孔/铜皮，可指定网络 A/B 如差分对）的边缘间距，点击结果定位两对象与间隙。基于导入几何近似，非设计规则、非 DRC。运行 `dist/0.13.0/Qiao_Layout/Qiao_Layout.exe`，便携包 `release/Qiao_Layout-0.13.0-windows-x64.zip`。以下保留历史版本记录。

**v0.12.0：完全独立的铜皮覆盖/挖空/轮廓编辑、画布放盲孔/埋孔/通孔，以及受限的实验性二进制 BRD 另存。** 不调用 Cadence。静态正片铜皮和源板已有精确 padstack 模板的孔才可尝试原生另存；动态/负片/新焊盘栈等拒绝保存。**本软件往返不等于完整 CAD 数据库兼容或制造认证，原生另存仅供研发实验。** [操作与严格边界](docs/layout-copper-native.md)。新版 `dist/0.12.0/Qiao_Layout/Qiao_Layout.exe`，整包 `release/Qiao_Layout-0.12.0-windows-x64.zip`。以下保留历史版本记录。

**v0.11.1：代码核查修复版。** 补齐精确匹配属性，防止相同几何掩盖孔类型、层跨度、尺寸或参考点变化；修复失败/取消后输入与结果错配、非铜区域失败项漏入分层结果、SVG 未定位限制项链接、非法参数和 Excel 非法数值/字符处理。**所有差异报告导出接口拒绝 `.json`（包括旧底层接口）**，保留 Excel / 单层 SVG / 全层 ZIP。运行 `dist/0.11.1/Qiao_Layout/Qiao_Layout.exe`，便携包 `release/Qiao_Layout-0.11.1-windows-x64.zip`。[核查记录](docs/development/10-comparison-audit.md)。旧工程、缓存与旧报告输入读取不删除。

**v0.11.0：Excel 多 sheet + 单层 SVG / 逐层交付包，GUI 工程复核工作区重新整理。** 每层独立 sheet 和 SVG，统一 D 编号框注与坐标、前后字段、复核意见；默认交付不输出 JSON。左侧逐层目录、中间联动画布、下方差异与结构化字段，任务可取消，结果未认证不冒充制造签核。运行 `dist/0.11.0/Qiao_Layout/Qiao_Layout.exe`，便携包 `release/Qiao_Layout-0.11.0-windows-x64.zip`。[使用说明](docs/revision-comparison.md)。下方旧版记录保留。

**v0.10.1：有效信息与可读报告增强。** 制造说明/板外图纸变化直接列出修改前后，重点提示表面处理等资料变化；新增中文结论、逐类/逐层与对象统计、HTML 离线报告、“定位重点变化”和清除筛选。修复未移动元件丝印的浮点变换误报。运行 `dist/0.10.1/Qiao_Layout/Qiao_Layout.exe`；便携包 `release/Qiao_Layout-0.10.1-windows-x64.zip`。两份 BRD 的核对不会自动读取同目录 Gerber/钻孔文件。[操作说明](docs/revision-comparison.md)。

**v0.10.0 新增：版本核对工作区**。保留原查看/测量/Layout，菜单“版本核对”或 **Ctrl+Shift+D** 打开两个文件，核对元件、物理焊盘/过孔、走线、铜区/孔洞、板框及文字变化；支持左右联动、红旧绿新叠加、筛选定位、显式对齐及 JSON/CSV 报告。[使用与范围限制](docs/revision-comparison.md)。负片铜层真实铜面仍不支持完整判定，不宣称整板完全一致。源码启动用根目录 `启动查看器.bat`；新增功能可执行目录 `dist/0.10.0/Qiao_Layout/`，旧版 EXE 不会自动包含新增功能。

**v0.9.0 · Qiao_Layout.exe**：新增圆形（如半径0.5mm）/矩形/自定义表面阻焊开窗、铜区宽高缩放（保留孔洞）与轮廓修改、明确起止铜层的盲孔/埋孔/通孔。保留元件布局、基础布线、撤销与 `.evpcb` 工程。**不写回 BRD，不自动填铜/避让、不提供 DRC 或工艺认证。** [操作与代码示例](docs/qiao-layout-0.9.md) · [独立编辑架构](docs/development/07-editing-architecture.md)。

- 本机运行：`dist/0.9.0/Qiao_Layout/Qiao_Layout.exe`；旧版本目录保留。
- 便携包：`release/Qiao_Layout-0.9.0-windows-x64.zip`，整包解压，双击 `Qiao_Layout.exe`，不能只复制 EXE。
- 对应源码：`release/Qiao_Layout-0.9.0-source.zip`；校验：`release/Qiao_Layout-0.9.0-SHA256SUMS.txt`。
- 一键验收：`.venv\Scripts\python.exe scripts/validate_project.py --package --verify-source`，日志 `build/validation/`。
- 下方 v0.5 部分是历史版本记录；旧 ZIP 不包含当前界面。

**历史版本 v0.5：增加导入质量报告、二维对象边缘距离、Tab 重叠选择和 CSV 检查导出。** BRD 仍由项目内独立 C++ 代码解析，不依赖本机 Cadence 或 KiCad 软件。源码、业务和渲染均在项目中，第三方 GPL 来源完整保留。历史操作详见 **[v0.5 使用与限制](docs/v0.5-inspection.md)**。

**核心查看能力**：逐图层不透明度、恢复导入时的默认显示、元件及焊盘联动高亮已纳入 v0.6。范围、操作与已知限制见 [核心查看功能说明](docs/core-viewer.md)。

## 可执行程序（普通用户）

本机直接双击 **`dist/0.14.1/Qiao_Layout/Qiao_Layout.exe`**；复制到其他电脑请使用 **`release/Qiao_Layout-0.14.1-windows-x64.zip`**，整包解压运行。不需要 Python、Cadence、KiCad 或编译器；**必须保留 `_internal`**。

同版本源码：`release/Qiao_Layout-0.14.1-source.zip`。SHA-256 与大小见同版本校验清单 / manifest。程序未商业签名，Windows 可能提示未知发布者。尚未在独立干净 Windows 虚拟机验收。

## 开发文档入口

- **[开发文档索引](docs/development/README.md)**
- [代码梳理报告](docs/development/01-code-review.md)
- **[中文开发教程](docs/development/02-tutorial.md)**
- [架构与接口开发文档](docs/development/03-architecture.md)
- **[打包与源码重建](docs/development/04-packaging.md)**
- [本轮验收结果](docs/development/05-validation.md)
- [第三方与 GPL](THIRD_PARTY.md)

**Python 业务 + C++ 二进制读取/渲染 + 可选 SKILL 数据交换。**

运行路径：**原始 `.brd` → 项目内独立 C++ 解析核心 → Python 几何/业务适配 → C++ 渲染**。没有 `extracta.exe`、Cadence DLL、许可查询或旧 Extracta 缓存回退。GPL 代码保留作者声明，你可以修改和按 GPL 分发；不是独占闭源代码。

## 开发环境启动

Windows 双击根目录 **`启动查看器.bat`**，点击打开或拖入实际 BRD。当前环境已安装 Python/PySide 依赖，并构建项目内解析器和渲染器。启动进入欢迎页；合成演示板在文件菜单或 `--demo` 中打开。

首次部署到另一台机器需要 [uv](https://docs.astral.sh/uv/getting-started/installation/) 和网络；启动脚本会安装 Python 3.12、依赖并编译 C++ 库。也可手动执行：

```powershell
uv sync --python 3.12
uv run python scripts/build_native.py
uv run python scripts/build_allegro.py
uv run python -m viewbrd
```

打开文件：

```powershell
uv run python -m viewbrd examples/minimal.kicad_pcb
uv run python -m viewbrd examples/sensor-hub.pcb.json
```

Python 支持 3.11+，已在 Windows x64 / Python 3.12 验证。默认构建器使用 Zig 提供的 C++ 编译器，不要求 Visual Studio。渲染为 C++17，独立解析核心为 C++20。`native/CMakeLists.txt` 也支持已有 MSVC/Clang 工具链；非 Windows 平台尚未运行验证。正常构建不需要重新下载第三方解析源码，它已包含在项目中。

## 已实现

- PySide6 桌面界面：设计浏览、二维画布、属性检查、导入说明。
- 板框、铜皮（含孔洞）、走线、矩形/圆形/椭圆焊盘、过孔和圆孔、器件轮廓。
- Top / Bottom / Inner 图层显示、独立开关、图层颜色和独立不透明度；可恢复导入时默认状态。
- 滚轮光标中心缩放、中键/右键/空格拖动平移、适合窗口、网格。
- C++ 对象拾取：焊盘/过孔优先于走线、走线优先于器件和铜皮。
- 对象坐标、尺寸、线宽、孔径、位号、引脚、网络和封装信息（以输入数据完整度为准）。
- 按位号、焊盘编号或网络名搜索；元件及其焊盘高亮、网络高亮和列表定位。
- **基础两点测量**：距离、ΔX、ΔY，焊盘/过孔中心吸附、Alt 临时关闭；尚无铜边精确间距。
- **边缘距离（D）**：按导入占用几何、走线宽度、孔洞计算最近点和距离；不是原设计精度保证或 DRC。负片层/已知未显示槽孔拒绝测量。
- **线宽/线距查询（W）**：按铜层列出全部线宽档位（段数/总长），点击档位或输入目标值（mm/mil，含公差）匹配走线并画布高亮、逐条定位；按目标间距（等于±公差或不大于）查询同层铜对象对（走线/焊盘/过孔/铜皮，可按网络过滤）的边缘间距，点击结果定位两对象与间隙。基于导入几何近似，非设计规则、非 DRC。
- **引脚编号/网络名标注**：焊盘放大后自动显示引脚编号＋网络名，字号随焊盘尺寸自适应、网络名沿焊盘长轴排布（竖焊盘竖排），密集区域屏幕空间自动避让保证清晰；点击走线或高亮网络时沿线显示网络名；视图菜单可分别开关并记忆设置。
- **重叠选择**：左键候选列表、Tab/Shift+Tab 循环、悬停预选。
- **质量报告（Ctrl+I）**：原始块、模型实体统计及省略/近似事件，不伪造完整性百分比。
- **CSV 检查导出**：器件、网络对象、边缘测量记录，固定 mm 和公式注入防护。
- 拖放打开、查看数据另存 JSON、当前视图导出 PNG。
- 原生 Allegro BRD 独立解析、JSON 校验、KiCad 常用二维几何导入、**Gerber RS-274X 光绘导入（按 FS/MO 精确解码，尺寸真实）**。
- C++ 独立动态库：图元缓存、视口裁剪、扫描线填充、线段抗锯齿、拾取。

### 文件支持边界

| 文件 | 当前行为 |
|---|---|
| `.pcb.json` / ViewBRD JSON | 直接打开，模型说明见 `docs/data-format.md` |
| Allegro 二进制 `.brd` | 后台项目内独立解析；失败明确报错，不调用外部 EDA、不使用旁路/旧导出缓存 |
| 以前导出的 `.pcb.json` | 可显式选择打开；不会将它假装成原板独立解析结果 |
| KiCad `.kicad_pcb` | 直接导入常用二维几何子集，不是完整 KiCad 引擎 |
| EAGLE / 旧 KiCad `.brd` | 尚未支持 |
| Gerber RS-274X（`.gbr`/`.gtl`/`.gts`… 或无扩展名光绘） | 按 `%FS%` 格式与 `%MO%` 单位精确解码，尺寸真实；单文件=单图层 |
| ODB++、STEP、BOM | 后续阶段，尚未支持 |

KiCad 导入支持直线、三点圆弧、过孔层跨度、常规焊盘、封装、常用板框/丝印图形、已填充 Zone。圆角矩形暂按矩形显示；自定义焊盘/旧圆弧/槽孔等存在限制，会在导入说明提示。阻焊/钢网扩张和 3D 不在当前实现范围内，**不能用此子集判断制造间距**。

**Gerber 导入**：支持标准孔径（圆/矩/椭圆/多边）、D01 走线、D03 闪光、G02/G03 圆弧、G36/G37 区域，清除极性（LPC）按布尔减扣出开窗；坐标严格按格式声明解码，**不会因 2.6/英寸误读而放大缩小**。孔径宏（AM）、步进重复（SR）、负极性图像（IPNEG）等暂按近似或提示，不静默猜测。一次打开一个光绘文件显示为一个图层；Gerber 是制造图像，非设计规则、非 DRC。

## Allegro BRD 独立读取

直接选择 `.brd`，源码位于 `third_party/kicad_allegro/convert/`、`native/allegro/`、`src/viewbrd/importers/allegro.py` 与 `allegro_geometry.py`。不需要安装任何 EDA 软件；项目内进程用于二进制解析隔离，不是包装厂商工具。

针对 Allegro 17.4（文件标识 `0x00140902`）实板中出现的 `0x36/0x11` 定义表，构建时的兼容补丁按实测记录长度读取但不解释其内容，导入质量报告会明确提示。其他版本仍拒绝猜测该结构。已用 `S-860_000897_FAB_BRD_REV_A.brd` 验证能独立加载，但其负片铜层、部分 padstack 和形状仍受导入报告中的限制，不能据此进行制造签核。

可选：如用户另行在 Allegro 使用 SKILL 数据交换，可运行以下脚本，但它**不是查看器启动或读取 BRD 的依赖**：

```lisp
skill load("D:/Evan/View-Brd/skill/export_viewbrd.il")
skill vbExport("D:/your-path/board.brd.pcb.json")
```

然后显式打开输出的 `board.brd.pcb.json`。

**SKILL 脚本仍未实际运行验证**；独立解析路径已完成样板验证，两者不要混淆。源码中关于 16.0 前格式的读取不受支持；新版本/特殊块错误不借助厂商软件回退。

## 操作

| 操作 | 快捷方式 |
|---|---|
| 打开 | Ctrl+O |
| 缩放 | 滚轮 / 工具栏 ＋、－ |
| 平移 | 中键拖动 / 右键拖动 / 空格+拖动 |
| 适合窗口 | F |
| 选择 | 左键 |
| 测量模式 | M，点击两点；第三次点击开始新测量 |
| 网格 | G |
| 清除选择/测量 | Esc |
| 清除网络高亮 | Ctrl+H |
| 边缘距离 | D，点击对象 → Tab 选候选 → Enter 确认，重复选择 B |
| 线宽/线距查询 | W，选铜层与线宽档位（或输入 5.5mil/4.0mm 等目标值）→ 画布高亮定位 |
| 导入质量报告 | Ctrl+I |

隐藏图层不参与拾取。器件列表点击后会显示其所在图层并定位。多层焊盘是分层对象，列表对象数包含每层的实例。

## 结构

```text
src/viewbrd/
  domain/           与厂商无关的 mm 模型与公共错误
  importers/        JSON、KiCad、独立 Allegro adapter
  services/         文件路由、后台加载、查询与属性格式
  rendering/        ctypes C ABI、NativeRenderer
  ui/               主窗口、画布、主题
  runtime/          启动、源码/冻结资源与用户目录
  app.py 等         旧 API 兼容入口（新业务不要加到这里）
native/renderer.cpp C++ 光栅化和几何拾取（不是 Python 循环绘制）
native/allegro/     项目内独立 C++ 解析桥接和标准库兼容层
third_party/        固定版本 GPL 二进制解析源码、来源、作者、许可
skill/              可选 SKILL 数据交换（非独立查看器依赖）
legacy/             已停用的历史 Extracta 代码，不在运行路径中
examples/           合成 JSON、最小 KiCad 测试板
tests/              模型、导入、C++、Qt 交互测试
scripts/            构建、示例生成、基准测试
packaging/          PyInstaller spec、launcher、版本和运行许可
docs/development/   当前教程、架构、发布和验收文档
dist/ViewBRD/       构建得到的可执行目录
release/            便携 ZIP、对应源码 ZIP 和 SHA-256
```

当前 C++ 是 **CPU 光栅渲染**，Qt 显示位图和文字。C ABI 避免 Qt/Python 版本耦合。v0.2 新增后台异步加载、C++ BVH 空间索引、活动边铜皮扫描线和帧缓存；尚无 OpenGL/GPU 或百万对象保证。单输入文件限制 2 GB。

## 验证

```powershell
uv run pytest -q
uv run python scripts/benchmark.py --objects 10000 --frames 30
uv run python scripts/generate_demo.py
uv run python scripts/validate_standalone.py "D:/your-board.brd" --refresh
uv run python -m viewbrd --demo --screenshot build/viewbrd-demo.png
uv run python scripts/package_windows.py
uv run python scripts/smoke_release.py
```

无桌面的截图测试可以设置 `$env:QT_QPA_PLATFORM='offscreen'`。Windows 下显式加载本机 Segoe UI / 微软雅黑，避免离屏插件生成方框文字；不分发字体文件。

测试覆盖独立解析不调用外部 EDA/不回退旁路文件、独立缓存、镜像焊盘坐标/层、库模板去重、源码哈希与 GPL 声明、JSON/KiCad、C++/Qt 交互。SKILL 仅做结构检查，**不是实际 Allegro 执行验证**。历史 `tests/test_cadence.py` 对已归档导入器做模拟进程单元测试，不运行厂商工具。

v0.4 基线为 **86 passed**；v0.5 新增测量、导出、raw 安全和 Qt 选择交互测试，实际验收记录见 `docs/v0.5-inspection.md`。历史发布包保留，不用旧版测试结论代替新包验收。

## 后续路线

1. **阶段一收敛**：独立解析实板对照，解决版本适配、负片铜层、复杂 padstack/槽孔、铜皮 net 和制造几何完整性；性能优化和打包。
2. **阶段二**：铜边/板边精确距离、吸附测量、完整阻焊/钢网、属性查询增强、STEP/3D 结构查看。
3. **阶段三**：编辑事务和撤销、尺寸标注、规则库、DRC/DFM 风险检查及 Gerber/ODB++/BOM/STEP 对比。

**v0.8 有导入几何的基础布局/手动布线编辑，尚无原生 BRD 写回、完整连接/规则引擎、3D 或 DFM 检查。**
