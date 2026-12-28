# 第三方来源与许可证

## 项目许可证

用户已确认接受 GPL 集成。ViewBRD 当前整体按 **GPL-3.0-or-later** 提供；完整许可文本在根目录 `LICENSE`。你可以修改、开发和按 GPL 分发自己的产品，但不能移除第三方版权，也不能将组合后的 GPL 代码宣称为独占闭源代码。按现状提供，无担保；对外分发需同时提供对应源码及构建说明。

## 独立 Allegro 二进制解析核心

- 来源：KiCad / Quilter / KiCad Developers。
- 上游仓库：https://github.com/KiCad/kicad-source-mirror
- 固定修订：`4f2695149356f0b451602e613ff7ff40aa041d0f`。
- 文件：`third_party/kicad_allegro/convert/` 中的六个 C++ 解析、结构和流文件。
- 许可：源码头部为 GPL-3.0-or-later；其中部分头文件标为 GPL-2.0-or-later，可与 GPLv3 合并。保留各文件原版权和声明。
- `AUTHORS.txt`、上游许可说明、GPLv3 原文和 `UPSTREAM.json`（路径/SHA-256）一并保留。
- `FORMAT.md` 是上游非官方逆向格式文档；不是 Cadence 官方规格。
- `allegro_builder.cpp` 只作为几何转换参考源码保存，未编译；ViewBRD 的 Python 几何适配使用了其 padstack 层槽位、镜像、孔洞链和单位规则，作为 GPL 派生适配提供。

### ViewBRD 的集成修改（2026-11-20）

上游六个核心文件**未修改**。项目自己添加的集成代码位于：

- `native/allegro/compat/`：标准 C++ 实现的最小字符串/异常/日志/进度兼容层，不链接 wxWidgets 或 KiCad 应用库。日志和 UI 进度桩不改变二进制布局规则；边界/异常检查保留。
- `native/allegro/main.cpp`：文件/标准输入桥接、原始对象 JSON 导出。通过进程隔离保护 GUI，支持超时和取消。
- `src/viewbrd/importers/allegro.py`、`allegro_geometry.py`：原始对象 → ViewBRD 层、网络、走线、焊盘、铜皮、器件和文字；自身缓存协议，与旧 Extracta 缓存隔离。顶层 `allegro.py` 保留兼容入口。
- `scripts/build_allegro.py`：从项目源码直接构建独立解析器。

这些新增适配也按 GPL-3.0-or-later 提供。**没有拷贝、链接或调用 Cadence 的 EXE、DLL 或源码；也不要求安装 KiCad 程序。**

## 其他运行/开发依赖

- PySide6 / Qt：LGPLv3/GPLv3/商业许可选项，项目通过动态 Python wheel 使用；版本见 `uv.lock`。当前 wheel 元数据声明开源选项但只附商业许可文本，因此 `packaging/licenses` 另保留 Qt 上游开源许可原文及源码获取说明，打包时连同 wheel 元数据/许可一并附入。分发运行包须满足所选择许可的义务。
- Python：PSF 许可证；作为运行时安装，未将其源码伪称为本项目代码。
- Zig / LLVM：用于构建 C++（MIT / Apache-2.0 WITH LLVM-exception 等），开发依赖，不要求用户安装 EDA 工具。
- pytest 及其依赖：开发测试工具，许可证见各安装包。

## 数据和厂商工具

- 项目不分发 Cadence 自带样板或你的工作 BRD；本机现有样板仅作为只读测试输入。
- `legacy/cadence_extracta.py` 和 `cadence/viewbrd-views.txt` 是 v0.2 的历史实现/提取配置，保留供历史对照。当前程序和构建不导入或执行它们，许可服务器信息不进入代码。
- `skill/export_viewbrd.il` 是项目编写的可选数据交换脚本，仅在用户另行运行 Allegro 时可执行；**不是独立查看器的依赖**。其实际运行状态见 `skill/README.md`。

软件的自有业务代码和第三方开源代码有明确边界。“属于你的项目、可修改和维护”不等于“抹掉所有第三方作者”。

## v0.4 可执行发布

PyInstaller 便携包保留 GPL/Qt/Python 许可与原 KiCad 作者信息；同版 source.zip 提供对应项目源码、固定解析核心和构建脚本。PyInstaller bootloader 的许可/例外保存在 `_internal/licenses/pyinstaller`，不强迫应用改为其 bootloader 的许可证。没有分发微软字体或厂商板数据。正式再次分发前请核对动态运行依赖和对应源码义务。

## v0.5 几何测量依赖

- Shapely（BSD-3-Clause）：https://github.com/shapely/shapely ，版本锁定于 uv.lock。
- GEOS（LGPL-2.1-or-later）：Shapely wheel 带几何库和许可，https://libgeos.org/ 。发布保留 Shapely wheel `licenses/` 的 GEOS 版权和 LGPL 条款；使用动态库，不作 EULA 禁止替换/调试限制。再次分发需满足适用 LGPL 条款与对应源码义务。
- NumPy（BSD-3-Clause 及随包第三方声明）：Shapely 运行依赖，https://numpy.org/ ，许可目录随发布收集。

这些库不是 DRC 引擎，不会使导入近似数据变成原始设计精确几何。发布自测检查 GEOS 实际距离计算和 CSV 导出。

## v0.11 Excel 交付依赖

- openpyxl（MIT）：用于生成 `.xlsx` 工作簿、逐层 sheet、内部跳转与位置图表，不要求安装 Microsoft Excel 才能导出。https://openpyxl.readthedocs.io/
- et-xmlfile（MIT）：openpyxl 的流式 XML 写入依赖。许可随 wheel 元数据收集到发布包。
- SVG 由项目直接输出 XML 矢量路径，没有嵌入外部脚本或调用厂商程序。矢量坐标仍来自已导入二维子集，不构成制造精度或认证。

## v0.12 独立实验性 BRD writer

`src/viewbrd/writers/allegro.py` 根据固定开源解析源码的 17.x 记录布局实现字节保留式修改，按 GPL-3.0-or-later 提供。`native/allegro/main.cpp` 增加可选记录字节范围输出，不修改上游六个核心文件。没有链接或调用 Cadence 的程序、DLL、SKILL 或许可。保留未知记录不等于所有关联字段已被解释，实验写入能力不构成完整数据库兼容、设计/制造有效性声明。具体限制见 `docs/layout-copper-native.md`。
