# 04 · Windows 可执行发布与重建

> 当前为 **Qiao_Layout 0.9.0**，脚本从 pyproject.toml 读取版本。目录 `dist/0.9.0/Qiao_Layout/`，程序名 `Qiao_Layout.exe`；完整验收入口 `scripts/validate_project.py --package --verify-source`；见 [开窗/铜区/盲埋孔说明](../qiao-layout-0.9.md)。下文旧产品名仅作历史构建示例，当前发布文件以 Qiao_Layout 前缀为准。

目标：Windows x64 便携 EXE，终端用户不需要安装 Python、uv、Cadence、KiCad 或编译器。不是“只把 Python 脚本重命名为 EXE”。

## 为什么使用目录包

PySide/Qt 和两个 C++ 产物需要完整依赖。此版本选用 PyInstaller **onedir**：启动更快、动态 Qt 库容易替换、定位问题更简单。用户解压整个 ZIP 后双击 `Evan_View.exe`，不能只复制主 EXE 或删除 `_internal`。

没有构建安装器、自动更新服务、文件关联注册或商业代码签名，避免修改用户系统。未签名程序可能触发 SmartScreen/杀毒软件检查；请核验源码与 SHA-256，不建议关闭系统保护。

## 构建命令

```powershell
uv sync --python 3.12
uv run python scripts/package_windows.py
```

脚本执行：

1. `build_native.py` 编译 renderer DLL。
2. `build_allegro.py` 编译独立 BRD parser EXE。
3. pytest 回归；任何失败终止构建。
4. `packaging/ViewBRD.spec` 使用 PyInstaller 收集 Python、PySide/Qt、二进制和资源。
5. 增加终端用户中文使用说明、Python 和 Qt 等许可声明。
6. 输出便携 ZIP、GPL 对应源码 ZIP、manifest 与 SHA256SUMS。

`--skip-native` 仅用于已经构建 native 的开发增量发布；正式发布推荐不使用。构建不下载第三方 BRD 解析源码，它已被固定并保留在 third_party 中。

## 输出

```text
dist/0.8.0/Evan_View/
  Evan_View.exe
  使用说明.txt
  _internal/
    bin/viewbrd_allegro.exe
    bin/viewbrd_renderer.dll
    python312.dll、PySide6、Qt、标准库等
    LICENSE、THIRD_PARTY.md、README.md
    docs/、examples/、skill/、licenses/
release/
  Evan_View-0.8.0-windows-x64.zip
  Evan_View-0.8.0-source.zip
  Evan_View-0.8.0-SHA256SUMS.txt
  Evan_View-0.8.0-manifest.json
```

源码 ZIP 的白名单包括 src/native/third_party/scripts/packaging/tests/docs/examples/skill、锁文件、许可证和历史实现；不含 `.venv`、厂商 EXE/DLL、缓存、真实工作板、Cadence 样板、日志或运行产生文件。

## 发布验收

```powershell
uv run python scripts/smoke_release.py
uv run python scripts/smoke_release.py --brd "D:/your-board.brd"
uv run python scripts/smoke_release.py --desktop --brd "D:/your-board.brd"
uv run python scripts/verify_source_release.py
```

验收脚本将整个发布目录复制到临时**中文路径**，从该目录外启动绝对 EXE 路径，清空 PATH/Python/Cadence 环境变量，使用全新缓存。测试欢迎页、演示、KiCad、损坏 BRD 和可选真实 BRD；实际启动的是 frozen EXE，不使用 `python -m viewbrd`。真实板前后校验哈希，但不纳入发布。

证据：`build/evan-view-release-smoke/report.json` 和 PNG。只能据此说明“本机隔离式发布自测通过”，**不能声称已在没有 Python 的另一台干净 Windows 虚拟机上验证**。正式交付仍建议在 Windows 10/11 干净 x64 机器二次测试。

`--desktop` 额外以真正 Windows Qt 平台插件启动并截图，避免只测试 offscreen。`verify_source_release.py` 解压交付的 source.zip，在解压目录重新编译两个 C++ 产物并运行全部测试，验证源码没有漏文件；该检查复用开发机的通用构建依赖，不等同首次离线安装验证。

## 资源和日志排错

- 找不到 parser/DLL：确认 ZIP 完整解压，`_internal/bin` 存在。
- Qt 平台插件错误：不能删除 PySide6 插件目录；第三方 QT_PLUGIN_PATH 在发布验收中清除。
- 启动异常日志：`%LOCALAPPDATA%/ViewBRD/logs/viewbrd.log`。
- 原生解析错误：界面报错且不回退旧 JSON；检查支持版本与 warnings。
- 杀毒隔离产物：核对 SHA256SUMS、查看隔离日志，按企业 IT 流程处理；不自动绕过保护。
- 出现旧缓存：Ctrl+R / `--refresh` 强制冷解析。

## 许可证与重建义务

组合软件为 GPL-3.0-or-later。交付 EXE 时同版本 source.zip 一并提供；不能只给别人 EXE 并删除版权。源码 ZIP 提供项目与集成解析核心的首选修改形式及构建脚本。

通用 Python/Qt 运行库保持动态分发，许可和上游获取说明保存在 `_internal/licenses/`；第三方发行包元数据保留。Qt/Python 的完整通用源码可按许可从对应上游获取；再次对外大规模分发前需检查所有动态依赖、第三方字体/图片插件和对应源码义务。此项目不分发 Windows 字体。
